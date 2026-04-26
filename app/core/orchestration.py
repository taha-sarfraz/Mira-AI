"""
OrchestrationService — the 9-step cognitive pipeline.

Pipeline:
  1.  Request Interception      — receive and wrap the user input
  2.  World Model Gate          — apply identity, ontology, and boundary constraints
  3.  Template Routing          — select reasoning template (with override rules)
  3b. Template Preservation     — keep existing template if follow-up falls to default
  4.  Reasoning Engine          — load/advance session reasoning state
  5.  Session Memory Load       — retrieve prior conversation context
  6.  Prompt Construction       — build the structured cognitive envelope
  7.  LLM Invocation            — governed LLM call (not free reasoning)
  7b. Marker Extraction         — strip [INSIGHT: ...] and [TENSION: ...]; log for observability
  8.  Response Validation       — structural + identity check; regenerate once if needed
  9.  Memory Persistence        — store exchange atomically + advance reasoning stage
"""

import logging
import re

from app.core.context import OrchestrationContext

# ── Product inquiry detection patterns ───────────────────────────────────── #
# Matches direct questions about the company (RealJuice Media), the platform
# (MIRA), or the Personas offering.  When matched, the pipeline flags the turn
# as a product inquiry: stage advancement is skipped and validation is relaxed.
_PRODUCT_INQUIRY_PATTERNS = [
    # Direct MIRA identity questions
    r"\bwhat is mira\b",
    r"\bwhat does mira do\b",
    r"\bhow does mira work\b",
    r"\bwho (?:built|created|made|owns?) mira\b",
    r"\btell me about mira\b",
    r"\bexplain mira\b",
    r"\bwhat(?:'s| is) mira'?s? (?:background|story|purpose|mission|focus)\b",
    # RealJuice Media
    r"\bwhat is realjuice\b",
    r"\bwho (?:is|are) realjuice\b",
    r"\brealjuice media\b",
    # Who are you / who built you
    r"\bwho (?:are you|made you|built you|is behind (?:you|mira))\b",
    r"\bintroduce yourself\b",
    # Platform / product / service / company
    r"\bwhat (?:is|are) (?:your|mira'?s?) (?:offering|product|platform|service|company)\b",
    r"\bwhat (?:does|do) (?:your|this) platform (?:do|provide|offer)\b",
    r"\bwhat (?:does|do) (?:your|this) system (?:do|provide|offer)\b",
    r"\bwhat (?:company|firm) (?:is|are) (?:you|this|mira)\b",
    r"\bwhat (?:company|firm) (?:do you|does mira) (?:belong to|represent|come from)\b",
    # What do you do / what can you do
    r"\bwhat (?:do you|does mira) (?:do|offer|provide|specialize in)\b",
    r"\bwhat (?:do you|does mira) (?:actually )?(?:do|focus on|work on)\b",
    r"\bwhat can you (?:do|help with|offer|help me with)\b",
    r"\bwhat (?:do you|does mira) specialize in\b",
    # Tell me / explain
    r"\btell me about (?:your )?(?:company|platform|product|service|personas?|realjuice)\b",
    r"\bexplain (?:your )?(?:company|platform|personas?|what you do)\b",
    # Personas
    r"\bwhat (?:is|are) (?:your|the|mira'?s?) personas?\b",
    r"\bwhat (?:is|are) (?:your|the|mira'?s?) persona (?:system|framework|offering|product)\b",
    r"\bhow (?:do|does) (?:your|mira'?s?) personas? work\b",
    r"\btell me about (?:your |mira'?s? )?personas?\b",
    r"\bexplain (?:your |mira'?s? )?personas?\b",
    # Mission / purpose
    r"\bwhat(?:'s| is) (?:your|mira'?s?) (?:background|story|purpose|mission)\b",
]

_PRODUCT_INQUIRY_RE = re.compile(
    "|".join(_PRODUCT_INQUIRY_PATTERNS),
    re.IGNORECASE,
)

