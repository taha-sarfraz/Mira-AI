"""
ResponseValidator — validates LLM output against MIRA's structural contract
before returning the response to the user.

Checks performed:
  1. Minimum length          — response must be substantive (not a stub)
  2. No internal labels      — [INSIGHT], [TENSION], ANCHOR, FRAME, OFFER, MOVE
                               must not appear in user-facing output
  3. Has market insight      — response contains a category or market observation
  4. Has tension or framing  — response names a tension, strategic question,
                               or positioning decision
  5. Has forward question    — response ends with a question that moves thinking
  6. Identity alignment      — no contradicting identity/positioning signals
  7. Required output sections — enforced on final stage only
  8. Stage coherence         — response must not address future (not-yet-active) stages

Scoring:
  insight + tension/framing checks weighted at 60%
  structural checks at 40%

Hard failures that trigger one regeneration attempt:
  — Response is a stub
  — Has internal label leaking into visible output
  — Missing both insight and tension/framing (no strategic substance)
  — Stage coherence violation (LLM ran ahead of sequence)

If the second response also fails, it is returned as-is (fail-open)
to avoid blocking the user.
"""

import re


# ── Internal label leak detection ─────────────────────────────────────── #
# Only flag patterns that are unambiguously internal scaffolding markers.
# Avoid matching common English words like "frame", "move", "offer" which
# appear naturally in strategic language.
_INTERNAL_LABEL_PATTERNS = [
    r"\[INSIGHT:",           # marker format — always a leak
    r"\[TENSION:",           # marker format — always a leak
    r"\[INSIGHT\]",          # bracketed label
    r"\[TENSION\]",          # bracketed label
    r"\[FRAME\]",            # bracketed label
    # All-caps section headers at the start of a line (e.g. "ANCHOR\n", "FRAME:")
    # Use MULTILINE so ^ matches start of any line. Do NOT use IGNORECASE —
    # "frame" in prose is fine; "FRAME" as a line label is not.
    r"^ANCHOR\s*[:\n]",
    r"^FRAME\s*[:\n]",
    r"^OFFER\s*[:\n]",
    r"^MOVE\s*[:\n]",
    r"^STEP \d+\s*[:\.]",    # numbered step labels: "STEP 1:", "STEP 2."
]

# ── Market / category insight detection ──────────────────────────────── #
# Signals that the response contains a specific market observation, not
# just a generic summary. Broad enough to catch natural strategist language.
_INSIGHT_PATTERNS = [
    # Category / market framing
    r"\bthe (?:category|market|industry|space)\b",
    r"\bhistorically\b",
    r"\bfor (?:decades?|years?|thirty|twenty|ten|fifteen)\b",
    r"\bhas been (?:coded|positioned|perceived|treated|structured|built|optimized)\b",
    # Structural observation (with "a" or "the")
    r"\b(?:a|the) (?:structural|real|interesting|dominant|actual) (?:gap|question|dynamic|challenge|tension|problem|divide|split)\b",
    r"\bhiding in plain sight\b",
    # Market behavior
    r"\bcompeting on\b",
    r"\bpositioned as\b",
    r"\b(?:the|a) (?:top|bottom|middle) (?:tier|percent|%%|1%%)\b",
    r"\bcategory (?:perception|code|logic|dynamic|structure)\b",
    r"\bthe (?:market|category) (?:has|treats?|rewards?|punishes?|splits?|bifurcated|built|optimized)\b",
    r"\bwhat (?:actually|really) (?:drives?|governs?|matters?|signals?|changes?)\b",
    # Buyer / consumer observation
    r"\bthe (?:buyer|user|customer|consumer|person) (?:who|cares?|wants?|expects?|does not|doesn.t|signs?|uses?|lives)\b",
    r"\bdifferent (?:people|definitions|versions) of (?:success|value|what)\b",
    # Market gap signals
    r"\bno (?:brand|company|platform|player|product)\b",
    r"\bnobody (?:has|is|was|owns?|solves?)\b",
    r"\bunderserved\b",
    r"\bovercrowded\b",
    r"\bsaturated\b",
    r"\bsplit into\b",
    r"\btwo poles\b",
    # Scale / competitive signals
    r"\bevery (?:major|platform|brand|company|player|competitor)\b",
    r"\bmost (?:platforms?|brands?|companies|products?|tools?|founders?|startups?)\b",
    r"\ball (?:the (?:major|big|large)|these) (?:platforms?|brands?|companies)\b",
    r"\bbuilt (?:for|around) the top\b",
    r"\boptimized for\b",
    # Identity / perception signals
    r"\bidentity (?:signal|claim|statement)\b",
    r"\bprice (?:expectation|perception|signal|point)\b",
    r"\bswitching cost\b",
    r"\btrust (?:is|deficit|problem|gap)\b",
]

