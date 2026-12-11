import streamlit as st
import os
import sys
import json
import time
from pathlib import Path
import streamlit.components.v1 as components

# Add project root to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.state_manager import StateManager
from src.ui.teachers_page import render_teachers_page
from src.ui.subjects_page import render_subjects_page
from src.ui.school_settings_page import render_school_settings_page
from src.ui.curriculum_page import render_curriculum_page
from src.ui.chat_page import render_chat_page
from src.ui.constraints_page import render_constraints_page
from src.ui.live_page import render_live_page
from src.ui.schedule_page import render_schedule_page
from src.auth import consume_logout_callback

# --- Configuration ---
PAGE_TITLE = "School Schedule AI"
ICON = "🎓"

st.set_page_config(page_title=PAGE_TITLE, page_icon=ICON, layout="wide")
consume_logout_callback()

# --- Load CSS ---
def local_css(file_name):
    with open(file_name) as f:
        st.markdown(f'<style>{f.read()}</style>', unsafe_allow_html=True)

css_path = os.path.join(os.path.dirname(__file__), 'style.css')
if os.path.exists(css_path):
    local_css(css_path)

def apply_theme_overrides(theme: str):
    """
    Apply Streamlit's *native* theme switching (same behavior as Settings ▸ Theme),
    driven via localStorage + a single reload when needed.

    This is the only way to get 1:1 styling parity with the built-in theme editor,
    especially for canvas-based components like st.data_editor.
    """
    theme = theme if theme in ["system", "light", "dark"] else "system"
    desired_name = {"light": "Light", "dark": "Dark", "system": "Use system setting"}[theme]

    # Run in an iframe; write to the parent window (same-origin on localhost).
    # Reload only if the stored theme differs, to avoid loops.
    components.html(
        f"""
        <script>
        (function() {{
          try {{
            var desiredName = {desired_name!r};
            var desiredMode = {theme!r}; // "light" | "dark" | "system"
            var appWin = window.parent || window;
            // Expose the user's selection for our custom CSS (independent of OS setting).
            try {{
              if (desiredMode === "system") {{
                appWin.document.documentElement.removeAttribute("data-user-theme");
              }} else {{
                appWin.document.documentElement.setAttribute("data-user-theme", desiredMode);
              }}
            }} catch (e) {{}}

            var path = appWin.location && appWin.location.pathname ? appWin.location.pathname : "/";
            var key = "stActiveTheme-" + path + "-v1";
            var current = null;
            try {{ current = JSON.parse(appWin.localStorage.getItem(key) || "null"); }} catch (e) {{}}
            var needs = !current || current.name !== desiredName;
            if (needs) {{
              appWin.localStorage.setItem(key, JSON.stringify({{ name: desiredName }}));
              appWin.location.reload();
              return;
            }}
          }} catch (e) {{}}
        }})();
        </script>
        """,
        height=0,
        width=0,
    )

def sync_user_theme_marker(theme: str):
    """Keep custom CSS tokens aligned with the user's Light/Dark choice."""
    theme = theme if theme in ["light", "dark"] else "light"
    components.html(
        f"""
        <script>
        (function() {{
          try {{
            var mode = {theme!r};
            var appWin = window.parent || window;
            appWin.document.documentElement.setAttribute("data-user-theme", mode);
          }} catch (e) {{}}
        }})();
        </script>
        """,
        height=0,
        width=0,
    )

# --- State Init ---
if "state_manager" not in st.session_state:
    st.session_state.state_manager = StateManager()

# --- Theme Init (persist across reloads) ---
try:
    theme_from_url = st.query_params.get("theme")
    if isinstance(theme_from_url, list):
        theme_from_url = theme_from_url[0] if theme_from_url else None
except Exception:
    theme_from_url = None

if "theme_mode" not in st.session_state:
    st.session_state.theme_mode = "light"

if theme_from_url in ("light", "dark"):
    st.session_state.theme_mode = theme_from_url