# ── Factual question detection ────────────────────────────────────────────── #
# Matches definitional / explanatory questions that ask about a concept, tool,
# or term — NOT about a business situation.  Anchored to match from the start
# of the stripped, lowercased input.
#
# Examples that match: "what is python", "explain node js", "how does REST work"
# Examples that do NOT match (caught by _STRATEGIC_OVERRIDE_RE): "what is the
# best strategy for our brand", "explain how we should position our product"
_FACTUAL_QUESTION_RE = re.compile(
    r"^(?:"
    r"what (?:is|are|was|were) (?:a |an |the )?"       # "what is python"
    r"|what'?s (?:a |an |the )?"                        # "what's python"
    r"|explain (?:a |an |the )?"                        # "explain node js"
    r"|define (?:a |an |the )?"                         # "define an API"
    r"|how (?:does|do) .+? work"                        # "how does REST work"
    r"|what does .+ (?:mean|stand for)"                 # "what does API mean"
    r"|(?:can|could) you explain"                       # "can you explain X"
    r"|what(?:'s| is) the difference between"           # "what's the difference between"
    r"|difference between"                              # "difference between X and Y"
    r"|tell me (?:a bit )?(?:about|what) (?:a |an |the )?(?!your|mira|realjuice)"  # "tell me about X" (non-product)
    r")",
    re.IGNORECASE,
)

# Strategic intent override — if any of these appear, the input is a business
# situation request, not a concept definition, even if it starts with "what is".
_STRATEGIC_OVERRIDE_RE = re.compile(
    r"\b(?:"
    r"for (?:my|our) (?:brand|company|business|campaign|product|team|startup|client)"
    r"|should (?:we|i)\b"
    r"|help (?:me|us)\b"
    r"|our (?:brand|company|business|campaign|strategy|product|audience)"
    r"|my (?:brand|company|business|campaign|strategy|product|startup)"
    r")\b",
    re.IGNORECASE,
)
# ── Transcript / dense-input detection ───────────────────────────────────── #
# Two-tier detection:
#   Tier 1 — strong signals: speaker labels, timestamps, dialogue markers,
#             or explicit headers ("transcript", "meeting notes").
#             Any input ≥ TRANSCRIPT_SOFT_MIN chars with at least one of these.
#   Tier 2 — length alone: inputs ≥ TRANSCRIPT_HARD_MIN chars are treated as
#             dense regardless of explicit signals.
#
# Excluded: product inquiries and factual questions (handled separately).

_TRANSCRIPT_SOFT_MIN = 500   # chars — require length + signal
_TRANSCRIPT_HARD_MIN = 1200  # chars — length alone is sufficient

# ── Task / process input detection ───────────────────────────────────────── #
# Matches inputs where the user is asking for help with a structured task,
# process, or analysis — not a market or strategy question.  When matched,
# insight and tension requirements are suppressed.
_TASK_INPUT_RE = re.compile(
    r"^(?:"
    r"help me (?:build|create|make|design|write|draft|structure|organize|develop|map out|put together)\b"
    r"|build (?:me |us )?(?:a |an )?(?:framework|template|plan|outline|structure|checklist|model|guide)\b"
    r"|(?:review|analyze|analyse|go through|look at|read) (?:this|my|the)\b"
    r"|(?:extract|pull out|identify|find) (?:the |key )?\w+ from\b"
    r"|(?:structure|organize|organise|summarize|summarise|break down) (?:this|my|the)\b"
    r"|(?:interpret|process|work through|make sense of) (?:this|my|the)\b"
    r"|(?:here is|here's|i have|i've got|i'm sharing|i am sharing|take a look at|i want you to (?:review|look at|analyze))\b"
    r")",
    re.IGNORECASE,
)

# Strategic override — if the user mentions their brand/company/audience
# alongside a task phrase, treat it as a strategy turn not a pure task.
_TASK_STRATEGIC_OVERRIDE_RE = re.compile(
    r"\b(?:"
    r"(?:my|our) (?:brand|company|business|campaign|product|startup|audience|market|strategy)"
    r"|position(?:ing)?\b|launch(?:ing)?\b|compet(?:e|ing|ition)\b"
    r")\b",
    re.IGNORECASE,
)

