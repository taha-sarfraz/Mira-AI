import json
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions", "chat_history")


class SessionMemory:
    """
    Persists per-session chat history as JSON files at:
      sessions/chat_history/{session_id}.json

    Each file is a list of message objects:
      [
        {"role": "user",      "content": "...", "timestamp": "..."},
        {"role": "assistant", "content": "...", "timestamp": "..."},
        ...
      ]

    History survives server restarts (file-based).
    """

    def __init__(self):
        os.makedirs(SESSIONS_DIR, exist_ok=True)

    # ------------------------------------------------------------------ #
    #  Core Operations                                                     #
    # ------------------------------------------------------------------ #

    def load(self, session_id: str) -> list:
        """Return the full chat history for session_id, or [] if new."""
        path = self._path(session_id)
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return []

    def save(self, session_id: str, history: list) -> None:
        """Overwrite the history file for session_id."""
        path = self._path(session_id)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2, ensure_ascii=False)

    def append(self, session_id: str, role: str, content: str) -> list:
        """
        Append a single message to the session and persist.
        Returns the updated history list.
        """
        history = self.load(session_id)
        history.append({
            "role": role,
            "content": content,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        })
        self.save(session_id, history)
        return history

    def append_exchange(
        self, session_id: str, user_content: str, assistant_content: str
    ) -> list:
        """
        Atomically append a user message and assistant response in a single
        read/write cycle.  Prevents partial persistence if the process is
        interrupted between the two writes that separate `append()` calls would
        require.

        Returns the updated history list.
        """
        ts = datetime.utcnow().isoformat() + "Z"
        history = self.load(session_id)
        history.append({"role": "user",      "content": user_content,      "timestamp": ts})
        history.append({"role": "assistant",  "content": assistant_content, "timestamp": ts})
        self.save(session_id, history)
        return history

    def clear(self, session_id: str) -> None:
        """Delete the history file for session_id."""
        path = self._path(session_id)
        if os.path.exists(path):
            os.remove(path)

    def messages_for_llm(self, session_id: str, max_turns: int = 10) -> list:
        """
        Return the last `max_turns` exchanges in the format expected by
        the OpenAI Chat API (role + content only, no timestamp).
        """
        history = self.load(session_id)
        recent = history[-(max_turns * 2):]  # each turn = 2 messages
        return [{"role": m["role"], "content": m["content"]} for m in recent]

    # ------------------------------------------------------------------ #
    #  Helpers                                                             #
    # ------------------------------------------------------------------ #

    def _path(self, session_id: str) -> str:
        # Sanitize session_id to prevent path traversal
        safe_id = "".join(c for c in session_id if c.isalnum() or c in "-_")
        return os.path.join(SESSIONS_DIR, f"{safe_id}.json")

    def list_sessions(self) -> list:
        """Return all active session IDs."""
        return [
            f.replace(".json", "")
            for f in os.listdir(SESSIONS_DIR)
            if f.endswith(".json")
        ]