# Ensure our custom CSS tokens track the chosen theme every run.
sync_user_theme_marker(st.session_state.theme_mode)

ASSISTANT_LABEL = "🤖 AI Assistant"
ASSISTANT_OPEN_QUERY_PARAM = "assistant"
ASSISTANT_WINDOW_QUERY_PARAM = "assistant_window"

PAGES = [
    "🏫 Τμήματα & Δομή",
    "👨‍🏫 Εκπαιδευτικοί",
    "📚 Μαθήματα",
    "📋 Αναθέσεις (Curriculum)",
    "🚦 Περιορισμοί",
    "📍 Live",
    "📅 Πρόγραμμα",
]
PAGE_SLUGS = {
    "sections": "🏫 Τμήματα & Δομή",
    "teachers": "👨‍🏫 Εκπαιδευτικοί",
    "subjects": "📚 Μαθήματα",
    "curriculum": "📋 Αναθέσεις (Curriculum)",
    "constraints": "🚦 Περιορισμοί",
    "live": "📍 Live",
    "schedule": "📅 Πρόγραμμα",
}
SLUG_BY_PAGE = {page_name: slug for slug, page_name in PAGE_SLUGS.items()}
NAV_KEY = "main_navigation_page"

try:
    requested_page_slug = st.query_params.get("page")
    if isinstance(requested_page_slug, list):
        requested_page_slug = requested_page_slug[0] if requested_page_slug else None
except Exception:
    requested_page_slug = None

try:
    requested_assistant_open = st.query_params.get(ASSISTANT_OPEN_QUERY_PARAM)
    if isinstance(requested_assistant_open, list):
        requested_assistant_open = requested_assistant_open[0] if requested_assistant_open else None
except Exception:
    requested_assistant_open = None

try:
    requested_assistant_window = st.query_params.get(ASSISTANT_WINDOW_QUERY_PARAM)
    if isinstance(requested_assistant_window, list):
        requested_assistant_window = requested_assistant_window[0] if requested_assistant_window else None
except Exception:
    requested_assistant_window = None


def _truthy_query(value) -> bool:
    return str(value or "").lower() in {"1", "true", "open", "yes"}


def _assistant_window_target(theme: str) -> str:
    return f"?{ASSISTANT_WINDOW_QUERY_PARAM}=1&theme={theme}"


def _assistant_dialog_target(theme: str) -> str:
    return f"?{ASSISTANT_OPEN_QUERY_PARAM}=1&theme={theme}"


def _request_desktop_assistant_window() -> bool:
    bridge_dir = os.environ.get("SCHOOL_SCHEDULE_DESKTOP_BRIDGE_DIR", "").strip()
    if not bridge_dir:
        return False
    try:
        path = Path(bridge_dir).expanduser() / "assistant_window_request.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"requested_at": time.time(), "target": _assistant_window_target(st.session_state.theme_mode)}),
            encoding="utf-8",
        )
        return True
    except OSError:
        return False


def open_assistant_chat_window() -> None:
    # LawCanvas/MathCanvas behavior: the assistant opens as an in-app overlay,
    # not as a separate browser/native child window.
    st.session_state["assistant_dialog_open"] = True
    st.rerun()


if requested_page_slug in PAGE_SLUGS and st.session_state.get("_last_nav_query_slug") != requested_page_slug:
    st.session_state[NAV_KEY] = PAGE_SLUGS[requested_page_slug]
    st.session_state["_last_nav_query_slug"] = requested_page_slug

if NAV_KEY not in st.session_state or st.session_state.get(NAV_KEY) not in PAGES:
    st.session_state[NAV_KEY] = PAGES[0]

manager = st.session_state.state_manager

if requested_page_slug == "assistant" or _truthy_query(requested_assistant_open):
    st.session_state["assistant_dialog_open"] = True


