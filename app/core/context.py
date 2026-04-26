class OrchestrationContext:
    """
    Carries all state through the 9-step orchestration pipeline.
    Each step reads from and writes to this object.
    """

    def __init__(self, user_input: str, session_id: str):
        self.user_input = user_input
        self.session_id = session_id

        # Step 2 — World Model Gate
        self.constraint_violations: list  = []
        self.world_model_constraints: dict = {}

        # Step 3 — Template Routing
        self.template_name: str   = "strategic_framework"
        self.template_data: dict  = {}
        self.routing_metadata: dict = {}

        # Step 4 — Reasoning Engine
        self.reasoning_sequence: list = []
        self.reasoning_stage: str     = "orientation"
        self.reasoning_metadata: dict = {}

        # Step 5 — Session Memory
        self.chat_history: list = []

        # Step 6 — Prompt Construction
        self.structured_system_prompt: str = ""

        # Step 7/8 — LLM output
        self.llm_response: str = ""

        # Product inquiry flag — set by orchestration when the user is asking
        # directly about the company (RealJuice Media), the platform (MIRA),
        # or the Personas offering.  When True, stage advancement is skipped
        # and response validation requirements are relaxed.
        self.is_product_inquiry: bool = False

        # Factual question flag — set by orchestration when the user asked a
        # definitional or explanatory question (e.g. "what is python",
        # "explain node js", "how does X work").  When True, the closing-question
        # requirement is suppressed — the answer is the output.
        self.is_factual_question: bool = False

        # Transcript flag — set by orchestration when the user provides a dense
        # transcript, meeting notes, or long block of unstructured conversation.
        # When True, a structured extraction section is injected into the prompt
        # before the insight scaffold so the LLM processes the raw material
        # strategically before generating a response.
        self.is_transcript: bool = False

        # Task flag — set by orchestration when the user is asking for help with
        # a task, process, or analysis that does not require market insight or
        # strategic tension (e.g. "help me build a framework", "review this",
        # "structure this for me").  When True, insight/tension requirements are
        # suppressed and the insight engine is excluded from the prompt.
        self.is_task: bool = False

        # General
        self.metadata: dict = {}
