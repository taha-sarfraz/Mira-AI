"""
TemplateRouter — routes each user request to the correct reasoning template.

Routing logic:
  1. Load routing priority + trigger terms from mira_template_routing_map_v1.json
  2. Score each template by counting trigger term matches in the user input
  3. Apply override_condition rules (civic_political beats campaign_build when
     both fire; data_partner_platform beats campaign_build when both fire)
  4. Return the highest-priority template that has at least one trigger match
  5. Fall back to 'strategic_framework' when nothing matches

Returns: (template_name: str, template_data: dict, routing_metadata: dict)
"""

import json
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TEMPLATE_FILES = {
    "campaign_build":       "data/reasoning_templates/campaign_build_template_v1.json",
    "strategic_framework":  "data/reasoning_templates/strategic_framework_template_v1.json",
    "data_partner_platform":"data/reasoning_templates/data_partner_platform_template_v1.json",
    "local_regional":       "data/reasoning_templates/local_regional_template_v1.json",
    "civic_political":      "data/reasoning_templates/civic_political_template_v1.json",
}

# Routing map lives at root of reasoning_templates (not in a sub-folder)
ROUTING_MAP_PATH = "data/reasoning_templates/mira_template_routing_map_v1.json"
INVENTORY_PATH   = "data/reasoning_templates/mira_template_inventory_v1.json"

# Hard-coded override rules (mirrors the override_condition text in the JSON):
# If both templates in the pair match, the WINNER takes the route.
OVERRIDE_RULES = [
    # (winner, loser)  — if both match, winner takes precedence
    ("civic_political",       "campaign_build"),
    ("civic_political",       "strategic_framework"),
    ("data_partner_platform", "campaign_build"),
]

# ── local_regional geo guard ──────────────────────────────────────────────── #
#
# PROBLEM this guard solves:
#   The routing map includes broad terms ("market", "geographic", "regional",
#   "county") that also appear in demographic queries. Without a guard,
#   "target market by income and gender" or "county-level demographic breakdown"
#   incorrectly route to local_regional.
#
# RULE: local_regional only activates when at least one STRONG geographic
# signal is present — a term that unambiguously anchors the request to a
# place, not a population attribute.
#
# "county" alone is NOT sufficient — it's used demographically ("county-level
# income data"). Compound forms ("county campaign", "county strategy") are.
# "market" alone is NOT sufficient — it's used generically everywhere.
# "geographic" alone is NOT sufficient — it describes a segmentation method,
# not a place.

LOCAL_REGIONAL_GEO_REQUIRED = {
    # Unambiguous place identifiers
    "dma",
    "city",
    "cities",
    "metro",
    "metropolitan",
    "neighborhood",
    "zip code",
    "zip codes",
    "postal code",
    "statewide",
    "hyperlocal",
    "hyper-local",
    # Compound terms that require geographic intent
    "local market",
    "local business",
    "local campaign",
    "local strategy",
    "local audience",
    "county market",
    "county campaign",
    "county strategy",
    "regional market",
    "regional strategy",
    "regional campaign",
    "regional audience",
    "geographic market",
    "geographic region",
    "geographic area",
    "geographic targeting",
}

# Bare terms from the routing map that are too generic to count as a
# local_regional signal on their own.  These are stripped from the
# local_regional trigger hit-list before the geo guard runs.
LOCAL_REGIONAL_EXCLUDED_TRIGGERS = {
    "market",       # too generic — "target market", "market research", "go to market"
    "geographic",   # describes a method, not a place
    "regional",     # bare word appears in "regional manager", "regional income data"
    "county",       # used demographically ("county-level HHI breakdown")
}

# Geographic trigger terms to supplement the routing map JSON.
# These appear in real local/regional requests but are absent from the JSON file.
LOCAL_REGIONAL_ADDITIONAL_TRIGGERS = {
    "zip code",
    "zip codes",
    "postal code",
    "neighborhood",
    "neighborhoods",
    "local market",
    "metro area",
    "metro market",
}

# If ANY of these demographic terms are present AND no strong geo signal
# exists, the local_regional match is suppressed.
DEMOGRAPHIC_SUPPRESSION_TERMS = {
    "age",
    "age group",
    "gender",
    "income",
    "household income",
    "hhi",
    "demographic",
    "demographics",
    "ethnicity",
    "race",
    "education level",
    "occupation",
    "psychographic",
}


