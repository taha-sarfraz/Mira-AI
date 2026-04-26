"""
MIRA — Cognitive Orchestration Testing Interface
Run with: streamlit run streamlit_app.py

Requires the FastAPI backend running at BACKEND_URL (default: localhost:8000).
"""

import uuid
import requests
import streamlit as st

BACKEND_URL = "http://localhost:8000"

# ─── Page Setup ──────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="MIRA — Cognitive Engine",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─── Session State Init ───────────────────────────────────────────────────────

if "session_id"     not in st.session_state:
    st.session_state.session_id     = str(uuid.uuid4())[:8]
if "messages"       not in st.session_state:
    st.session_state.messages       = []
if "last_metadata"  not in st.session_state:
    st.session_state.last_metadata  = {}

# ─── Helpers ──────────────────────────────────────────────────────────────────

def backend_ok() -> bool:
    try:
        r = requests.get(f"{BACKEND_URL}/health", timeout=2)
        return r.status_code == 200
    except Exception:
        return False


def clear_session():
    try:
        requests.delete(
            f"{BACKEND_URL}/info/sessions/{st.session_state.session_id}",
            timeout=3,
        )
    except Exception:
        pass
    st.session_state.messages      = []
    st.session_state.last_metadata = {}


def _label(stage: str) -> str:
    return stage.replace("_", " ").title()


def render_reasoning_sequence(meta: dict):
    """
    Render the full reasoning sequence with per-stage status icons.
    Shows:
      ✅  completed stages (struck through)
      ▶   active stage (bold, highlighted)
      ○   pending stages (grayed out)
    Plus a progress bar and completed / remaining counts.
    """
    seq          = meta.get("reasoning_sequence", [])
    r_meta       = meta.get("reasoning_metadata", {})
    active_idx   = r_meta.get("current_index", 0)
    completed    = set(r_meta.get("completed_stages", []))
    remaining    = r_meta.get("remaining_stages", [])
    total        = r_meta.get("total_stages", len(seq))
    is_complete  = r_meta.get("is_complete", False)
    turn_count   = r_meta.get("turn_count", 0)

    if not seq:
        return

    st.markdown("**Reasoning Sequence:**")
    for i, step in enumerate(seq):
        label = _label(step)
        if step in completed and i < active_idx:
            st.markdown(f"  ✅ ~~{label}~~")
        elif i == active_idx and not is_complete:
            st.markdown(f"  **▶ {label}**  ← active")
        elif is_complete and step in completed:
            st.markdown(f"  ✅ ~~{label}~~")
        else:
            st.markdown(f"  ○ {label}")

    progress = min((active_idx + 1) / max(total, 1), 1.0) if not is_complete else 1.0
    st.progress(
        progress,
        text=f"Stage {active_idx + 1} of {total}  ·  turn {turn_count}"
             + ("  · **complete**" if is_complete else ""),
    )

    # Completed / remaining counts
    n_done      = len(completed)
    n_remaining = len(remaining) - (0 if is_complete else 1)  # exclude active from remaining count
    col_a, col_b = st.columns(2)
    with col_a:
        st.metric("Completed", n_done)
    with col_b:
        st.metric("Remaining", max(n_remaining, 0))

    # Remaining stages list (excluding the active one)
    future = [s for s in remaining if s not in completed][1:] if not is_complete else []
    if future:
        with st.expander("Upcoming stages", expanded=False):
            for s in future:
                st.markdown(f"  ○ {_label(s)}")


# ─── Sidebar ─────────────────────────────────────────────────────────────────