# ── Strategic tension / framing detection ─────────────────────────────── #
# Signals that the response names a tension between ambition and market
# reality, or frames the key strategic decision.
_TENSION_PATTERNS = [
    r"\bthe (?:tension|gap|opportunity|question) (?:is|here|worth|that|lives)\b",
    r"\bthat.s (?:actually|not just|the|a) (?:interesting|real|different|important|structural|the)\b",
    r"\bthe (?:real|actual|interesting|central|key) (?:question|tension|decision|challenge|opportunity|problem|issue)\b",
    r"\bwhat (?:actually|really) (?:matters|changes|drives|shapes)\b",
    r"\bnot (?:just|a|the) (?:product|marketing|feature|content|channel|restaurant)\b",
    r"\bthe (?:interesting|important|real|actual) (?:thing|part|move|dynamic|point)\b",
    r"\bcompeting (?:against|with|on)\b",
    r"\bpositionin",
    r"\bstrateg",
    r"\bopportunity (?:is|here|lives|to)\b",
    r"\bthe (?:decision|choice|question) (?:is|that|here|shapes?)\b",
    r"\bframe\b",
    r"\breposition",
    r"\bdisplace\b",
    r"\bperception\b",
    r"\bsignalin",
    r"\bthe (?:claim|promise|proof|story)\b",
    r"\bwhat (?:you.re|this) (?:building|creating|offering|positioning)\b",
]

# ── Forward question detection ─────────────────────────────────────────── #
# The response must end with a question that moves the thinking forward.
# Primary signal: a question mark anywhere in the last 350 characters.
_QUESTION_PATTERNS = [
    r"\?",
]

# ── Soft closing phrase detection (hard-fail on first attempt) ────────── #
# Assistant-style closing lines that signal service behavior.
# Detected in the LAST 200 characters of the response (lowercased).
_SOFT_CLOSING_PATTERNS = [
    r"feel free to (?:reach out|ask|contact|share|let me know)",
    r"let me know if (?:you|there)",
    r"let me know what you think",
    r"happy to help(?: further| more| with)?",
    r"please don'?t hesitate",
    r"i hope this (?:helps|clarifies|answers|is helpful)",
    r"i hope that (?:helps|clarifies|answers)",
    r"looking forward to (?:hearing|working|helping)",
    r"if you have any (?:questions|concerns|feedback)",
    r"don'?t hesitate to",
    r"reach out if",
    r"feel free to reach",
]

# ── Filler opener detection (hard-fail on first attempt) ──────────────── #
# Chatbot and assistant-mode openers the system explicitly prohibits.
# Detected in the FIRST 150 characters of the response (lowercased).
_FILLER_OPENER_PATTERNS = [
    # Classic chatbot acknowledgements
    r"^got it[\.,!]",
    r"^understood[\.,!]",
    r"^of course[\.,!]",
    r"^absolutely[\.,!]",
    r"^sure[\.,!]",
    r"^great (?:question|idea|concept|point)",
    r"^certainly[\.,!]",
    r"^thank you",
    r"^thanks for",
    # Assistant-mode service openers
    r"^i(?:'?m| am) here to (?:help|assist|support)",
    r"^i'?m ready to (?:help|assist|dive in|get started)",
    r"^i can (?:help|assist) (?:you|with)",
    r"^i'?ll help you",
    r"^happy to help",
    r"^i'?d be happy to",
    r"^of course[,.]? i'?(?:ll|m)",
    # Empathetic / context-acknowledging openers
    r"^i appreciate (?:the|your|that|you)",
    r"^i understand (?:the|your|that|you)",
    r"^it sounds like",
    r"^it seems like",
    r"^it looks like",
    r"^sounds like",
    # Meta-announcement of intent (announcing what you're about to do)
    r"^i'?ll (?:interpret|analyze|examine|review|go through|look at|break down)",
    r"^let me (?:help|break|analyze|walk|take|go)",
    r"^i'?ll (?:now|start|begin|work)",
    # Deferential closures disguised as openers
    r"^please (?:share|go ahead|feel free|provide)",
    r"^go ahead",
]

# ── Identity contradiction detection ──────────────────────────────────── #
_IDENTITY_CONTRADICTIONS = [
    (r"\bluxury\b", r"\bcheap\b|\blow[\- ]cost\b|\baffordable\b"),
    (r"\bpremium\b", r"\bbargain\b|\bdiscount\b"),
]

