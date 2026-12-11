import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import codex_app_server as server
from src.codex_agent_wrapper import CodexAgentWrapper
from src.codex_attachments import document_text, remote_document_text


class CodexCatalogTests(unittest.TestCase):
    def setUp(self):
        self.model = server.normalize_model({
            "id": "future-alias", "model": "future-model", "displayName": "Future Model",
            "isDefault": True, "supportedReasoningEfforts": [{"reasoningEffort": "future-effort"}],
            "defaultReasoningEffort": "future-effort",
            "serviceTiers": [{"id": "future-speed", "name": "Future Speed"}],
        })

    def catalog(self):
        return patch.object(server, "list_models", return_value={"status": "success", "models": [self.model]})

    def test_future_model_effort_and_speed_need_no_allowlist(self):
        with self.catalog():
            self.assertEqual(server.validate_model_choice("future-alias", "future-effort", "future-speed"),
                             ("future-model", "future-effort", "future-speed"))

    def test_automatic_uses_catalog_default_and_standard_speed(self):
        with self.catalog():
            self.assertEqual(server.validate_model_choice("", "", ""), ("future-model", "future-effort", "default"))

    def test_retired_or_unsupported_choices_do_not_silently_fallback(self):
        with self.catalog():
            for selection in [("retired", "", ""), ("", "unsupported", ""), ("", "", "unsupported")]:
                with self.assertRaises(server.CodexAppServerError):
                    server.validate_model_choice(*selection)

    def test_failed_catalog_blocks_even_automatic(self):
        with patch.object(server, "list_models", return_value={"status": "error", "message": "offline"}):
            with self.assertRaisesRegex(server.CodexAppServerError, "offline"):
                server.validate_model_choice("", "", "")

    def test_legacy_speed_tier_shape(self):
        self.assertEqual(server.normalize_model({"id": "future", "additionalSpeedTiers": ["priority"]})["service_tiers"][0]["id"], "priority")

    def test_api_key_is_not_inherited(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict("os.environ", {
            "SCHOOL_SCHEDULE_CODEX_HOME": directory, "OPENAI_API_KEY": "test-secret", "CODEX_API_KEY": "test-secret"
        }):
            environment = server.codex_environment()
            self.assertNotIn("OPENAI_API_KEY", environment)
            self.assertNotIn("CODEX_API_KEY", environment)


class CodexTransportTests(unittest.TestCase):
    def test_final_message_is_collected_but_not_reasoning_or_commentary(self):
        client = server.CodexAppServerClient.__new__(server.CodexAppServerClient)
        client._completed_text = []
        client._pending_notifications = []
        for phase in ["commentary", "final_answer"]:
            client._stash_message({"method": "item/completed", "params": {"item": {
                "type": "agentMessage", "phase": phase, "text": phase
            }}})
        self.assertEqual(client.collect_turn_text("thread", "turn"), "final_answer")

    def test_notification_arriving_before_response_is_retained(self):
        client = server.CodexAppServerClient.__new__(server.CodexAppServerClient)
        client._pending_notifications = [{"method": "turn/completed", "params": {"turn": {"status": "completed"}}}]
        self.assertEqual(client.read_until_notification("turn/completed", timeout=1)["turn"]["status"], "completed")

    def test_failed_turn_never_returns_partial_plan(self):
        class Client:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def request(self, method, params, **kwargs):
                if method == "account/read": return {"account": {"type": "chatgpt"}}
                if method == "thread/start": return {"thread": {"id": "thread"}}
                return {"turn": {"id": "turn"}}
            def read_until_notification(self, *args, **kwargs):
                return {"turn": {"status": "failed", "error": {"message": "failed test"}}}
            def collect_turn_text(self, *args):
                raise AssertionError("Must not read partial result of failed turn")
        wrapper = CodexAgentWrapper.__new__(CodexAgentWrapper)
        with patch("src.codex_agent_wrapper.CodexAppServerClient", Client), patch(
            "src.codex_agent_wrapper.validate_model_choice", return_value=("future", "low", "default")
        ), patch("src.codex_agent_wrapper.app_codex_workspace", return_value=Path("/tmp")):
            events = list(wrapper.run_streamed("test"))
        self.assertEqual(events[-1], {"type": "error", "content": "failed test"})
        self.assertFalse(any(event["type"] == "chunk" for event in events))


class CodexAttachmentTests(unittest.TestCase):
    def test_attachment_content_and_prompt_are_sent_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.csv"
            path.write_text("class,hours\nA1,4", encoding="utf-8")
            wrapper = CodexAgentWrapper.__new__(CodexAgentWrapper)
            inputs = wrapper._app_server_user_input(prompt="test", conversation=[{"role": "user", "content": "test"}],
                                                    file_attachments=[{"path": str(path)}])
            self.assertEqual(inputs[0]["text"].count("user: test"), 1)
            self.assertIn("A1,4", inputs[0]["text"])

    def test_xlsx_content_is_available_without_shell_tools(self):
        from openpyxl import Workbook
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.xlsx"
            workbook = Workbook()
            workbook.active.append(["A1", 4])
            workbook.save(path)
            self.assertIn("A1\t4", document_text(str(path)))

    def test_remote_file_respects_network_setting(self):
        with patch("src.codex_attachments.requests.get") as get:
            with self.assertRaises(ValueError):
                remote_document_text("https://example.com/test.pdf", network_access=False)
            get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
