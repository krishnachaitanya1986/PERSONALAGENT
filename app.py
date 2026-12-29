import atexit
import importlib
import json
import os
from datetime import datetime
from html import escape
from urllib.parse import urlsplit
from uuid import uuid4

import streamlit as st
from openai import OpenAIError

import browser_assist
from core import Assistant
from desktop import DesktopExecutor
from settings import configuration, desktop_enabled

st.set_page_config(page_title="Chitti | Personal assistant", page_icon="💬")
s = st.session_state
for key, default in {
        "items": {},
        "messages": [],
        "pending": None,
        "history": [],
        "current_history_id": None,
        "browser_pending": None,
}.items():
    s.setdefault(key, default)

browser_assist_version = os.stat(browser_assist.__file__).st_mtime_ns
browser_assist_changed = (
    s.get("browser_assist_version") != browser_assist_version
)
if browser_assist_changed:
    importlib.reload(browser_assist)
    s.browser_assist_version = browser_assist_version

browser_assistant = s.get("browser_assistant")
if browser_assist_changed or not callable(
    getattr(browser_assistant, "prepare_request", None)
):
    old_shutdown = getattr(browser_assistant, "shutdown", None)
    if callable(old_shutdown):
        old_shutdown()
    browser_assistant = browser_assist.LocalBrowserAssistant()
    s.browser_assistant = browser_assistant
    atexit.register(browser_assistant.shutdown)

st.markdown(
        """
        <style>
            .stApp { background: radial-gradient(ellipse at 12% 0%, #e8f0ff 0, transparent 34%), #f7f9fc; }
            [data-testid="stHeader"] { background: rgba(247, 249, 252, .82); }
            [data-testid="stSidebar"] { background: linear-gradient(180deg, #101b32 0%, #172844 100%); }
            [data-testid="stSidebar"] * { color: #eef4ff; }
            [data-testid="stSidebar"] [data-testid="stTextInput"] input { color: #172033; }
            [data-testid="stSidebar"] [data-testid="stDownloadButton"] button { color: #172033; }
            .block-container { max-width: 1120px; padding-top: 2.2rem; padding-bottom: 7rem; }
            .hero-card { padding: 1.65rem 1.8rem; border: 1px solid #e1e8f2; border-radius: 22px;
                background: linear-gradient(125deg, #ffffff 0%, #f1f6ff 100%); box-shadow: 0 12px 35px rgba(31, 54, 91, .07); }
            .hero-kicker { color: #526b91; font-size: .78rem; font-weight: 750; letter-spacing: .13em; text-transform: uppercase; }
            .hero-title { color: #12213b; font-size: clamp(1.8rem, 4vw, 2.45rem); font-weight: 760; letter-spacing: -.04em; margin: .25rem 0 .4rem; }
            .hero-copy { color: #5b6b82; font-size: 1rem; margin: 0; }
            .history-card { margin: .45rem 0; padding: .7rem .75rem; border: 1px solid rgba(226, 236, 250, .14);
                border-radius: 12px; background: rgba(255,255,255,.055); overflow-wrap: anywhere; }
            .history-meta { color: #a9bad4; font-size: .72rem; display: flex; justify-content: space-between; gap: .5rem; }
            .history-request { color: #f0f5ff; font-size: .86rem; font-weight: 600; margin-top: .32rem; }
            .history-result { color: #c4d2e7; font-size: .76rem; margin-top: .25rem; }
            [data-testid="stChatMessage"] { border: 1px solid #e8edf5; border-radius: 17px; box-shadow: 0 4px 15px rgba(31,54,91,.035); }
            [data-testid="stChatInput"] { border-radius: 16px; }
            div[data-testid="stVerticalBlockBorderWrapper"] { border-radius: 17px; }
        </style>
        """,
        unsafe_allow_html=True,
)