_TRANSCRIPT_SIGNAL_RE = re.compile(
    r"(?:"
    r"\b[A-Z][a-zA-Z]+\s*:"                        # Speaker labels: "John:", "Sarah:"
    r"|\bSpeaker\s*\d+\s*:"                         # "Speaker 1:", "Speaker 2:"
    r"|\b(?:Q|A)\s*:"                               # Q&A format
    r"|\[\d{1,2}:\d{2}(?::\d{2})?\]"               # Timestamps [0:00], [1:23:45]
    r"|\b\d{1,2}:\d{2}\s*(?:AM|PM)\b"              # "10:30 AM"
    r"|\b(?:transcript|meeting notes?|call notes?"
    r"|interview with|recorded call|session notes?|call recording)\b"
    r"|\n\s*[-─—]{3,}"                              # Horizontal rules --- / ───
    r"|\n\s*\*{3,}"                                 # *** separators
    r")",
    re.IGNORECASE,
)

from app.core.reasoning_engine import ReasoningEngine
from app.core.response_validator import ResponseValidator
from app.services.template_router import TemplateRouter
from app.services.session_memory import SessionMemory
from app.services.prompt_builder import PromptBuilder

logger = logging.getLogger("mira.orchestration")

# Message shown when the LLM call itself fails (API error, rate limit, etc.)
_LLM_ERROR_MESSAGE = (
    "MIRA encountered a problem reaching the reasoning engine. "
    "Please try again in a moment. "
    "If the issue persists, check that the OPENAI_API_KEY is valid and the model is available."
)


