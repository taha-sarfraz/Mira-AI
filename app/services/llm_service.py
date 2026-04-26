import os

from openai import OpenAI


class LLMService:
    """
    Thin wrapper around the OpenAI Chat Completions API.

    API key is read from the OPENAI_API_KEY environment variable (set in .env).
    Model is read from OPENAI_MODEL env var, defaulting to gpt-4o-mini.

    The LLM receives the fully constructed message list from PromptBuilder —
    it does NOT determine its own reasoning path.
    Temperature is kept low (0.3) to enforce structured, deterministic output.
    """

    def __init__(self):
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. "
                "Add it to your .env file and restart the server."
            )
        self.client = OpenAI(api_key=api_key)
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    def generate(self, messages: list) -> str:
        """
        Invoke the LLM with the pre-constructed message list.

        messages format:
          [
            {"role": "system",    "content": "<MIRA cognitive envelope>"},
            {"role": "user",      "content": "<prior turn>"},    # history
            {"role": "assistant", "content": "<prior turn>"},    # history
            ...
            {"role": "user",      "content": "<current input>"},
          ]
        """
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=0.5,   # Balanced: structured reasoning with natural language variation
            max_tokens=2500,
        )
        return response.choices[0].message.content