executor = DesktopExecutor(desktop_enabled())
with st.sidebar:
    st.markdown("## ✦ Chitti")
    st.caption("YOUR PERSONAL DESKTOP ASSISTANT")
    token = st.text_input(
        "OpenRouter API key (optional if configured in .env)",
        type="password",
        disabled=bool(s.pending),
        help="Text and voice requests can be sent to OpenRouter and may incur charges.",
    )
    client, model = configuration(token)
    st.caption(f"AI: {model}" if client else "Direct commands work without an API key")
    st.caption(
        "Mac desktop control enabled"
        if executor.available
        else "Desktop control disabled"
    )
    st.divider()
    with st.expander("Private browser assistant", expanded=False):
        st.caption(
            "Opens a temporary local browser. Sign in directly there. You can request non-sensitive form filling in chat; never send passwords."
        )
        browser_url = st.text_input(
            "HTTPS website", placeholder="https://example.com", key="browser_url"
        )
        if not executor.available:
            st.info("Available only in the local Mac app with desktop control enabled.")
        elif st.button("Open private browser", type="primary", width="stretch"):
            try:
                normalized_url = browser_assist.normalize_https_url(browser_url)
                opened_url = browser_assistant.open(normalized_url)
                s.browser_notice = f"Opened {opened_url} in a temporary browser window."
                s.browser_error = ""
            except Exception as exc:
                s.browser_notice = ""
                s.browser_error = (
                    "Could not open the browser. Install Playwright's Chromium browser if prompted. "
                    f"({type(exc).__name__})"
                )
        if s.get("browser_notice"):
            st.success(s.browser_notice)
        if s.get("browser_error"):
            st.error(s.browser_error)
        if browser_assistant.is_active and browser_assistant.is_open:
            st.caption(f"Current page: {browser_assistant.current_url}")
            try:
                detected_fields = browser_assistant.inspect_fields()
            except Exception as exc:
                detected_fields = []
                st.warning(f"Could not inspect this page ({type(exc).__name__}).")
            fields = [
                field
                for field in detected_fields
                if browser_assist.is_fillable_field(field)
            ]
            manual_count = sum(
                str(field.get("type", "")).casefold() == "password"
                for field in detected_fields
            )
            blocked_count = len(detected_fields) - len(fields) - manual_count
            if manual_count:
                st.info(
                    "Password fields are not read or filled. Enter credentials directly in the browser window."
                )
            if blocked_count:
                st.caption(
                    f"Skipped {blocked_count} unsupported or sensitive field(s), such as payment, verification, or read-only fields."
                )
            if not fields:
                st.caption("No ordinary fillable fields were detected on this page.")
            else:
                def fill_local_fields(indices):
                    if not s.get("browser_fill_confirm"):
                        s.browser_notice = ""
                        s.browser_error = "Confirm the page and fields before filling."
                        return
                    values = {
                        index: s.get(f"browser_fill_{index}", "")
                        for index in indices
                    }
                    try:
                        count = browser_assistant.fill_fields(values)
                        s.browser_notice = f"Filled {count} field(s). Review the page and submit it yourself."
                        s.browser_error = ""
                    except Exception as exc:
                        s.browser_notice = ""
                        s.browser_error = f"Could not fill fields ({type(exc).__name__})."
                    for index in indices:
                        s[f"browser_fill_{index}"] = ""
                    s.browser_fill_confirm = False

                with st.form("browser_fill_form"):
                    st.caption("Enter only the values you want Chitti to fill. Values stay out of chat and model requests.")
                    for field in fields:
                        index = int(field["index"])
                        label = (
                            field.get("label")
                            or field.get("placeholder")
                            or field.get("name")
                            or f"Field {index + 1}"
                        )
                        if field["type"] == "select-one" and field["options"]:
                            st.selectbox(
                                label,
                                field["options"],
                                index=None,
                                placeholder="Leave unchanged",
                                key=f"browser_fill_{index}",
                            )
                        else:
                            st.text_input(
                                label,
                                key=f"browser_fill_{index}",
                            )
                    st.checkbox(
                        "I checked the website and the listed fields",
                        key="browser_fill_confirm",
                    )
                    st.form_submit_button(
                        "Fill listed fields (won't submit)",
                        on_click=fill_local_fields,
                        args=([int(field["index"]) for field in fields],),
                        width="stretch",
                    )
            if st.button("Close browser and clear temporary session", width="stretch"):
                browser_assistant.close()
                s.browser_notice = "Browser closed; temporary cookies and profile cleared."
                st.rerun()
        elif browser_assistant.is_active:
            st.info("The browser window is closed. Close the temporary session to clear its profile.")
            if st.button("Clear closed browser session", width="stretch"):
                browser_assistant.close()
                s.browser_notice = "Temporary browser profile cleared."
                st.rerun()
    st.divider()
    st.subheader("My tasks")
    if not s["items"]:
        st.caption("No tasks yet")
    for title, done in s["items"].items():
        st.text(("✓ " if done else "○ ") + title)
    st.download_button(
        "Export tasks",
        json.dumps(s["items"], indent=2),
        "tasks.json",
        "application/json",
    )
    st.divider()
    with st.expander(f"Request history · {len(s.history)}", expanded=False):
        if not s.history:
            st.caption("Your requests will appear here.")
        for entry in reversed(s.history[-30:]):
            summary = escape(entry.get("summary", ""))
            request = escape(entry.get("request", ""))
            timestamp = escape(entry.get("time", ""))
            status = escape(entry.get("status", "Submitted"))
            st.markdown(
                f'<div class="history-card"><div class="history-meta">'
                f"<span>{timestamp}</span><span>{status}</span></div>"
                f'<div class="history-request">{request}</div>'
                f'{f"<div class=\"history-result\">{summary}</div>" if summary else ""}</div>',
                unsafe_allow_html=True,
            )

