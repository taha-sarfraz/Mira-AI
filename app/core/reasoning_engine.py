"""
ReasoningEngine — manages structured reasoning state for each session.

Responsibility:
  • Read the reasoning_sequence from the selected template
  • Track which stage of the sequence is active for a given session
  • Advance the stage as the conversation progresses
  • Detect when a topic shift requires restarting the sequence
  • Provide stage metadata for context, logging, and the prompt envelope

State is persisted per session in:
  sessions/reasoning_state/{session_id}.json

State schema:
  {
    "template_name":    "campaign_build",
    "sequence":         ["identify_campaign_objective", ...],
    "current_index":    0,
    "completed_stages": ["identify_campaign_objective"],
    "is_complete":      false,
    "turn_count":       3
  }

Design principle:
  The engine does NOT execute stages — the LLM does that under instruction.
  The engine tracks WHERE in the reasoning path we are so the PromptBuilder
  can annotate the system prompt accurately and the metadata panel in the UI
  can display meaningful state information.
"""

import json
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATE_DIR = os.path.join(BASE_DIR, "sessions", "reasoning_state")

# How many turns to dwell on each stage before auto-advancing.
# For demo purposes each turn advances the stage marker.
TURNS_PER_STAGE = 1


class ReasoningEngine:

    def __init__(self):
        os.makedirs(STATE_DIR, exist_ok=True)

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #

    def initialize(self, session_id: str, template_name: str, sequence: list) -> dict:
        """
        Start or reset the reasoning state for a session.
        Called when a new template is selected or a topic shift is detected.
        Returns the initial state dict.
        """
        state = {
            "template_name":    template_name,
            "sequence":         sequence,
            "current_index":    0,
            "completed_stages": [],
            "is_complete":      False,
            "turn_count":       0,
            "started_at":       datetime.utcnow().isoformat() + "Z",
            "last_updated":     datetime.utcnow().isoformat() + "Z",
        }
        self._save(session_id, state)
        return state

    def load_or_initialize(
        self,
        session_id: str,
        template_name: str,
        sequence: list,
    ) -> dict:
        """
        Load existing state for the session.  If no state exists, or if the
        template has changed (topic shift), initialize fresh state.
        Returns the current state dict.
        """
        existing = self._load(session_id)

        # No state yet, or template changed → start fresh
        if not existing or existing.get("template_name") != template_name:
            return self.initialize(session_id, template_name, sequence)

        # Sequence changed (template file updated) → re-init
        if existing.get("sequence") != sequence:
            return self.initialize(session_id, template_name, sequence)

        return existing

    def advance(self, session_id: str) -> dict:
        """
        Move the stage pointer forward by one position and persist.
        Returns the updated state dict.
        """
        state = self._load(session_id)
        if not state:
            return {}

        seq   = state.get("sequence", [])
        idx   = state.get("current_index", 0)
        state["turn_count"] = state.get("turn_count", 0) + 1

        if idx < len(seq):
            current_stage = seq[idx]
            completed = state.get("completed_stages", [])
            if current_stage not in completed:
                completed.append(current_stage)
            state["completed_stages"] = completed

        next_idx = idx + 1
        if next_idx >= len(seq):
            state["current_index"] = len(seq) - 1
            state["is_complete"]   = True
        else:
            state["current_index"] = next_idx
            state["is_complete"]   = False

        state["last_updated"] = datetime.utcnow().isoformat() + "Z"
        self._save(session_id, state)
        return state

    def get_stage_metadata(self, state: dict) -> dict:
        """
        Extract a clean metadata block from the state dict for use in
        context, logging, and API responses.
        """
        seq   = state.get("sequence", [])
        idx   = state.get("current_index", 0)
        total = len(seq)

        current_stage = seq[idx] if idx < total else (seq[-1] if seq else "complete")
        next_stage    = seq[idx + 1] if (idx + 1) < total else None
        remaining     = seq[idx:] if idx < total else []

        return {
            "current_stage":     current_stage,
            "current_index":     idx,
            "total_stages":      total,
            "completed_stages":  state.get("completed_stages", []),
            "remaining_stages":  remaining,
            "next_stage":        next_stage,
            "is_complete":       state.get("is_complete", False),
            "turn_count":        state.get("turn_count", 0),
            "template_name":     state.get("template_name", ""),
        }

    def get_active_template(self, session_id: str) -> str | None:
        """
        Return the template_name of an active (non-complete) session, or None.

        Used by OrchestrationService to preserve template continuity when a
        follow-up message (e.g. "ok", "continue") falls back to the default
        route and would otherwise reset mid-session reasoning state.
        """
        state = self._load(session_id)
        if not state:
            return None
        if state.get("is_complete", True):
            return None
        return state.get("template_name")

    def reset(self, session_id: str) -> None:
        """Remove reasoning state for a session (e.g. when chat is cleared)."""
        path = self._state_path(session_id)
        if os.path.exists(path):
            os.remove(path)

    # ------------------------------------------------------------------ #
    #  Persistence                                                         #
    # ------------------------------------------------------------------ #

    def _load(self, session_id: str) -> dict:
        path = self._state_path(session_id)
        if not os.path.exists(path):
            return {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}

    def _save(self, session_id: str, state: dict) -> None:
        path = self._state_path(session_id)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)

    def _state_path(self, session_id: str) -> str:
        safe_id = "".join(c for c in session_id if c.isalnum() or c in "-_")
        return os.path.join(STATE_DIR, f"{safe_id}.json")
