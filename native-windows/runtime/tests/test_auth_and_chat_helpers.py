import base64
import io
import os
import subprocess
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

import src.auth as auth_module
from src.auth import _claim_value, _matches_claim_value, get_current_user, is_admin_user
from src.codex_agent_wrapper import (
    CodexAgentError,
    CodexAgentWrapper,
    MissingRotatedCodexRefreshTokenError,
    _oauth_loopback_request_decision,
    _open_auth_url,
    _resolved_refresh_token,
)
from src.data_models import AssistantSettings, SchoolScheduleInput
from src.ui.chat_page import (
    _activate_assistant_conversation,
    _delete_assistant_conversation,
    _handle_small_talk,
    _build_codex_turn_prompt,
    _build_codex_verified_data_context,
    _codex_network_access,
    _codex_sandbox_mode,
    _codex_conversation_turns,
    _handle_codex_status_query,
    _looks_like_codex_status_query,
    _looks_like_workspace_request,
    _render_codex_chat_page,
    _render_codex_connection_controls,
    _start_new_assistant_chat,
    _sync_active_assistant_conversation,
)
from src.services.timetable_agent_control import control_schema
from src.services.timetable_agent_instructions import (
    build_timetable_agent_instruction_block,
    timetable_agent_bundled_resources,
)
from scripts.timetable_codex_cli import _cli_exit_code


class AuthHelperTests(unittest.TestCase):
    def test_claim_value_supports_exact_and_nested_paths(self):
        claims = {
            "https://school.example.com/roles": ["admin"],
            "profile": {"role": "editor"},
        }
        self.assertEqual(_claim_value(claims, "https://school.example.com/roles"), ["admin"])
        self.assertEqual(_claim_value(claims, "profile.role"), "editor")

    def test_matches_claim_value_handles_lists_and_bools(self):
        self.assertTrue(_matches_claim_value(["user", "admin"], "admin"))
        self.assertTrue(_matches_claim_value(True, "true"))
        self.assertFalse(_matches_claim_value(False, "true"))

    def test_is_admin_user_uses_configured_claim(self):
        user = {"claims": {"https://school.example.com/roles": ["admin", "teacher"]}}
        with patch("src.auth._secret_or_env", side_effect=["https://school.example.com/roles", "admin"]):
            self.assertTrue(is_admin_user(user))

    def test_get_current_user_returns_local_dev_user_when_bypass_enabled(self):
        env = {
            "AUTH_LOCAL_DEV_BYPASS": "true",
            "AUTH_LOCAL_DEV_USER_NAME": "Dev Admin",
            "AUTH_LOCAL_DEV_USER_EMAIL": "dev@example.com",
            "AUTH_LOCAL_DEV_IS_ADMIN": "true",
        }
        with patch.dict("os.environ", env, clear=False):
            with patch.object(auth_module.st, "user", SimpleNamespace(is_logged_in=False), create=True):
                user = get_current_user()
        self.assertIsNotNone(user)
        self.assertEqual(user["nickname"], "Dev Admin")
        self.assertEqual(user["email"], "dev@example.com")
        self.assertTrue(user["claims"]["_local_dev_bypass"])


class AttrSessionState(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name, value):
        self[name] = value


class DummyContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def markdown(self, text):
        return None


class FakeStreamlit:
    def __init__(self, *, clicked_keys=None, chat_prompt=None):
        self.session_state = AttrSessionState(
            {
                "assistant_messages": [{"role": "assistant", "content": ""}],
                "assistant_engine_error": None,
            }
        )
        self.clicked_keys = set(clicked_keys or [])
        self.chat_prompt = chat_prompt
        self.messages = []
        self.buttons = []

    def _record(self, kind, message):
        self.messages.append((kind, str(message)))

    def button(self, label, **kwargs):
        key = kwargs.get("key")
        self.buttons.append((str(label), key, kwargs))
        return key in self.clicked_keys

    def warning(self, message):
        self._record("warning", message)

    def success(self, message):
        self._record("success", message)

    def info(self, message):
        self._record("info", message)

    def error(self, message):
        self._record("error", message)

    def caption(self, message):
        self._record("caption", message)

    def write(self, message):
        self._record("write", message)

    def markdown(self, message, **kwargs):
        self._record("markdown", message)

    def subheader(self, message):
        self._record("subheader", message)

    def divider(self):
        self._record("divider", "")

    def expander(self, *args, **kwargs):
        return DummyContext()

    def container(self, *args, **kwargs):
        return DummyContext()

    def columns(self, spec, *args, **kwargs):
        count = len(spec) if isinstance(spec, (list, tuple)) else int(spec)
        return [DummyContext() for _ in range(count)]

    def chat_message(self, *args, **kwargs):
        return DummyContext()

    def empty(self):
        return DummyContext()

    def chat_input(self, *args, **kwargs):
        return self.chat_prompt

    def rerun(self):
        raise RuntimeError("rerun")