st.markdown(
    '<section class="hero-card"><div class="hero-kicker">A little more done, every day</div>'
    '<div class="hero-title">What can I help you with?</div>'
    '<p class="hero-copy">Ask a question, search music and videos, manage tasks, or organize your Mac.</p></section>',
    unsafe_allow_html=True,
)
st.caption(
    "Bus example: ‘Browser search https://www.redbus.in | From=Ganapavaram Bus Stand; To=Hyderabad’ — confirm the city search, then select the exact boarding/drop stop in results."
)
for role, text in s.messages:
    with st.chat_message(role):
        st.text(text)


def handle(result):
    current_id = s.current_history_id
    if result.get("__interrupt__"):
        s.pending = result["__interrupt__"][0].value
        status = "Awaiting approval"
        summary = f"Review needed: {s.pending['action']}"
    else:
        s["items"] = result["items"]
        s.messages.append(("assistant", result["reply"]))
        s.pending = None
        status = "Rejected" if result["reply"].startswith("Rejected.") else "Completed"
        summary = result["reply"]
        del s.flow
    for entry in s.history:
        if entry["id"] == current_id:
            entry["status"] = status
            entry["summary"] = summary
            break
    s.current_history_id = None if not result.get("__interrupt__") else current_id
    st.rerun()


if s.pending:
    with st.container(border=True):
        st.subheader("Your approval is needed")
        st.text(f"{s.pending['action']}\n{s.pending['title']}")
        yes, no = st.columns(2)
        approve = yes.button("Approve", type="primary", width="stretch")
        reject = no.button("Reject", width="stretch")
        if approve or reject:
            handle(s.flow.decide(approve))
elif s.browser_pending:
    request = s.browser_pending
    labels = ", ".join(field["label"] for field in request["fields"])
    requested_values = "; ".join(
        f"{field['label']} = {field['value']}" for field in request["fields"]
    )
    with st.container(border=True):
        st.subheader("Confirm local browser action")
        st.text(f"Website: {request['url']}")
        st.text(
            f"Search query: {request['query']}"
            if request["kind"] == "search"
            else f"Fields to fill: {requested_values or labels}"
        )
        st.caption(
            "Values stay in this local session. Passwords and sensitive fields are not supported. "
            + (
                "After confirmation, Chitti fills the listed inputs and clicks the site's Search button. It will not book, pay, or submit a booking form."
                if request["kind"] in {"search", "search_form"}
                else "Confirming only fills the listed fields. You must review and submit the site form yourself."
            )
        )
        confirm, cancel = st.columns(2)
        action_label = (
            "Confirm and search"
            if request["kind"] in {"search", "search_form"}
            else "Confirm and fill"
        )
        if confirm.button(action_label, type="primary", width="stretch"):
            try:
                reply = browser_assistant.execute_request(request)
            except Exception as exc:
                reply = (
                    f"Browser action stopped: {str(exc)[:700]} "
                    "For ambiguous locations, include a specific boarding point, such as ‘ISBT Kashmiri Gate Delhi’."
                )
            s.messages.append(("assistant", reply))
            if s.current_history_id:
                for entry in s.history:
                    if entry["id"] == s.current_history_id:
                        entry["status"] = "Completed" if not reply.startswith("Browser action stopped") else "Failed"
                        entry["summary"] = reply
                        break
            s.browser_pending = None
            s.current_history_id = None
            st.rerun()
        if cancel.button("Cancel", width="stretch"):
            s.messages.append(("assistant", "Cancelled. No browser fields were changed."))
            if s.current_history_id:
                for entry in s.history:
                    if entry["id"] == s.current_history_id:
                        entry["status"] = "Cancelled"
                        entry["summary"] = "No browser fields were changed."
                        break
            s.browser_pending = None
            s.current_history_id = None
            st.rerun()