def _close_assistant_dialog() -> None:
    st.session_state["assistant_dialog_open"] = False
    for key in (ASSISTANT_OPEN_QUERY_PARAM,):
        try:
            if key in st.query_params:
                del st.query_params[key]
        except Exception:
            pass
    if requested_page_slug == "assistant":
        try:
            if "page" in st.query_params:
                del st.query_params["page"]
        except Exception:
            pass


def render_assistant_dialog_if_open() -> None:
    if not st.session_state.get("assistant_dialog_open"):
        return

    if hasattr(st, "dialog"):
        @st.dialog("Timetable agent", width="large")
        def _assistant_dialog() -> None:
            st.markdown('<div class="timetable-assistant-surface-marker"></div>', unsafe_allow_html=True)
            render_chat_page(manager, surface="dialog")

        _assistant_dialog()
        return

    with st.expander("Timetable agent", expanded=True):
        if st.button("Κλείσιμο", key="assistant_expander_close_btn"):
            _close_assistant_dialog()
            st.rerun()
        render_chat_page(manager, surface="dialog")


def render_assistant_window_launcher(*, placement: str = "sidebar") -> None:
    theme_param = st.session_state.get("theme_mode", "light")
    target_url = _assistant_dialog_target(theme_param)
    target_json = json.dumps(target_url)
    button_label = json.dumps(ASSISTANT_LABEL)
    button_class = f"timetable-agent-launcher-{placement}"
    components.html(
        f"""
        <style>
          .{button_class} {{
            width: 100%;
            min-height: 42px;
            border: 0;
            border-radius: 999px;
            background: #1f5fbf;
            color: #fff;
            font: 700 14px/1.1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            cursor: pointer;
            box-shadow: 0 8px 22px rgba(15, 23, 42, 0.16);
          }}
          .{button_class}:hover {{
            filter: brightness(1.04);
          }}
          .{button_class}:active {{
            transform: translateY(1px);
          }}
        </style>
        <button class="{button_class}" type="button" id="{button_class}">
          {ASSISTANT_LABEL}
        </button>
        <script>
        (function() {{
          const target = {target_json};
          const label = {button_label};
          function openFallback() {{
            const parentWin = window.parent || window;
            try {{
              parentWin.location.href = target;
            }} catch (err) {{
              parentWin.location.href = target;
            }}
          }}
          async function openAssistantWindow() {{
            openFallback();
          }}
          const button = document.getElementById("{button_class}");
          if (button) {{
            button.setAttribute("aria-label", label);
            button.addEventListener("click", openAssistantWindow);
          }}
        }})();
        </script>
        """,
        height=52,
    )


def render_assistant_floating_button() -> None:
    theme_param = st.session_state.get("theme_mode", "light")
    target_url = _assistant_dialog_target(theme_param)
    target_json = json.dumps(target_url)
    components.html(
        f"""
        <script>
        (function() {{
          const target = {target_json};
          const parentWin = window.parent || window;
          const doc = parentWin.document;
          if (!doc) return;
          const existing = doc.getElementById("timetable-agent-native-fab");
          if (existing) existing.remove();

          const styleId = "timetable-agent-native-fab-style";
          let style = doc.getElementById(styleId);
          if (!style) {{
            style = doc.createElement("style");
            style.id = styleId;
            style.textContent = `
              #timetable-agent-native-fab {{
                position: fixed;
                right: 24px;
                bottom: 24px;
                z-index: 9999;
                display: inline-flex;
                align-items: center;
                gap: 10px;
                min-height: 46px;
                padding: 0 16px 0 14px;
                border-radius: 999px;
                border: 1px solid rgba(0, 122, 255, 0.35);
                background: rgba(255, 255, 255, 0.92);
                color: #10233f;
                box-shadow: 0 10px 28px rgba(15, 23, 42, 0.18);
                font: 600 14px/1.1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                text-decoration: none;
                backdrop-filter: blur(14px);
                cursor: pointer;
              }}
              html[data-user-theme="dark"] #timetable-agent-native-fab {{
                background: rgba(29, 29, 31, 0.9);
                color: #f5f5f7;
                border-color: rgba(125, 211, 252, 0.42);
              }}
              #timetable-agent-native-fab .mark {{
                display: inline-grid;
                place-items: center;
                width: 28px;
                height: 28px;
                border-radius: 50%;
                background: #007aff;
                color: #fff;
                font-size: 12px;
                letter-spacing: 0;
              }}
              @media (max-width: 640px) {{
                #timetable-agent-native-fab {{
                  right: 14px;
                  bottom: 14px;
                  min-height: 44px;
                  padding: 0 13px;
                }}
                #timetable-agent-native-fab .label {{
                  display: none;
                }}
              }}
            `;
            doc.head.appendChild(style);
          }}

          function openFallback() {{
            try {{
              parentWin.location.href = target;
            }} catch (err) {{
              parentWin.location.href = target;
            }}
          }}

          async function openAssistantWindow() {{
            openFallback();
          }}

          const button = doc.createElement("button");
          button.id = "timetable-agent-native-fab";
          button.type = "button";
          button.title = "Άνοιγμα Timetable agent chat";
          button.innerHTML = '<span class="mark">AI</span><span class="label">Timetable agent</span>';
          button.addEventListener("click", openAssistantWindow);
          doc.body.appendChild(button);
        }})();
        </script>
        """,
        height=0,
        width=0,
    )

