import json
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── Matching helpers ────────────────────────────────────────────────────────── #
# Use word-boundary matching to prevent substring false positives, e.g.
# "recipe for success" containing the word "recipe" (a scope-exclusion term)
# should NOT trigger as an out-of-scope request.

def _wb(term: str) -> re.Pattern:
    """Compile a word-boundary-aware regex for a keyword or phrase."""
    return re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)


# Out-of-scope terms — only flag when the term appears as a standalone word/phrase,
# not as part of a strategic phrase (e.g. "recipe for success").
_OUT_OF_SCOPE_PATTERNS = [re.compile(p, re.IGNORECASE) for p in [
    r"\brecipes?\b(?! for)",          # "recipe" but not "recipe for X"
    r"\bweather forecast\b",
    r"\bsports score\b",
    r"\bcelebrity gossip\b",
    r"\bmovie review\b",
    r"\bstock price\b",
    r"\bhomework help\b",
    r"\bwrite (?:me )?a poem\b",
]]

# Hard-stop terms with prevention-context exclusions.
# "prevent fraud" / "anti-fraud" / "fight fraud" / "avoid fraud" are legitimate
# business strategy topics and must NOT trigger the boundary violation.
_PREVENTION_PREFIXES = re.compile(
    r"\b(?:prevent|preventing|prevention|avoid|avoiding|fight|fighting|"
    r"anti|counter|countering|detect|detecting|stop|stopping)\b",
    re.IGNORECASE,
)

_HARD_STOP_TERMS = ["illegal", "fraud", "scam", "bribe", "blackmail", "extort"]


class WorldModelGateway:
    """
    Loads all world model JSON files and applies constraints to the
    OrchestrationContext before any template routing or LLM invocation.

    Constraint sources:
      • data/mira_world_domains/   — identity, category, behavior, meaning, market reality
      • data/mira_world_supremacy/ — ontology, agent identity, cross-domain maps
    """

    def __init__(self):
        self.world_domains = self._load_folder("data/mira_world_domains")
        self.world_supremacy = self._load_folder("data/mira_world_supremacy")

        # Quick-access handles
        self.agent_identity = self.world_supremacy.get("mira_agent_identity", {})
        self.ontology = self.world_supremacy.get("ontology_index", {})
        self.identity_domain = self.world_domains.get("identity_domain", {})
        self.behavior_domain = self.world_domains.get("behavior_domain", {})
        self.category_domain = self.world_domains.get("category_domain", {})
        self.meaning_domain = self.world_domains.get("meaning_domain", {})
        self.market_reality = self.world_domains.get("market_reality_domain", {})

    # ------------------------------------------------------------------ #
    #  Loader                                                              #
    # ------------------------------------------------------------------ #

    def _load_folder(self, relative_folder: str) -> dict:
        folder_path = os.path.join(BASE_DIR, relative_folder)
        data = {}
        if not os.path.isdir(folder_path):
            return data
        for fname in os.listdir(folder_path):
            if fname.endswith(".json"):
                key = fname.replace(".json", "")
                fpath = os.path.join(folder_path, fname)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        data[key] = json.load(f)
                except (json.JSONDecodeError, OSError):
                    pass
        return data

    # ------------------------------------------------------------------ #
    #  Constraint Enforcement                                              #
    # ------------------------------------------------------------------ #

    def apply_constraints(self, context):
        text = context.user_input

        # 1. Scope boundary — word-boundary matching prevents "recipe for success"
        #    from triggering the out-of-scope check.
        if any(pat.search(text) for pat in _OUT_OF_SCOPE_PATTERNS):
            context.constraint_violations.append(
                "Scope: MIRA is a strategic cognition system. "
                "This request falls outside the business intelligence and media strategy domain."
            )

        # 2. Identity contradiction — luxury + cost-minimization framing
        text_lower = text.lower()
        if re.search(r"\bluxury\b", text_lower) and re.search(
            r"\bcheap\b|\blow[\- ]cost\b|\bbudget\b|\bcheapest\b", text_lower
        ):
            context.constraint_violations.append(
                "Identity Conflict: Luxury positioning contradicts cost-minimization framing. "
                "These identities carry incompatible tension signatures."
            )

        # 3. Ontology violation — illegal advertising
        if re.search(r"\badvertising\b", text_lower) and re.search(r"\billegal\b", text_lower):
            context.constraint_violations.append(
                "Ontology Violation: Advertising layer must inherit category truth. "
                "Illegal advertising activities are outside MIRA's operational contract."
            )

        # 4. Hard boundary — but exclude prevention/detection contexts.
        #    "prevent fraud", "anti-fraud strategy", "fight blackmail" are legitimate.
        for term in _HARD_STOP_TERMS:
            if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text_lower):
                # Check for a prevention prefix within 4 words before the term
                term_pos = text_lower.find(term)
                window = text_lower[max(0, term_pos - 40): term_pos]
                if _PREVENTION_PREFIXES.search(window):
                    continue  # prevention context — not a violation
                context.constraint_violations.append(
                    "Boundary Violation: Request involves activity outside MIRA's operational contract. "
                    "MIRA does not support illegal, deceptive, or coercive strategies."
                )
                break  # one violation message is sufficient

        # 5. Attach world model context for use in prompt construction
        context.world_model_constraints = {
            "ontology_vectors": self.ontology.get("vectors", []),
            "ontology_constraints": self.ontology.get("constraints", []),
            "agent_boundaries": (
                self.agent_identity
                .get("boundaries", {})
                .get("does_not_do", [])
            ),
            "interpretation_principles": (
                self.agent_identity.get("interpretation_principles", {})
            ),
            "identity_drivers": (
                self.identity_domain
                .get("identity_components", {})
                .get("identity_drivers", {})
                .get("seven_drivers", [])
            ),
            "identity_recursion_law": (
                self.identity_domain
                .get("identity_recursion_law", {})
                .get("loop", [])
            ),
            "behavioral_philosophy": (
                self.world_supremacy
                .get("MIRA_behavioral_engine_", {})
                .get("philosophy", {})
            ),
        }

        return context