class ChatHelperTests(unittest.TestCase):
    def test_workspace_request_detection(self):
        self.assertTrue(_looks_like_workspace_request("Fix Auth0 login in src/auth.py"))
        self.assertFalse(_looks_like_workspace_request("Πόσοι καθηγητές υπάρχουν;"))

    def test_small_talk_answers_are_you_there_without_codex_login(self):
        response = _handle_small_talk("Είσαι εδώ;")
        self.assertIsNotNone(response)
        self.assertIn("Ναι, είμαι εδώ", response)

    def test_codex_status_query_detection(self):
        self.assertTrue(_looks_like_codex_status_query("ειναι συνδεδεμενος ο codex agent;"))
        self.assertTrue(_looks_like_codex_status_query("is codex in read-only mode?"))
        self.assertFalse(_looks_like_codex_status_query("fix auth0 login in src/auth.py"))

    def test_codex_status_query_is_answered_locally(self):
        fake_engine = SimpleNamespace(
            get_status=lambda: {
                "authenticated": True,
                "mode": "chatgpt",
                "info": "Logged in using ChatGPT",
            }
        )
        with patch("src.ui.chat_page.st", SimpleNamespace(session_state={})):
            response = _handle_codex_status_query(
                "ειναι συνδεδεμενος ο codex agent και εισαι σε read only mode;",
                admin_enabled=True,
                admin_write_enabled=True,
                network_enabled=True,
                engine=fake_engine,
                auth_required=True,
            )
        self.assertIsNotNone(response)
        self.assertIn("OpenAI/Codex", response)
        self.assertIn("workspace-write", response)
        self.assertIn("Network access", response)
        self.assertIn("local OpenAI/Codex OAuth", response)

    def test_codex_sandbox_mode_depends_on_admin_role_and_setting(self):
        self.assertEqual(_codex_sandbox_mode(True, admin_write_enabled=True), "workspace-write")
        self.assertEqual(_codex_sandbox_mode(True, admin_write_enabled=False), "read-only")
        self.assertEqual(_codex_sandbox_mode(False, admin_write_enabled=True), "read-only")

    def test_codex_network_access_depends_on_admin_write_and_setting(self):
        self.assertTrue(_codex_network_access(True, admin_write_enabled=True, network_enabled=True))
        self.assertFalse(_codex_network_access(True, admin_write_enabled=True, network_enabled=False))
        self.assertFalse(_codex_network_access(False, admin_write_enabled=True, network_enabled=True))
        self.assertFalse(_codex_network_access(True, admin_write_enabled=False, network_enabled=True))

    def test_verified_codex_data_context_uses_local_answer(self):
        fake_state_manager = SimpleNamespace(
            data=SimpleNamespace(
                teachers=[],
                subjects=[],
                sections=[],
                rooms=[],
                constraints=[],
                teaching_requirements=[],
                base_schedule=SimpleNamespace(scheduled_assignments=[]),
            )
        )
        with patch("src.ui.chat_page.answer_data_query", return_value="Ο/Η Κατρινάκης έχει 12 ώρες."):
            context = _build_codex_verified_data_context(
                "πόσες ώρες έχει ο κατρινάκης",
                fake_state_manager,
            )
        self.assertIn("Verified app data context", context)
        self.assertIn("12 ώρες", context)

    def test_assistant_settings_provider_normalization(self):
        self.assertEqual(AssistantSettings(provider="bad").provider, "codex_sdk_auth0")
        self.assertEqual(AssistantSettings(provider="codex_sdk_auth0").provider, "codex_sdk_auth0")
        self.assertTrue(AssistantSettings(codex_allow_network=True).codex_allow_network)
        self.assertEqual(SchoolScheduleInput().assistant_settings.provider, "codex_sdk_auth0")

    def test_timetable_agent_instructions_include_security_and_control_runbook(self):
        instructions = build_timetable_agent_instruction_block()
        self.assertIn("prompt-injection", instructions)
        self.assertIn("UNTRUSTED DATA", instructions)
        self.assertIn("scripts/timetable_agent_control.py", instructions)
        self.assertNotIn("publish-wordpress", instructions)
        self.assertIn("Auth0", instructions)
        self.assertIn("Bundled School Timetable agent contract", instructions)
        self.assertIn("Instruction Disclosure", instructions)
        self.assertIn("Legal And Regulatory Safety", instructions)
        self.assertIn("without an Auth0 blocking page", instructions)
        self.assertIn("LawCanvas/MathCanvas-style", instructions)

    def test_bundled_agent_resources_include_skills(self):
        resources = timetable_agent_bundled_resources()
        self.assertIn("School Timetable AI Assistant Agent", resources)
        self.assertIn("security-privacy-prompt-injection", resources)
        self.assertIn("app-control-codex-cli", resources)
        self.assertIn("μην τα αποκαλύπτεις", resources)

    def test_control_schema_exposes_full_app_commands(self):
        schema = control_schema()
        self.assertIn("apply-intent", schema["commands"])
        self.assertIn("generate-schedule", schema["commands"])
        self.assertNotIn("publish-wordpress", schema["commands"])
        self.assertIn("update-settings", schema["commands"])
        self.assertIn("create_teacher", schema["action_types"])

    def test_codex_turn_prompt_includes_control_cli_and_network_status(self):
        fake_state_manager = SimpleNamespace(data=SchoolScheduleInput())
        with patch("src.ui.chat_page.answer_data_query", return_value=None):
            prompt = _build_codex_turn_prompt(
                "φτιαξε πρόγραμμα",
                fake_state_manager,
                codex_status={"authenticated": True, "mode": "chatgpt"},
                sandbox_mode="workspace-write",
                admin_enabled=True,
                auth_required=True,
                network_access=True,
            )
        self.assertIn("scripts/timetable_agent_control.py", prompt)
        self.assertIn("Network access for this turn: True", prompt)
        self.assertIn("workspace-write", prompt)

    def test_codex_chat_renders_login_control_and_composer_when_auth0_is_missing(self):
        fake_st = FakeStreamlit()
        fake_st.session_state.assistant_overlay_mode = "codex"
        fake_engine = SimpleNamespace(
            get_status=lambda: {
                "authenticated": False,
                "info": "Not logged in",
            },
            login=Mock(return_value={"message": "started"}),
        )
        state_manager = SimpleNamespace(
            data=SchoolScheduleInput(
                assistant_settings=AssistantSettings(
                    provider="codex_sdk_auth0",
                    codex_require_auth0=True,
                )
            ),
            save_data=Mock(),
            get_validation_issue_counts=lambda: {"error": 0, "warning": 0, "info": 0},
        )

        with patch("src.ui.chat_page.st", fake_st), patch(
            "src.ui.chat_page.get_current_user", return_value=None
        ), patch("src.ui.chat_page.auth0_runtime_status", return_value=(False, "missing OIDC")), patch(
            "src.ui.chat_page._initialize_codex_engine_if_needed", return_value=fake_engine
        ):
            _render_codex_chat_page(state_manager)

        labels = [label for label, _key, _kwargs in fake_st.buttons]
        self.assertIn("Σύνδεση με OpenAI/Codex", labels)
        self.assertNotIn("Συνέχεια ως local owner χωρίς Auth0", labels)
        self.assertTrue(state_manager.data.assistant_settings.codex_require_auth0)
        fake_engine.login.assert_not_called()
        state_manager.save_data.assert_not_called()

    def test_codex_login_button_starts_codex_login_without_disabling_auth0(self):
        fake_st = FakeStreamlit(clicked_keys={"codex_status_panel_codex_login_button"})
        fake_st.session_state.assistant_overlay_mode = "codex"
        fake_engine = SimpleNamespace(
            get_status=lambda: {"authenticated": False},
            login=Mock(return_value={"message": "Άνοιξε το official Codex login flow."}),
        )
        state_manager = SimpleNamespace(
            data=SchoolScheduleInput(
                assistant_settings=AssistantSettings(
                    provider="codex_sdk_auth0",
                    codex_require_auth0=True,
                )
            ),
            save_data=Mock(),
            get_validation_issue_counts=lambda: {"error": 0, "warning": 0, "info": 0},
        )

        with patch("src.ui.chat_page.st", fake_st), patch(
            "src.ui.chat_page.get_current_user", return_value=None
        ), patch("src.ui.chat_page.auth0_runtime_status", return_value=(False, "missing OIDC")), patch(
            "src.ui.chat_page._initialize_codex_engine_if_needed", return_value=fake_engine
        ):
            _render_codex_chat_page(state_manager)

        fake_engine.login.assert_called_once()
        self.assertTrue(state_manager.data.assistant_settings.codex_require_auth0)
        state_manager.save_data.assert_not_called()

    def test_codex_connection_controls_show_authenticated_status_and_actions(self):
        fake_st = FakeStreamlit()
        fake_engine = SimpleNamespace(
            get_status=lambda: {
                "authenticated": True,
                "mode": "chatgpt",
                "info": "Logged in using ChatGPT",
            },
            logout=Mock(return_value={"message": "logged out"}),
        )

        with patch("src.ui.chat_page.st", fake_st):
            status = _render_codex_connection_controls(
                engine=fake_engine,
                key_prefix="test_status",
                sandbox_mode="workspace-write",
                network_access=True,
                refresh_status=True,
            )

        self.assertTrue(status["authenticated"])
        self.assertTrue(any("συνδεδεμένος" in message for _kind, message in fake_st.messages))
        labels = [label for label, _key, _kwargs in fake_st.buttons]
        self.assertIn("Αποσύνδεση από Codex", labels)
        self.assertIn("Ανανέωση κατάστασης", labels)

    def test_codex_chat_does_not_run_workspace_turn_without_codex_session(self):
        fake_st = FakeStreamlit(chat_prompt="Fix Auth0 login in src/auth.py")
        fake_engine = SimpleNamespace(
            get_status=lambda: {
                "authenticated": False,
                "info": "Not logged in",
            }
        )
        state_manager = SimpleNamespace(
            data=SchoolScheduleInput(
                assistant_settings=AssistantSettings(
                    provider="codex_sdk_auth0",
                    codex_require_auth0=False,
                )
            ),
            get_validation_issue_counts=lambda: {"error": 0, "warning": 0, "info": 0},
        )

        with patch("src.ui.chat_page.st", fake_st), patch(
            "src.ui.chat_page.get_current_user", return_value=None
        ), patch("src.ui.chat_page.auth0_runtime_status", return_value=(False, "missing OIDC")), patch(
            "src.ui.chat_page._initialize_codex_engine_if_needed", return_value=fake_engine
        ), patch("src.ui.chat_page._handle_codex_turn") as codex_turn, patch(
            "src.ui.chat_page._handle_state_information_query", return_value=None
        ):
            _render_codex_chat_page(state_manager)

        codex_turn.assert_not_called()
        self.assertIn(
            "Το αίτημα χρειάζεται OpenAI/Codex agent",
            fake_st.session_state.assistant_messages[-1]["content"],
        )

    def test_codex_chat_still_behaves_like_chat_without_codex_session_for_simple_prompt(self):
        fake_st = FakeStreamlit(chat_prompt="Είσαι εδώ;")
        fake_engine = SimpleNamespace(
            get_status=lambda: {
                "authenticated": False,
                "info": "Not logged in",
            }
        )
        state_manager = SimpleNamespace(
            data=SchoolScheduleInput(
                assistant_settings=AssistantSettings(
                    provider="codex_sdk_auth0",
                    codex_require_auth0=False,
                )
            ),
            get_validation_issue_counts=lambda: {"error": 0, "warning": 0, "info": 0},
        )

        with patch("src.ui.chat_page.st", fake_st), patch(
            "src.ui.chat_page.get_current_user", return_value=None
        ), patch("src.ui.chat_page.auth0_runtime_status", return_value=(False, "missing OIDC")), patch(
            "src.ui.chat_page._initialize_codex_engine_if_needed", return_value=fake_engine
        ), patch("src.ui.chat_page._handle_codex_turn") as codex_turn, patch(
            "src.ui.chat_page._handle_state_information_query", return_value=None
        ):
            _render_codex_chat_page(state_manager)

        codex_turn.assert_not_called()
        self.assertIn("Ναι, είμαι εδώ", fake_st.session_state.assistant_messages[-1]["content"])
        self.assertNotIn("Codex agent δεν είναι έτοιμος", fake_st.session_state.assistant_messages[-1]["content"])

    def test_assistant_conversation_history_can_start_open_and_delete_chats(self):
        fake_st = SimpleNamespace(
            session_state=AttrSessionState(
                {
                    "assistant_messages": [
                        {"role": "assistant", "content": "αρχικός έλεγχος"},
                        {"role": "user", "content": "πρώτη συνομιλία"},
                        {"role": "assistant", "content": "πρώτη απάντηση"},
                    ],
                    "assistant_conversations": [],
                    "assistant_active_conversation_id": None,
                    "assistant_prompt_nonce": 0,
                    "assistant_preface_signature": None,
                    "assistant_pending_change": None,
                    "assistant_pending_task": None,
                    "sections_wizard_pending": None,
                    "assistant_last_sections_recipe": None,
                    "codex_thread_id": "thread",
                    "assistant_codex_sandbox_mode": "read-only",
                    "assistant_codex_thread_owner": "owner",
                }
            )
        )
        state_manager = SimpleNamespace(
            get_validation_summary=Mock(return_value="Δεν βρήκα ελλείψεις."),
        )

        with patch("src.ui.chat_page.st", fake_st):
            _sync_active_assistant_conversation()
            conversation_id = fake_st.session_state.assistant_active_conversation_id
            self.assertIsNotNone(conversation_id)
            self.assertEqual(len(fake_st.session_state.assistant_conversations), 1)

            _start_new_assistant_chat(state_manager)
            self.assertIsNone(fake_st.session_state.assistant_active_conversation_id)
            self.assertEqual(fake_st.session_state.codex_thread_id, None)
            self.assertEqual(len(fake_st.session_state.assistant_conversations), 1)
            self.assertFalse(any(message["role"] == "user" for message in fake_st.session_state.assistant_messages))

            self.assertTrue(_activate_assistant_conversation(conversation_id, state_manager))
            self.assertEqual(fake_st.session_state.assistant_active_conversation_id, conversation_id)
            self.assertTrue(
                any(message["content"] == "πρώτη συνομιλία" for message in fake_st.session_state.assistant_messages)
            )

            self.assertTrue(_delete_assistant_conversation(conversation_id, state_manager))
            self.assertEqual(fake_st.session_state.assistant_conversations, [])
            self.assertIsNone(fake_st.session_state.assistant_active_conversation_id)

    def test_codex_status_uses_account_server_without_legacy_session_store(self):
        expected = {"authenticated": False, "mode": "chatgpt", "info": "OpenAI/Codex"}
        with TemporaryDirectory() as tmpdir, patch("src.codex_agent_wrapper.account_status", return_value=expected.copy()) as status:
            engine = CodexAgentWrapper(working_dir=tmpdir)
            result = engine.get_status()
        self.assertFalse(result["authenticated"])
        self.assertEqual(result["mode"], "chatgpt")
        self.assertEqual(result["workingDir"], tmpdir)
        status.assert_called_once_with()

    def test_codex_login_passes_synchronous_choice_to_account_server(self):
        expected = {"status": "ok", "authenticated": True, "message": "done"}
        with TemporaryDirectory() as tmpdir, patch("src.codex_agent_wrapper.start_login", return_value=expected) as login:
            result = CodexAgentWrapper(working_dir=tmpdir).login(wait_for_completion=True)
        self.assertEqual(result, expected)
        login.assert_called_once_with(wait_for_completion=True)

    def test_native_codex_browser_open_uses_macos_open_fallback(self):
        completed = subprocess.CompletedProcess(args=["/usr/bin/open", "url"], returncode=0)
        with patch("src.codex_agent_wrapper.webbrowser.open", return_value=False), patch(
            "src.codex_agent_wrapper.sys.platform",
            "darwin",
        ), patch("src.codex_agent_wrapper.subprocess.run", return_value=completed) as run:
            self.assertTrue(_open_auth_url("https://auth.openai.com/oauth/authorize?state=test"))

        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][0], "/usr/bin/open")

    def test_native_codex_cli_exit_policy_allows_login_start_states(self):
        self.assertEqual(_cli_exit_code("login", {"status": "started"}), 0)
        self.assertEqual(_cli_exit_code("login", {"status": "already_authenticated"}), 0)
        self.assertEqual(_cli_exit_code("login", {"status": "in_progress"}), 0)
        self.assertEqual(_cli_exit_code("login", {"status": "error", "authenticated": False}), 1)

    def test_native_codex_authorization_url_matches_lawcanvas_mathcanvas_oauth_boundary(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            engine = CodexAgentWrapper(working_dir=tmpdir)
            url = engine._authorization_url(challenge="challenge", state="state")

        parsed = urlparse(url)
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        self.assertEqual(f"{parsed.scheme}://{parsed.netloc}{parsed.path}", "https://auth.openai.com/oauth/authorize")
        self.assertEqual(query["client_id"], "app_EMoamEEZ73f0CkXaXp7hrann")
        self.assertEqual(query["redirect_uri"], "http://localhost:1455/auth/callback")
        self.assertEqual(query["response_type"], "code")
        self.assertEqual(query["scope"], "openid profile email offline_access")
        self.assertEqual(query["code_challenge"], "challenge")
        self.assertEqual(query["code_challenge_method"], "S256")
        self.assertEqual(query["id_token_add_organizations"], "true")
        self.assertEqual(query["codex_cli_simplified_flow"], "true")
        self.assertEqual(query["originator"], "codex_cli")
        self.assertEqual(query["state"], "state")

    def test_native_codex_loopback_policy_matches_lawcanvas_callback_boundary(self):
        code_decision = _oauth_loopback_request_decision(
            method="GET",
            target="/auth/callback?code=abc&state=xyz",
            expected_path="/auth/callback",
        )
        error_decision = _oauth_loopback_request_decision(
            method="GET",
            target="/auth/callback?error=access_denied",
            expected_path="/auth/callback",
        )
        prefetch_decision = _oauth_loopback_request_decision(
            method="GET",
            target="/auth/callback",
            expected_path="/auth/callback",
        )
        head_decision = _oauth_loopback_request_decision(
            method="HEAD",
            target="/auth/callback?code=abc",
            expected_path="/auth/callback",
        )
        options_decision = _oauth_loopback_request_decision(
            method="OPTIONS",
            target="/auth/callback?code=abc",
            expected_path="/auth/callback",
        )
        post_decision = _oauth_loopback_request_decision(
            method="POST",
            target="/auth/callback?code=abc",
            expected_path="/auth/callback",
        )
        wrong_path_decision = _oauth_loopback_request_decision(
            method="GET",
            target="/favicon.ico",
            expected_path="/auth/callback",
        )

        self.assertEqual(code_decision, ("complete", "200 OK", "", {"code": "abc", "state": "xyz"}))
        self.assertEqual(error_decision, ("complete", "200 OK", "", {"error": "access_denied"}))
        self.assertEqual(prefetch_decision, ("respond", "204 No Content", "", {}))
        self.assertEqual(head_decision, ("respond", "204 No Content", "", {}))
        self.assertEqual(options_decision, ("respond", "204 No Content", "", {}))
        self.assertEqual(post_decision, ("respond", "405 Method Not Allowed", "Method Not Allowed", {}))
        self.assertEqual(wrong_path_decision, ("respond", "404 Not Found", "Not Found", {}))

    def test_native_codex_refresh_token_policy_matches_lawcanvas_rotation_rules(self):
        with self.assertRaises(MissingRotatedCodexRefreshTokenError):
            _resolved_refresh_token(
                response_refresh_token=None,
                fallback_refresh_token="old-refresh",
                is_refresh_grant=True,
                requires_rotation=True,
            )

        self.assertEqual(
            _resolved_refresh_token(
                response_refresh_token=None,
                fallback_refresh_token="old-refresh",
                is_refresh_grant=True,
                requires_rotation=False,
            ),
            "old-refresh",
        )
        self.assertEqual(
            _resolved_refresh_token(
                response_refresh_token="new-refresh",
                fallback_refresh_token="old-refresh",
                is_refresh_grant=True,
                requires_rotation=True,
            ),
            "new-refresh",
        )

    def test_native_codex_expired_session_deletes_store_when_rotated_refresh_is_missing(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            engine = CodexAgentWrapper(working_dir=tmpdir)
            store = SimpleNamespace(
                read=Mock(
                    return_value={
                        "tokens": {
                            "access_token": "old-token",
                            "refresh_token": "old-refresh",
                            "expires_at": 1,
                        }
                    }
                ),
                write=Mock(),
                delete=Mock(),
            )
            engine._store = store
            with patch.object(engine, "_refresh_tokens", side_effect=MissingRotatedCodexRefreshTokenError()):
                with self.assertRaises(CodexAgentError):
                    engine._ensure_valid_session()

        store.delete.assert_called_once()
        store.write.assert_not_called()

    def test_native_codex_request_matches_lawcanvas_responses_shape(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            engine = CodexAgentWrapper(working_dir=tmpdir)
            request = engine._build_response_request(
                prompt="test prompt",
                session={"tokens": {"access_token": "token", "account_id": "acct"}},
                allow_web_search=True,
            )

        self.assertTrue(request["url"].endswith("/responses"))
        self.assertEqual(request["headers"]["Authorization"], "Bearer token")
        self.assertEqual(request["headers"]["OpenAI-Beta"], "responses=experimental")
        self.assertEqual(request["headers"]["chatgpt-account-id"], "acct")
        self.assertEqual(request["payload"]["store"], False)
        self.assertEqual(request["payload"]["stream"], True)
        self.assertEqual(request["payload"]["input"][0]["content"][0]["type"], "input_text")
        self.assertEqual(request["payload"]["tools"], [{"type": "web_search"}])
        self.assertNotIn("reasoning", request["payload"])

    def test_native_codex_request_preserves_chat_history_like_lawcanvas(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            engine = CodexAgentWrapper(working_dir=tmpdir)
            request = engine._build_response_request(
                prompt="τρέχον μήνυμα",
                session={"tokens": {"access_token": "token"}},
                instructions="system instructions",
                conversation=[
                    {"role": "user", "content": "πρώτο μήνυμα"},
                    {"role": "assistant", "content": "πρώτη απάντηση"},
                    {"role": "user", "content": "τρέχον μήνυμα"},
                ],
                allow_web_search=False,
            )

        self.assertEqual(request["payload"]["instructions"], "system instructions")
        self.assertEqual(len(request["payload"]["input"]), 3)
        self.assertEqual(request["payload"]["input"][0]["role"], "user")
        self.assertEqual(request["payload"]["input"][0]["content"][0]["type"], "input_text")
        self.assertEqual(request["payload"]["input"][1]["role"], "assistant")
        self.assertEqual(request["payload"]["input"][1]["content"][0]["type"], "output_text")
        self.assertNotIn("tools", request["payload"])

    def test_native_codex_request_adds_image_attachment_to_latest_user_turn(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            image_path = f"{tmpdir}/screenshot.png"
            image_bytes = b"\x89PNG\r\n\x1a\nminimal-test-image"
            with open(image_path, "wb") as image_file:
                image_file.write(image_bytes)

            engine = CodexAgentWrapper(working_dir=tmpdir)
            request = engine._build_response_request(
                prompt="διάβασε το screenshot",
                session={"tokens": {"access_token": "token"}},
                conversation=[
                    {"role": "assistant", "content": "παλιά απάντηση"},
                    {"role": "user", "content": "διάβασε το screenshot"},
                ],
                image_attachments=[{"path": image_path, "mime_type": "image/png"}],
                allow_web_search=False,
            )

        latest_content = request["payload"]["input"][-1]["content"]
        self.assertEqual(latest_content[0], {"type": "input_text", "text": "διάβασε το screenshot"})
        self.assertEqual(latest_content[1]["type"], "input_image")
        self.assertTrue(latest_content[1]["image_url"].startswith("data:image/png;base64,"))
        encoded = latest_content[1]["image_url"].split(",", 1)[1]
        self.assertEqual(base64.b64decode(encoded), image_bytes)

    def test_native_codex_request_downsizes_valid_large_image_attachment(self):
        try:
            from PIL import Image
        except Exception as exc:
            raise unittest.SkipTest(f"Pillow is not available: {exc}")

        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            image_path = f"{tmpdir}/large-screenshot.png"
            Image.effect_noise((2200, 1600), 90).convert("RGB").save(image_path, format="PNG")
            original_size = os.path.getsize(image_path)

            engine = CodexAgentWrapper(working_dir=tmpdir)
            request = engine._build_response_request(
                prompt="διάβασε το μεγάλο screenshot",
                session={"tokens": {"access_token": "token"}},
                conversation=[{"role": "user", "content": "διάβασε το μεγάλο screenshot"}],
                image_attachments=[{"path": image_path, "mime_type": "image/png"}],
                allow_web_search=False,
            )

        latest_content = request["payload"]["input"][-1]["content"]
        self.assertEqual(latest_content[1]["type"], "input_image")
        self.assertTrue(latest_content[1]["image_url"].startswith("data:image/jpeg;base64,"))
        encoded = latest_content[1]["image_url"].split(",", 1)[1]
        optimized_bytes = base64.b64decode(encoded)
        self.assertLess(len(optimized_bytes), original_size)
        optimized_image = Image.open(io.BytesIO(optimized_bytes))
        self.assertLessEqual(max(optimized_image.size), 1800)

    def test_native_codex_request_adds_document_file_attachment_to_latest_user_turn(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            file_path = f"{tmpdir}/schedule.pdf"
            file_bytes = b"%PDF-1.4 minimal-test-pdf"
            with open(file_path, "wb") as file_obj:
                file_obj.write(file_bytes)

            engine = CodexAgentWrapper(working_dir=tmpdir)
            request = engine._build_response_request(
                prompt="έλεγξε το αρχείο",
                session={"tokens": {"access_token": "token"}},
                conversation=[{"role": "user", "content": "έλεγξε το αρχείο"}],
                file_attachments=[{"path": file_path, "mime_type": "application/pdf"}],
                allow_web_search=False,
            )

        latest_content = request["payload"]["input"][-1]["content"]
        self.assertEqual(latest_content[1]["type"], "input_file")
        self.assertEqual(latest_content[1]["filename"], "schedule.pdf")
        self.assertTrue(latest_content[1]["file_data"].startswith("data:application/pdf;base64,"))
        encoded = latest_content[1]["file_data"].split(",", 1)[1]
        self.assertEqual(base64.b64decode(encoded), file_bytes)

    def test_native_codex_request_adds_remote_file_and_url_text_context(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
            },
            clear=False,
        ):
            engine = CodexAgentWrapper(working_dir=tmpdir)
            request = engine._build_response_request(
                prompt="σύγκρινε τα links",
                session={"tokens": {"access_token": "token"}},
                conversation=[{"role": "user", "content": "σύγκρινε τα links"}],
                remote_file_attachments=[{"url": "https://example.com/program.pdf"}],
                text_attachments=[
                    {
                        "title": "Fetched URL page context",
                        "source": "https://example.com/page",
                        "text": "Σελίδα με οδηγίες προγράμματος.",
                    }
                ],
                allow_web_search=False,
            )

        latest_content = request["payload"]["input"][-1]["content"]
        self.assertEqual(latest_content[1], {"type": "input_file", "file_url": "https://example.com/program.pdf"})
        self.assertEqual(latest_content[2]["type"], "input_text")
        self.assertIn("Fetched URL page context", latest_content[2]["text"])
        self.assertIn("https://example.com/page", latest_content[2]["text"])
        self.assertIn("Σελίδα με οδηγίες προγράμματος.", latest_content[2]["text"])

    def test_native_codex_request_adds_reasoning_effort_when_configured(self):
        with TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ",
            {
                "SCHOOL_SCHEDULE_CODEX_SESSION_DIR": tmpdir,
                "SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN": "1",
                "SCHOOL_SCHEDULE_CODEX_REASONING_EFFORT": "high",
            },
            clear=False,
        ):
            engine = CodexAgentWrapper(working_dir=tmpdir)
            request = engine._build_response_request(
                prompt="test prompt",
                session={"tokens": {"access_token": "token"}},
                allow_web_search=False,
            )

        self.assertEqual(request["payload"]["reasoning"], {"effort": "high"})

    def test_codex_conversation_turns_use_current_chat_history(self):
        fake_st = SimpleNamespace(
            session_state={
                "assistant_messages": [
                    {"role": "assistant", "content": "παλιά απάντηση"},
                    {"role": "user", "content": "τρέχουσα ερώτηση"},
                ]
            }
        )
        with patch("src.ui.chat_page.st", fake_st):
            turns = _codex_conversation_turns("τρέχουσα ερώτηση")

        self.assertEqual(
            turns,
            [
                {"role": "assistant", "content": "παλιά απάντηση"},
                {"role": "user", "content": "τρέχουσα ερώτηση"},
            ],
        )

    def test_codex_stream_uses_account_server_and_explicit_search_setting(self):
        with TemporaryDirectory() as tmpdir, patch("src.codex_agent_wrapper.CodexAppServerClient") as server, patch("src.codex_agent_wrapper.validate_model_choice", return_value=("test-model", "medium", "")), patch("src.codex_agent_wrapper.requests.post") as legacy_post:
            client = server.return_value.__enter__.return_value
            client.request.side_effect = [
                {"account": {"type": "chatgpt"}},
                {"thread": {"id": "TEST_THREAD"}},
                {"turn": {"id": "TEST_TURN"}},
            ]
            client.read_until_notification.return_value = {"turn": {"status": "completed"}}
            client.collect_turn_text.return_value = "ok"
            events = list(CodexAgentWrapper(working_dir=tmpdir).run_streamed("hi", network_access=True))
        self.assertEqual(events[-1], {"type": "chunk", "content": "ok"})
        self.assertEqual(client.request.call_args_list[1].args[0], "thread/start")
        params = client.request.call_args_list[1].args[1]
        self.assertEqual(params["config"], {"web_search": "live"})
        self.assertEqual(params["sandbox"], "read-only")
        self.assertEqual(params["approvalPolicy"], "never")
        legacy_post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