if _truthy_query(requested_assistant_window):
    st.markdown(
        """
        <style>
          [data-testid="stSidebar"] { display: none; }
          [data-testid="collapsedControl"] { display: none; }
          .block-container {
            max-width: 920px;
            padding-top: 1.25rem;
            padding-bottom: 5.5rem;
          }
          #MainMenu, header, footer { visibility: hidden; }
        </style>
        """,
        unsafe_allow_html=True,
    )
    render_chat_page(manager, surface="window")
    st.stop()

render_assistant_floating_button()

# --- Navigation ---
with st.sidebar:
    st.title(f"{ICON} Menu")

    theme_choice = st.selectbox(
        "Θέμα",
        options=["Light", "Dark"],
        index={"light": 0, "dark": 1}.get(st.session_state.theme_mode, 0)
    )

    theme_map = {"Light": "light", "Dark": "dark"}
    selected_theme = theme_map.get(theme_choice, "light")
    if selected_theme != st.session_state.theme_mode:
        st.session_state.theme_mode = selected_theme
        try:
            st.query_params["theme"] = st.session_state.theme_mode
        except Exception:
            pass
        apply_theme_overrides(st.session_state.theme_mode)
    
    page = st.radio(
        "Πλοήγηση",
        PAGES,
        key=NAV_KEY,
        label_visibility="collapsed"
    )
    if st.button(ASSISTANT_LABEL, key="open_assistant_window_btn", use_container_width=True):
        open_assistant_chat_window()

    selected_slug = SLUG_BY_PAGE.get(page, "sections")
    if st.session_state.get("_last_nav_query_slug") != selected_slug:
        try:
            st.query_params["page"] = selected_slug
            st.session_state["_last_nav_query_slug"] = selected_slug
        except Exception:
            pass
    
    st.divider()
    if st.session_state.state_manager.data.teachers:
        st.info(f"Teachers: {len(st.session_state.state_manager.data.teachers)}")
    if st.session_state.state_manager.data.sections:
        st.info(f"Sections: {len(st.session_state.state_manager.data.sections)}")

if page == "👨‍🏫 Εκπαιδευτικοί":
    render_teachers_page(manager)

elif page == "📚 Μαθήματα":
    render_subjects_page(manager)

elif page == "🏫 Τμήματα & Δομή":
    render_school_settings_page(manager)

elif page == "📋 Αναθέσεις (Curriculum)":
    render_curriculum_page(manager)

elif page == "🚦 Περιορισμοί":
    render_constraints_page(manager)

elif page == "📍 Live":
    render_live_page(manager)

elif page == "📅 Πρόγραμμα":
    render_schedule_page(manager)

render_assistant_dialog_if_open()
