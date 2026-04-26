# MIRA AI Backend

MIRA AI Backend is a FastAPI-based cognitive orchestration engine for structured strategic reasoning. It routes user inputs through a governed reasoning pipeline, applies world-model constraints, selects the right reasoning template, calls an OpenAI model, validates the response, and persists session memory locally.

The repository also includes a Streamlit interface for testing and demonstrating the backend with live pipeline metadata.

## Features

- FastAPI backend with `/chat`, `/health`, and inspection endpoints.
- OpenAI-powered response generation through a structured prompt builder.
- World-model gate for scope, identity, ontology, and hard-stop constraints.
- Template routing for campaign, strategic framework, civic/political, local/regional, and data-partner/platform use cases.
- Per-session chat history and reasoning-stage persistence.
- Response validation with one automatic regeneration attempt.
- Streamlit UI for chat testing, template inspection, and pipeline visibility.
- Docker and Docker Compose support.

## Project Structure

```text
.
+-- app/
|   +-- api/              # FastAPI route handlers
|   +-- core/             # Orchestration, reasoning, validation, world model
|   +-- schemas/          # Pydantic request/response models
|   +-- services/         # LLM, prompt, memory, and template services
|   +-- main.py           # FastAPI application entry point
+-- data/
|   +-- mira_brain/       # MIRA reasoning and activation data
|   +-- mira_world_domains/
|   +-- mira_world_supremacy/
|   +-- reasoning_templates/
+-- streamlit_app.py      # Streamlit testing interface
+-- requirements.txt      # Python dependencies
+-- Dockerfile
+-- docker-compose.yml
```

## Requirements

- Python 3.10 or newer
- OpenAI API key
- pip

## Environment Variables

Create a `.env` file in the project root:

```env
OPENAI_API_KEY=your_openai_api_key_here
OPENAI_MODEL=gpt-4o-mini
```

`OPENAI_MODEL` is optional. If it is not set, the backend defaults to `gpt-4o-mini`.

## Local Setup

Install dependencies:

```bash
pip install -r requirements.txt
```

Run the FastAPI backend:

```bash
uvicorn app.main:app --reload
```

The API will be available at:

```text
http://localhost:8000
```

Interactive API docs:

```text
http://localhost:8000/docs
```

## Streamlit Interface

Start the FastAPI backend first:

```bash
uvicorn app.main:app --reload
```

Then open a second terminal and run:

```bash
streamlit run streamlit_app.py
```

The Streamlit app connects to:

```text
http://localhost:8000
```

Use the Streamlit interface to:

- Send chat messages to MIRA.
- View active template and reasoning stage.
- Inspect validation results.
- See full response metadata.
- Browse available reasoning templates.
- Clear or create sessions.

## Docker Usage

Build and run both services with Docker Compose:

```bash
docker compose up --build
```

Services:

- FastAPI backend: `http://localhost:8000`
- Streamlit UI: `http://localhost`

If your Docker setup uses the legacy Compose command, run:

```bash
docker-compose up --build
```

## API Usage

Health check:

```bash
curl http://localhost:8000/health
```

Chat request:

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"demo-session\",\"message\":\"Help me build a launch strategy for a new product.\"}"
```

Example response shape:

```json
{
  "message": "MIRA response text...",
  "metadata": {
    "template_used": "strategic_framework",
    "reasoning_stage": "context_diagnosis",
    "session_id": "demo-session",
    "governance": "passed_world_model",
    "validation": {
      "valid": true,
      "score": 1.0,
      "failures": []
    }
  }
}
```

## Available Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Backend status and docs link |
| `GET` | `/health` | Health check |
| `POST` | `/chat` | Main MIRA chat endpoint |
| `GET` | `/info/sessions` | List stored sessions |
| `GET` | `/info/sessions/{session_id}` | Read a session history |
| `DELETE` | `/info/sessions/{session_id}` | Clear session history and reasoning state |
| `GET` | `/info/templates` | List available templates |
| `GET` | `/info/templates/{template_name}` | Inspect one template |
| `GET` | `/info/pipeline` | View the orchestration pipeline |

## How It Works

Each `/chat` request passes through a structured orchestration flow:

1. Receive and validate the request.
2. Detect input type, such as product inquiry, factual question, transcript, task, or strategic request.
3. Apply world-model constraints.
4. Route the input to a reasoning template.
5. Load or initialize the session reasoning state.
6. Load recent session memory.
7. Build the structured system prompt.
8. Call the configured OpenAI model.
9. Strip internal reasoning markers.
10. Validate the response and regenerate once if required.
11. Save the exchange and advance the reasoning stage when appropriate.

## Request Format

`POST /chat` expects:

```json
{
  "session_id": "unique-session-id",
  "message": "Your question or strategic request"
}
```

Rules:

- `session_id` must be 1-64 characters.
- `session_id` is sanitized to alphanumeric characters, hyphens, and underscores.
- `message` must not be empty.
- `message` can be up to 8000 characters.

## Session Storage

The backend stores runtime session files locally under:

```text
sessions/
```

These files are ignored by Git because they are generated during local usage.

## Notes

- Keep `.env` private and never commit API keys.
- Internal Markdown handoff and planning files are ignored by Git.
- `README.md` is the only Markdown file intended for the public GitHub repository.