class OrchestrationService:

    def __init__(self, world_model_gateway, llm_service):
        self.world_model      = world_model_gateway
        self.llm              = llm_service
        self.router           = TemplateRouter()
        self.memory           = SessionMemory()
        self.prompt_builder   = PromptBuilder()
        self.reasoning_engine = ReasoningEngine()
        self.validator        = ResponseValidator()

    # ------------------------------------------------------------------ #
    #  Main Pipeline                                                       #
    # ------------------------------------------------------------------ #

    def process(self, user_input: str, session_id: str) -> dict:

        # ── STEP 1: Request Interception ─────────────────────────────── #
        logger.info("[1] Request intercepted | session=%s | input_len=%d",
                    session_id, len(user_input))
        context = OrchestrationContext(
            user_input=user_input,
            session_id=session_id,
        )

        # ── STEP 1b: Input Type Detection ────────────────────────────── #
        # Detect direct questions about RealJuice Media, MIRA, or Personas.
        context.is_product_inquiry = bool(_PRODUCT_INQUIRY_RE.search(user_input))
        if context.is_product_inquiry:
            logger.info("[1b] Product inquiry detected | session=%s", session_id)

        # Detect generic factual/definitional questions (only if not already
        # caught as a product inquiry — that takes priority).
        if not context.is_product_inquiry:
            stripped = user_input.strip()
            is_factual = bool(_FACTUAL_QUESTION_RE.match(stripped))
            has_strategic_override = bool(_STRATEGIC_OVERRIDE_RE.search(stripped))
            context.is_factual_question = is_factual and not has_strategic_override
            if context.is_factual_question:
                logger.info("[1b] Factual question detected | session=%s", session_id)

        # Detect dense transcripts / long conversation blocks.
        # Only applies to strategic turns — product inquiries and factual
        # questions are handled by their own modes.
        if not context.is_product_inquiry and not context.is_factual_question:
            input_len = len(user_input.strip())
            has_signal = bool(_TRANSCRIPT_SIGNAL_RE.search(user_input))
            context.is_transcript = (
                (input_len >= _TRANSCRIPT_SOFT_MIN and has_signal)
                or input_len >= _TRANSCRIPT_HARD_MIN
            )
            if context.is_transcript:
                logger.info(
                    "[1b] Transcript detected | len=%d | signals=%s | session=%s",
                    input_len, has_signal, session_id,
                )

        # Detect task / process inputs — only when not already classified.
        # These are inputs where the user wants help executing a task, not
        # solving a market or strategy problem.  Insight and tension are not
        # required for these turns.
        if (not context.is_product_inquiry
                and not context.is_factual_question
                and not context.is_transcript):
            stripped = user_input.strip()
            is_task_match = bool(_TASK_INPUT_RE.match(stripped))
            has_strategic = bool(_TASK_STRATEGIC_OVERRIDE_RE.search(stripped))
            context.is_task = is_task_match and not has_strategic
            if context.is_task:
                logger.info("[1b] Task input detected | session=%s", session_id)

        # ── STEP 2: World Model Gate ──────────────────────────────────── #
        context = self.world_model.apply_constraints(context)
        logger.info("[2] World model evaluated | violations=%d | session=%s",
                    len(context.constraint_violations), session_id)

        if context.constraint_violations:
            logger.warning("[2] BLOCKED by world model | session=%s | violations=%s",
                           session_id, context.constraint_violations)
            return {
                "message": self._build_constraint_response(context),
                "metadata": {
                    "template_used":      "none",
                    "reasoning_stage":    "blocked",
                    "reasoning_sequence": [],
                    "reasoning_metadata": {},
                    "session_id":         session_id,
                    "violations":         context.constraint_violations,
                    "governance":         "blocked_by_world_model",
                    "validation":         {},
                    "routing_metadata":   {},
                },
            }

        # ── STEP 3: Template Routing ──────────────────────────────────── #
        template_name, template_data, routing_meta = self.router.route(user_input)
        logger.info("[3] Template selected | template=%s | method=%s | override=%s | session=%s",
                    template_name, routing_meta.get("method"), routing_meta.get("override_applied"), session_id)

        # ── STEP 3b: Template Preservation ───────────────────────────── #
        # If routing fell back to the default (no trigger matched — e.g. "ok",
        # "continue", short follow-ups), preserve the active session template
        # rather than resetting mid-session reasoning state.
        # Only override when there is an explicit trigger match for a new topic.
        if routing_meta.get("method") == "default":
            active_template = self.reasoning_engine.get_active_template(session_id)
            if active_template and active_template != "strategic_framework":
                preserved_data = self.router.get_template(active_template)
                if preserved_data:
                    template_name = active_template
                    template_data = preserved_data
                    routing_meta["template_preserved"] = True
                    routing_meta["preserved_from"]     = active_template
                    logger.info("[3b] Template preserved | kept=%s | session=%s",
                                active_template, session_id)
            else:
                routing_meta["template_preserved"] = False
        else:
            routing_meta["template_preserved"] = False

        context.template_name    = template_name
        context.template_data    = template_data
        context.routing_metadata = routing_meta

        # ── STEP 4: Reasoning Engine ──────────────────────────────────── #
        sequence = template_data.get("reasoning_sequence", [])
        r_state  = self.reasoning_engine.load_or_initialize(
            session_id, template_name, sequence
        )
        r_meta   = self.reasoning_engine.get_stage_metadata(r_state)

        context.reasoning_sequence = sequence
        context.reasoning_stage    = r_meta["current_stage"]
        context.reasoning_metadata = r_meta

        logger.info("[4] Reasoning stage | stage=%s (%d/%d) | complete=%s | session=%s",
                    r_meta["current_stage"],
                    r_meta["current_index"] + 1,
                    r_meta["total_stages"],
                    r_meta["is_complete"],
                    session_id)

        # ── STEP 5: Session Memory Load ───────────────────────────────── #
        context.chat_history = self.memory.messages_for_llm(session_id, max_turns=10)
        logger.info("[5] Session memory loaded | turns=%d | session=%s",
                    len(context.chat_history) // 2, session_id)

        # ── STEP 6: Prompt Construction ───────────────────────────────── #
        messages = self.prompt_builder.build_messages(context)
        context.structured_system_prompt = messages[0]["content"]
        logger.info("[6] Prompt constructed | messages=%d | session=%s",
                    len(messages), session_id)

        # ── STEP 7: LLM Invocation ────────────────────────────────────── #
        logger.info("[7] LLM invoked | session=%s", session_id)
        try:
            response_text = self.llm.generate(messages)
        except Exception as exc:
            logger.error("[7] LLM error | session=%s | error=%s", session_id, exc)
            return {
                "message": _LLM_ERROR_MESSAGE,
                "metadata": {
                    "template_used":      template_name,
                    "reasoning_stage":    r_meta["current_stage"],
                    "reasoning_sequence": sequence,
                    "reasoning_metadata": {
                        "current_index":    r_meta["current_index"],
                        "total_stages":     r_meta["total_stages"],
                        "completed_stages": r_meta["completed_stages"],
                        "remaining_stages": r_meta.get("remaining_stages", []),
                        "next_stage":       r_meta.get("next_stage"),
                        "is_complete":      r_meta.get("is_complete", False),
                        "turn_count":       r_meta["turn_count"],
                    },
                    "session_id":         session_id,
                    "governance":         "passed_world_model",
                    "history_turns":      len(context.chat_history) // 2,
                    "validation":         {},
                    "routing_metadata":   routing_meta,
                    "llm_error":          str(exc),
                },
            }
        logger.info("[7] LLM response received | len=%d | session=%s",
                    len(response_text), session_id)

        # ── STEP 7b: Internal Marker Extraction ──────────────────────── #
        # Strip [INSIGHT: ...] and [TENSION: ...] markers the LLM was
        # instructed to write at the top of every response.  These are
        # internal scaffolding that ground the response in a specific
        # strategic observation and tension before writing — they must
        # never reach the user.
        insight_text, tension_text, response_text = self._extract_internal_markers(response_text)
        if insight_text:
            logger.info("[7b] Insight extracted | insight=%.120s | session=%s",
                        insight_text, session_id)
        if tension_text:
            logger.info("[7b] Tension extracted | tension=%.120s | session=%s",
                        tension_text, session_id)
        if not insight_text and not tension_text:
            logger.debug("[7b] No internal markers found in response | session=%s",
                         session_id)

        # ── STEP 8: Response Validation ───────────────────────────────── #
        validation = self.validator.validate(response_text, context, attempt=1)
        logger.info("[8] Validation | valid=%s | score=%.2f | session=%s",
                    validation["valid"], validation["score"], session_id)

        if validation["regenerate"]:
            logger.warning("[8] Regenerating response | failures=%s | session=%s",
                           validation["failures"], session_id)
            correction_msg = self.validator.build_regeneration_prompt(
                response_text, validation, context
            )
            regen_messages = messages + [
                {"role": "assistant", "content": response_text},
                {"role": "user",      "content": correction_msg},
            ]
            try:
                response_text = self.llm.generate(regen_messages)
            except Exception as exc:
                logger.error("[8] Regen LLM error | session=%s | error=%s", session_id, exc)
                # Use the first (imperfect) response rather than failing entirely
            else:
                # Strip internal markers from regenerated response too
                _, _, response_text = self._extract_internal_markers(response_text)
                validation = self.validator.validate(response_text, context, attempt=2)
                logger.info("[8] Regeneration complete | valid=%s | score=%.2f | session=%s",
                            validation["valid"], validation["score"], session_id)

        # ── STEP 9: Memory Persistence + Reasoning Stage Advance ─────── #
        # Atomic write: both user and assistant messages persisted in one file op.
        self.memory.append_exchange(session_id, user_input, response_text)

        # Skip stage advancement for product inquiries, factual questions, and
        # task inputs — none of these consume a reasoning stage.
        if context.is_product_inquiry or context.is_factual_question or context.is_task:
            updated_r_meta = r_meta
            if context.is_product_inquiry:
                reason = "product inquiry"
            elif context.is_factual_question:
                reason = "factual question"
            else:
                reason = "task input"
            logger.info("[9] Memory saved | stage unchanged (%s) | session=%s", reason, session_id)
        else:
            updated_r_state = self.reasoning_engine.advance(session_id)
            updated_r_meta  = self.reasoning_engine.get_stage_metadata(updated_r_state)
            logger.info("[9] Memory saved | next_stage=%s | is_complete=%s | session=%s",
                        updated_r_meta.get("current_stage"),
                        updated_r_meta.get("is_complete"),
                        session_id)

        return {
            "message": response_text,
            "metadata": {
                "template_used":      template_name,
                "reasoning_stage":    r_meta["current_stage"],
                "reasoning_sequence": sequence,
                "reasoning_metadata": {
                    # current_index / current_stage reflect the stage just executed
                    "current_index":    r_meta["current_index"],
                    "total_stages":     r_meta["total_stages"],
                    # completed_stages from post-advance so the executed stage is included
                    "completed_stages": updated_r_meta.get("completed_stages", []),
                    "remaining_stages": r_meta.get("remaining_stages", []),
                    "next_stage":       updated_r_meta.get("current_stage"),
                    "is_complete":      updated_r_meta.get("is_complete", False),
                    "turn_count":       updated_r_meta.get("turn_count", 0),
                },
                "session_id":         session_id,
                "governance":         "passed_world_model",
                "history_turns":      len(context.chat_history) // 2,
                "validation": {
                    "valid":    validation["valid"],
                    "score":    validation["score"],
                    "failures": validation["failures"],
                },
                "routing_metadata": routing_meta,
            },
        }

    # ------------------------------------------------------------------ #
    #  Helpers                                                             #
    # ------------------------------------------------------------------ #

    def _extract_internal_markers(self, response_text: str) -> tuple:
        """
        Extract and strip all internal scaffolding markers from an LLM response.

        Markers handled:
          [INSIGHT: ...]  — non-obvious category/market observation
          [TENSION: ...]  — founder opportunity vs. market reality gap

        Two-pass approach per marker:
          Pass 1 — extract the text content from the first occurrence anywhere.
          Pass 2 — strip every occurrence globally, regardless of position,
                   whitespace, or multi-line formatting.

        This handles cases where the LLM places a marker mid-response,
        adds blank lines before it, or uses slight formatting variations.

        Returns:
          (insight_text, tension_text, cleaned_response)
          Any text value is "" if the corresponding marker was not found.
        """
        insight_text = ""
        tension_text = ""

        # Extract insight text
        insight_match = re.search(
            r"\[INSIGHT:\s*(.*?)\]",
            response_text,
            re.DOTALL | re.IGNORECASE,
        )
        if insight_match:
            insight_text = insight_match.group(1).strip()

        # Extract tension text
        tension_match = re.search(
            r"\[TENSION:\s*(.*?)\]",
            response_text,
            re.DOTALL | re.IGNORECASE,
        )
        if tension_match:
            tension_text = tension_match.group(1).strip()

        # Strip ALL marker occurrences globally
        cleaned = re.sub(
            r"\[INSIGHT:.*?\]\s*\n?",
            "",
            response_text,
            flags=re.DOTALL | re.IGNORECASE,
        )
        cleaned = re.sub(
            r"\[TENSION:.*?\]\s*\n?",
            "",
            cleaned,
            flags=re.DOTALL | re.IGNORECASE,
        ).strip()

        return insight_text, tension_text, cleaned

    def _build_constraint_response(self, context: OrchestrationContext) -> str:
        violations = "; ".join(context.constraint_violations)
        return (
            "MIRA cannot proceed with this request. "
            "A structural conflict was detected before reasoning could begin.\n\n"
            f"Issue: {violations}\n\n"
            "Please reframe your request within the strategic domain and try again."
        )