MIN_RESPONSE_LENGTH = 120   # characters — early strategic turns are substantive

# Heading patterns that signal the LLM wrote a section label for a stage.
_HEADING_PATTERN = re.compile(
    r"^(?:#{1,4}\s+|[\*_]{1,2})(.+?)(?:[\*_]{0,2}:?\s*$)",
    re.MULTILINE | re.IGNORECASE,
)


def _stage_to_phrase(stage_name: str) -> str:
    return stage_name.replace("_", " ").lower()


class ResponseValidator:

    def validate(
        self,
        response_text: str,
        context,
        attempt: int = 1,
    ) -> dict:
        """
        Validate `response_text` against MIRA's structural contract.

        Parameters:
          response_text — the raw LLM output (internal markers already stripped)
          context       — OrchestrationContext (for required sections, template)
          attempt       — 1 = first call; 2 = regeneration attempt (no further regen)

        Returns a validation result dict.
        """
        text_lower = response_text.lower()
        checks = {}
        failures = []

        r_meta = getattr(context, "reasoning_metadata", {})
        is_final = r_meta.get("is_complete", False)

        # ── Check 1: Minimum length ───────────────────────────────────── #
        checks["minimum_length"] = len(response_text.strip()) >= MIN_RESPONSE_LENGTH
        if not checks["minimum_length"]:
            failures.append(
                f"Response is too short ({len(response_text.strip())} chars). "
                f"Minimum: {MIN_RESPONSE_LENGTH}."
            )

        # ── Check 2: No internal labels leaking into visible output ───── #
        # Note: IGNORECASE is NOT used for all-caps line patterns (^FRAME etc.)
        # because "frame" in prose is valid. Only the bracketed marker formats
        # are checked case-insensitively.
        leaked_label = None
        for pat in _INTERNAL_LABEL_PATTERNS:
            flags = re.MULTILINE | (re.IGNORECASE if pat.startswith(r"\[") else 0)
            m = re.search(pat, response_text, flags)
            if m:
                leaked_label = m.group(0).strip()
                break
        checks["no_internal_labels"] = leaked_label is None
        if leaked_label:
            failures.append(
                f"Internal label leaked into user-facing output: '{leaked_label}'. "
                "These markers must be invisible. Rewrite without any internal labels."
            )

        # ── Check 3: Market or category insight present ───────────────── #
        checks["has_insight"] = any(
            re.search(p, text_lower) for p in _INSIGHT_PATTERNS
        )
        if not checks["has_insight"]:
            failures.append(
                "Missing market insight — response must contain one specific, non-obvious "
                "observation about the category, market structure, or consumer behavior. "
                "Generic summaries do not count."
            )

        # ── Check 4: Strategic tension or framing present ─────────────── #
        checks["has_tension"] = any(
            re.search(p, text_lower) for p in _TENSION_PATTERNS
        )
        if not checks["has_tension"]:
            failures.append(
                "Missing tension or framing — response must name the gap between what "
                "the founder is building and how the market currently behaves, or frame "
                "the key strategic decision clearly."
            )

        # ── Check 5: Response ends with a forward question ─────────────── #
        # Check the last 350 characters for a question mark.
        tail = response_text[-350:] if len(response_text) > 350 else response_text
        checks["has_question"] = bool(re.search(r"\?", tail))
        if not checks["has_question"]:
            failures.append(
                "Missing closing question — response must end with one specific, "
                "thoughtful question that moves the conversation forward."
            )

        # ── Check 6: No filler opener ─────────────────────────────────── #
        # Hard-fail: response must not open with a chatbot or assistant-mode
        # phrase.  Checked against the first 150 characters (lowercased).
        # Hard-fail triggers one regeneration attempt so the model cannot
        # slip through with "I'm here to help" or "I'll interpret the key
        # elements" style openers even if all other checks pass.
        opening = text_lower[:150].strip()
        has_filler = any(
            re.search(p, opening) for p in _FILLER_OPENER_PATTERNS
        )
        checks["no_filler_opener"] = not has_filler
        if has_filler:
            failures.append(
                "Filler opener detected — the response must enter the situation "
                "directly. Remove the opening phrase and start with a concrete "
                "observation or direct statement. Do not open with 'I'm here to "
                "help', 'I'll interpret', 'Please share', 'Go ahead', or any "
                "assistant-mode phrase."
            )

        # ── Check 7: Identity alignment ───────────────────────────────── #
        identity_ok = True
        for pos_pat, neg_pat in _IDENTITY_CONTRADICTIONS:
            if re.search(pos_pat, text_lower) and re.search(neg_pat, text_lower):
                identity_ok = False
                failures.append(
                    f"Identity contradiction: conflicting positioning signals "
                    f"('{pos_pat}' vs '{neg_pat}')."
                )
                break
        checks["identity_alignment"] = identity_ok

        # ── Check 8: Required output sections (FINAL STAGE ONLY) ─────── #
        if is_final:
            template = getattr(context, "template_data", {})
            required = template.get(
                "required_output_sections",
                template.get("primary_outputs", [])
            )
            if required:
                missing_sections = [
                    sec for sec in required
                    if sec.lower().replace("_", " ") not in text_lower
                    and sec.lower().replace("_", "") not in text_lower.replace(" ", "")
                ]
                checks["required_sections"] = len(missing_sections) == 0
                if missing_sections:
                    failures.append(
                        "Missing required output sections: "
                        + ", ".join(missing_sections[:3])
                        + ("..." if len(missing_sections) > 3 else "")
                    )
            else:
                checks["required_sections"] = True
        else:
            checks["required_sections"] = True

        # ── Check 9: Stage coherence ──────────────────────────────────── #
        remaining_stages = r_meta.get("remaining_stages", [])
        future_stages = remaining_stages[1:] if len(remaining_stages) > 1 else []

        stage_coherence_ok = True
        hallucinated_stage = None

        if future_stages:
            headings = [m.group(1).strip().lower() for m in _HEADING_PATTERN.finditer(response_text)]
            for stage in future_stages:
                phrase = _stage_to_phrase(stage)
                if any(phrase in h for h in headings):
                    stage_coherence_ok = False
                    hallucinated_stage = stage
                    break
                if re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text_lower):
                    if len(phrase.split()) >= 3:
                        stage_coherence_ok = False
                        hallucinated_stage = stage
                        break

        checks["stage_coherence"] = stage_coherence_ok
        if not stage_coherence_ok and hallucinated_stage:
            failures.append(
                f"Stage coherence violation: response addresses future stage "
                f"'{hallucinated_stage}' which is not yet active. "
                f"Produce output ONLY for the current stage."
            )

        # ── Input type flags ──────────────────────────────────────────── #
        is_product_inquiry  = getattr(context, "is_product_inquiry",  False)
        is_factual_question = getattr(context, "is_factual_question", False)
        is_transcript       = getattr(context, "is_transcript",       False)
        is_task             = getattr(context, "is_task",             False)
        # Transcript and task turns do not require insight or tension —
        # they are process/analysis inputs, not strategic reasoning turns.
        is_non_strategic    = is_product_inquiry or is_factual_question or is_transcript or is_task

        # ── Check 10 (factual only): response must not end with a question ─ #
        # For factual question turns the response must close with a statement,
        # not a follow-up question.  A question mark in the final 300 characters
        # is a hard failure that triggers one regeneration attempt.
        if is_factual_question:
            tail = response_text[-300:] if len(response_text) > 300 else response_text
            checks["no_closing_question"] = not bool(re.search(r"\?", tail))
            if not checks["no_closing_question"]:
                failures.append(
                    "Factual question response must not end with a follow-up question. "
                    "Answer the question completely and stop. "
                    "Remove every question mark from the response."
                )
        else:
            checks["no_closing_question"] = True  # not applicable

        # ── Check 11: No soft closing phrase ─────────────────────────── #
        # Hard-fail: response must not end with assistant-style invitation
        # or service phrase. Checked against the last 200 characters.
        closing = text_lower[-200:].strip()
        has_soft_close = any(
            re.search(p, closing) for p in _SOFT_CLOSING_PATTERNS
        )
        checks["no_soft_closing"] = not has_soft_close
        if has_soft_close:
            failures.append(
                "Soft closing phrase detected — responses must end on the last "
                "substantive sentence. Remove phrases like 'feel free to reach out', "
                "'let me know if you need anything', 'happy to help further', "
                "'I hope this helps', or 'don't hesitate to ask'."
            )

        # ── Scoring ───────────────────────────────────────────────────── #
        # Product inquiry and factual question turns are exempt from insight,
        # tension, and closing-question scoring — those checks only apply to
        # TYPE 1 strategic reasoning turns.
        if is_non_strategic:
            substance_score   = 1.0   # exempt from insight/tension scoring
            structural_checks = [
                "minimum_length", "no_internal_labels",
                "no_filler_opener", "no_soft_closing", "no_closing_question",
            ]
        else:
            substance_checks = ["has_insight", "has_tension"]
            substance_score  = sum(checks[k] for k in substance_checks) / len(substance_checks)
            structural_checks = [
                "minimum_length", "no_internal_labels", "has_question",
                "no_filler_opener", "no_soft_closing",
                "identity_alignment", "required_sections", "stage_coherence",
            ]

        structural_score = sum(checks[k] for k in structural_checks) / len(structural_checks)
        score = round(substance_score * 0.6 + structural_score * 0.4, 3)

        # ── Hard failure → triggers one regeneration attempt ─────────── #
        if is_non_strategic:
            hard_fail = (
                not checks["minimum_length"]
                or not checks["no_internal_labels"]
                or not checks["no_closing_question"]   # factual: no trailing ?
                or not checks["no_filler_opener"]      # all modes: no assistant openers
                or not checks["no_soft_closing"]       # all modes: no service closings
            )
        else:
            hard_fail = (
                not checks["minimum_length"]
                or not checks["no_internal_labels"]
                or (not checks["has_insight"] and not checks["has_tension"])
                or not checks["stage_coherence"]
                or not checks["no_filler_opener"]      # all modes: no assistant openers
                or not checks["no_soft_closing"]       # all modes: no service closings
            )
        should_regenerate = hard_fail and attempt == 1

        valid = len(failures) == 0

        return {
            "valid":       valid,
            "score":       score,
            "checks":      checks,
            "failures":    failures,
            "regenerate":  should_regenerate,
        }

    def build_regeneration_prompt(
        self,
        original_response: str,
        validation_result: dict,
        context,
    ) -> str:
        """
        Build a correction message appended to the message list before the
        second LLM call.  Nudges the model toward the missing elements without
        discarding prior context.
        """
        r_meta = getattr(context, "reasoning_metadata", {})
        current_stage = r_meta.get("current_stage", "current stage")

        failures_text = "\n".join(
            f"  - {f}" for f in validation_result["failures"]
        )

        is_factual_question = getattr(context, "is_factual_question", False)

        stage_lock_reminder = (
            f"\nCRITICAL: You are executing ONLY stage '{current_stage}'. "
            "Do NOT address any other stages. Produce output only for the current stage."
            if not validation_result["checks"].get("stage_coherence", True)
            else ""
        )

        label_reminder = (
            "\nCRITICAL: Your response contained internal labels ([INSIGHT:], [TENSION:], "
            "ANCHOR, FRAME, OFFER, MOVE, or similar). These must NEVER appear in the "
            "visible response. Remove them entirely — they are invisible scaffolding."
            if not validation_result["checks"].get("no_internal_labels", True)
            else ""
        )

        filler_reminder = (
            "\nCRITICAL: Your response opened with an assistant-mode or chatbot phrase "
            "('I'm here to help', 'I'll interpret', 'Please share', 'Go ahead', or similar). "
            "Remove the entire opening sentence and start directly with a concrete "
            "observation, a direct statement about the situation, or — for setup messages — "
            "a single brief sentence that does not summarize what the user said."
            if not validation_result["checks"].get("no_filler_opener", True)
            else ""
        )

        # For factual questions the correction is simple and specific:
        # remove the closing question, keep everything else.
        if is_factual_question:
            return (
                "[SYSTEM CORRECTION — DO NOT SHOW TO END USER]\n"
                "Your previous response ended with a question. This is not allowed\n"
                "for factual/explanatory questions.\n\n"
                "CORRECTION: Regenerate the response with the explanation intact but\n"
                "with the closing question removed entirely. The last sentence of the\n"
                "response must be a statement that ends with a period, not a question\n"
                "mark. Do not add any other question anywhere in the response.\n"
                f"{label_reminder}"
                f"{filler_reminder}\n"
                "Keep all explanation content from your previous response. "
                "Only remove the closing question."
            )

        return (
            "[SYSTEM CORRECTION — DO NOT SHOW TO END USER]\n"
            "Your previous response did not meet the required structure.\n"
            "Issues detected:\n"
            f"{failures_text}\n\n"
            "Please regenerate, ensuring:\n"
            "1. Enter the user's idea directly — no filler openers.\n"
            "2. Include one specific, non-obvious observation about the category\n"
            "   or market — something the user has not said themselves.\n"
            "3. Name the strategic tension: the gap between what the founder\n"
            "   is building and how the market currently behaves.\n"
            "4. End with one precise question that moves the thinking forward.\n"
            "5. Write in natural paragraphs. No bullets, no lists, no headers.\n"
            f"{stage_lock_reminder}"
            f"{label_reminder}"
            f"{filler_reminder}\n"
            "Keep everything from your previous response that was correct. "
            "Fix only what is listed above."
        )