class TemplateRouter:

    def __init__(self):
        self.routing_map      = self._load_json(ROUTING_MAP_PATH)
        self.template_inventory = self._load_json(INVENTORY_PATH)
        self.templates        = self._load_all_templates()

        # Cache priority order and match rules from routing map
        self._priority  = self.routing_map.get("routing_priority", list(TEMPLATE_FILES))
        self._rules     = self.routing_map.get("template_match_rules", {})
        self._guardrails = self.routing_map.get("guardrails", [])

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _term_matches(term: str, text: str) -> bool:
        """
        Word-boundary-aware match.  Prevents short terms like "city" from
        matching inside longer words like "ethnicity" or "publicity".
        Multi-word phrases (e.g. "local market") are matched as literal
        substrings with word boundaries at each end.
        """
        pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
        return bool(re.search(pattern, text))

    def route(self, user_input: str) -> tuple:
        """
        Return (template_name, template_data, routing_metadata).

        routing_metadata contains:
          matched_templates  — all templates that had at least one trigger hit
          scores             — {template_name: hit_count}
          override_applied   — bool, whether an override rule fired
          override_detail    — description if override applied
          method             — "trigger_match" | "default"
        """
        text = user_input.lower()

        # Step 1 — score every template
        scores: dict[str, int] = {}
        matched_terms: dict[str, list] = {}
        for name in self._priority:
            rule = self._rules.get(name, {})
            triggers = list(rule.get("trigger_terms", []))

            # Supplement local_regional with geo triggers absent from the JSON
            if name == "local_regional":
                triggers = triggers + list(LOCAL_REGIONAL_ADDITIONAL_TRIGGERS)

            # Use word-boundary matching to prevent substring false-positives
            # (e.g. "city" inside "ethnicity", "dma" inside "domain")
            hits = [t for t in triggers if self._term_matches(t, text)]

            # Strip excluded triggers from local_regional after matching
            if name == "local_regional":
                hits = [t for t in hits if t not in LOCAL_REGIONAL_EXCLUDED_TRIGGERS]

            scores[name] = len(hits)
            matched_terms[name] = hits

        matched = [name for name in self._priority if scores[name] > 0]

        # ── local_regional geo guard ─────────────────────────────────── #
        # Suppress local_regional when no explicit geographic term is present,
        # or when the only matching signals are demographic (age, gender, income).
        geo_guard_applied = False
        if "local_regional" in matched:
            has_geo         = any(self._term_matches(term, text) for term in LOCAL_REGIONAL_GEO_REQUIRED)
            has_demographic = any(self._term_matches(term, text) for term in DEMOGRAPHIC_SUPPRESSION_TERMS)
            if not has_geo or (has_demographic and not has_geo):
                matched.remove("local_regional")
                scores["local_regional"] = 0
                matched_terms["local_regional"] = []
                geo_guard_applied = True

        if not matched:
            meta = {
                "matched_templates": [],
                "scores": scores,
                "override_applied": False,
                "override_detail": "",
                "method": "default",
                "geo_guard_applied": geo_guard_applied,
            }
            fallback = "strategic_framework"
            return fallback, self.templates.get(fallback, {}), meta

        # Step 2 — apply override rules
        override_applied  = False
        override_detail   = ""
        selected = matched[0]  # default: highest-priority matched template

        for winner, loser in OVERRIDE_RULES:
            if winner in matched and loser in matched:
                # The priority ordering already gives winner precedence if it
                # appears earlier in self._priority; but make it explicit and
                # record the override for transparency.
                priority_winner_idx = self._priority.index(winner) if winner in self._priority else 999
                priority_loser_idx  = self._priority.index(loser)  if loser  in self._priority else 999
                if priority_winner_idx < priority_loser_idx:
                    selected = winner
                    override_applied = True
                    override_detail = (
                        f"Override: '{winner}' wins over '{loser}' — "
                        f"{self._rules.get(winner, {}).get('override_condition', '')}"
                    )
                    break  # first applicable rule wins

        if not override_applied:
            selected = matched[0]

        meta = {
            "matched_templates": matched,
            "matched_terms": {k: v for k, v in matched_terms.items() if v},
            "scores": {k: v for k, v in scores.items() if v > 0},
            "override_applied": override_applied,
            "override_detail": override_detail,
            "method": "trigger_match",
            "geo_guard_applied": geo_guard_applied,
        }

        return selected, self.templates.get(selected, {}), meta

    def get_template(self, template_name: str) -> dict:
        """Direct template lookup by name."""
        return self.templates.get(template_name, {})

    def list_templates(self) -> list:
        """Return available template names."""
        return list(self.templates.keys())

    def get_routing_map(self) -> dict:
        return self.routing_map

    # ------------------------------------------------------------------ #
    #  Loaders                                                             #
    # ------------------------------------------------------------------ #

    def _load_json(self, relative_path: str) -> dict:
        full = os.path.join(BASE_DIR, relative_path)
        if not os.path.exists(full):
            return {}
        with open(full, "r", encoding="utf-8") as f:
            return json.load(f)

    def _load_all_templates(self) -> dict:
        templates = {}
        for name, rel_path in TEMPLATE_FILES.items():
            full = os.path.join(BASE_DIR, rel_path)
            if os.path.exists(full):
                with open(full, "r", encoding="utf-8") as f:
                    templates[name] = json.load(f)
        return templates