else:
    message = st.chat_input(
        "Ask Chitti or give a command", accept_audio=bool(client), max_chars=4000
    )
    if message:
        try:
            if client:
                prompt = message.text or ""
                if message.audio:
                    transcript = client.audio.transcriptions.create(
                        model=os.getenv(
                            "OPENROUTER_TRANSCRIPTION_MODEL", "openai/whisper-large-v3"
                        ),
                        file=("voice.wav", message.audio.getvalue(), "audio/wav"),
                    )
                    prompt += " " + transcript.text
            else:
                prompt = message
            prompt = prompt.strip()
            if not 0 < len(prompt) <= 4000:
                st.error("Send between 1 and 4,000 characters.")
                st.stop()
            try:
                browser_request = browser_assist.parse_browser_request(prompt)
            except ValueError as exc:
                st.error(str(exc))
                st.stop()
            if not browser_request and browser_assist.looks_like_redbus_request(prompt):
                st.error(
                    "I can handle RedBus searches locally. Use: Browser search https://www.redbus.in | From=Ganapavaram Bus Stand; To=Tarnaka. For Ameerpet, replace Tarnaka with Ameerpet."
                )
                st.stop()
            if browser_request:
                if not executor.available:
                    st.error("Local browser actions require the local Mac app with desktop control enabled.")
                    st.stop()
                try:
                    s.browser_pending = browser_assistant.prepare_request(browser_request)
                except Exception as exc:
                    s.browser_pending = None
                    s.messages.append(
                        (
                            "assistant",
                            f"Could not prepare the browser request: {str(exc)[:700]}",
                        )
                    )
                    st.rerun()
                browser_host = urlsplit(s.browser_pending["url"]).netloc
                if s.browser_pending["kind"] == "search":
                    safe_request = f"Local website search on {browser_host}"
                else:
                    safe_request = (
                        f"Local form fill on {browser_host} "
                        f"({len(s.browser_pending['fields'])} fields)"
                    )
                s.messages.append(("user", safe_request))
                request_id = uuid4().hex
                s.history.append(
                    {
                        "id": request_id,
                        "request": safe_request,
                        "time": datetime.now().astimezone().strftime("%b %d · %I:%M %p"),
                        "status": "Awaiting confirmation",
                        "summary": "",
                    }
                )
                s.current_history_id = request_id
                st.rerun()
            # Do not send local file search results or other desktop output back to the model.
            history = [m for m in s.messages[-8:] if m[0] == "user"]
            s.messages.append(("user", prompt))
            request_id = uuid4().hex
            s.history.append(
                {
                    "id": request_id,
                    "request": prompt,
                    "time": datetime.now().astimezone().strftime("%b %d · %I:%M %p"),
                    "status": "Submitted",
                    "summary": "",
                }
            )
            s.current_history_id = request_id
            s.flow = Assistant(client, model, executor)
            with st.spinner("Working…"):
                handle(
                    s.flow.run(
                        {"prompt": prompt, "items": s["items"], "history": history}
                    )
                )
        except OpenAIError as exc:
            for entry in s.history:
                if entry["id"] == s.current_history_id:
                    entry["status"] = "Failed"
                    entry["summary"] = f"Request failed: {type(exc).__name__}"
                    break
            s.current_history_id = None
            st.error(
                f"OpenRouter request failed ({type(exc).__name__}, HTTP {getattr(exc, 'status_code', 'unknown')}). Check the key, quota and model."
            )