with st.sidebar:
    st.title("MIRA")
    st.caption("Cognitive Orchestration Engine")
    st.divider()

    # ── Session control ──────────────────────────────────────────────────── #
    st.subheader("Session")

    col_id, col_new = st.columns([3, 1])
    with col_id:
        session_input = st.text_input(
            "Session ID",
            value=st.session_state.session_id,
            label_visibility="collapsed",
            placeholder="Session ID",
        )
    with col_new:
        if st.button("New", use_container_width=True):
            clear_session()
            st.session_state.session_id = str(uuid.uuid4())[:8]
            st.rerun()

    if session_input != st.session_state.session_id:
        st.session_state.session_id    = session_input
        st.session_state.messages      = []
        st.session_state.last_metadata = {}

    if st.button("Clear Chat", use_container_width=True):
        clear_session()
        st.rerun()

    st.divider()

    # ── Pipeline Status ───────────────────────────────────────────────────── #
    st.subheader("Pipeline Status")
    meta = st.session_state.last_metadata

    if meta:
        # Governance badge
        governance = meta.get("governance", "—")
        gov_color  = "#28a745" if governance == "passed_world_model" else "#dc3545"
        st.markdown(
            f"**Governance:** <span style='color:{gov_color}'>{governance}</span>",
            unsafe_allow_html=True,
        )

        # Template
        template = meta.get("template_used", "—")
        st.markdown(f"**Template:** `{template}`")

        # Active reasoning stage
        r_meta     = meta.get("reasoning_metadata", {})
        stage      = meta.get("reasoning_stage", "—")
        active_idx = r_meta.get("current_index", 0)
        total      = r_meta.get("total_stages", 0)
        st.markdown(
            f"**Active Stage:** `{stage}` "
            f"<span style='color:#888'>({active_idx + 1} of {total})</span>",
            unsafe_allow_html=True,
        )

        # Next stage
        next_stage = r_meta.get("next_stage")
        if next_stage:
            st.caption(f"Next: {_label(next_stage)}")

        # History turns
        history_turns = meta.get("history_turns", 0)
        st.markdown(f"**History Turns:** `{history_turns}`")

        # Routing detail
        routing = meta.get("routing_metadata", {})
        if routing.get("override_applied"):
            st.info(f"Override: {routing.get('override_detail', '')}")
        if routing.get("matched_terms"):
            terms_flat = [t for terms in routing["matched_terms"].values() for t in terms]
            st.caption(f"Trigger terms: {', '.join(terms_flat[:6])}")
        if routing.get("geo_guard_applied"):
            st.caption("Geo guard applied — local_regional suppressed")

        # Validation
        val = meta.get("validation", {})
        if val:
            v_score = val.get("score", 0)
            v_valid = val.get("valid", False)
            v_color = "#28a745" if v_valid else "#e67e22"
            st.markdown(
                f"**Validation:** <span style='color:{v_color}'>"
                f"{'pass' if v_valid else 'warn'} ({v_score:.2f})</span>",
                unsafe_allow_html=True,
            )
            v_failures = val.get("failures", [])
            if v_failures:
                with st.expander("Validation details", expanded=False):
                    for f in v_failures:
                        st.warning(f)

        # World model violations
        violations = meta.get("violations", [])
        if violations:
            st.error("World Model Violations")
            for v in violations:
                st.warning(v)

        st.divider()

        # Reasoning sequence progress
        render_reasoning_sequence(meta)

    else:
        st.caption("Send a message to see pipeline status.")

    st.divider()

    # ── Backend status ────────────────────────────────────────────────────── #
    st.subheader("Backend")
    if backend_ok():
        st.success("Connected  ·  localhost:8000")
    else:
        st.error("Offline — run:\nuvicorn app.main:app --reload")

    # Template inspector
    with st.expander("Template inspector", expanded=False):
        try:
            tmpl_resp = requests.get(f"{BACKEND_URL}/info/templates", timeout=3)
            if tmpl_resp.status_code == 200:
                tmpl_data = tmpl_resp.json()
                selected_tmpl = st.selectbox(
                    "Select template",
                    tmpl_data.get("templates", []),
                    label_visibility="collapsed",
                )
                if selected_tmpl:
                    detail = requests.get(
                        f"{BACKEND_URL}/info/templates/{selected_tmpl}", timeout=3
                    ).json()
                    st.json(detail)
        except Exception:
            st.caption("Backend unavailable.")

# ─── Main Chat Area ───────────────────────────────────────────────────────────

st.title("MIRA — Cognitive Orchestration Interface")
st.caption(
    f"Session: `{st.session_state.session_id}`  ·  "
    "All reasoning follows World Model constraints + structured template paths."
)
st.divider()

# Render message history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# ─── Chat Input ───────────────────────────────────────────────────────────────

user_input = st.chat_input("Ask MIRA a strategic question...")

if user_input:
    st.session_state.messages.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        with st.spinner("MIRA reasoning..."):
            try:
                resp = requests.post(
                    f"{BACKEND_URL}/chat",
                    json={
                        "session_id": st.session_state.session_id,
                        "message":    user_input,
                    },
                    timeout=90,
                )

                if resp.status_code == 200:
                    data     = resp.json()
                    answer   = data.get("message", "No response returned.")
                    metadata = data.get("metadata", {})

                    st.markdown(answer)
                    st.session_state.messages.append(
                        {"role": "assistant", "content": answer}
                    )
                    st.session_state.last_metadata = metadata

                    # Inline metadata expander (full JSON)
                    with st.expander("Full response metadata", expanded=False):
                        st.json(metadata)

                else:
                    err = f"Backend error: HTTP {resp.status_code}\n{resp.text}"
                    st.error(err)
                    st.session_state.messages.append(
                        {"role": "assistant", "content": err}
                    )

            except requests.exceptions.ConnectionError:
                err = (
                    "Cannot reach the MIRA backend.\n\n"
                    "Start it with:\n```\nuvicorn app.main:app --reload\n```"
                )
                st.error(err)
                st.session_state.messages.append({"role": "assistant", "content": err})

            except Exception as exc:
                err = f"Unexpected error: {exc}"
                st.error(err)
                st.session_state.messages.append({"role": "assistant", "content": err})

    st.rerun()

# ─── Footer ───────────────────────────────────────────────────────────────────

st.divider()
st.caption(
    "MIRA Cognitive Engine · Real Juice Media · "
    "Reasoning governed by World Model + Reasoning Template Layer"
)
