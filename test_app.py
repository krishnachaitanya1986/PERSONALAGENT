import unittest

from streamlit.testing.v1 import AppTest

from core import AGENT_PROMPT, Assistant


class Tests(unittest.TestCase):
    def test_topic_answers_require_ten_summary_points(self):
        self.assertIn("exactly 10 concise, useful, numbered points (1 through 10)", AGENT_PROMPT)
        self.assertIn("Do not force this format on action confirmations", AGENT_PROMPT)

    def test_actions(self):
        items = {}
        for command, decision, expected in [
            ("add Java", False, {}),
            ("add Java", True, {"Java": False}),
            ("complete Java", True, {"Java": True}),
            ("delete Java", False, {"Java": True}),
            ("delete Java", True, {}),
        ]:
            a = Assistant()
            self.assertIn("__interrupt__", a.run({"items": items, "prompt": command}))
            items = a.decide(decision)["items"]
            self.assertEqual(items, expected)
            with self.assertRaises(ValueError):
                a.decide(True)

    def test_ui(self):
        app = AppTest.from_file("app.py").run()
        app.chat_input[0].set_value("add Java").run()
        self.assertEqual(app.session_state["items"], {})
        self.assertEqual(app.session_state["history"][-1]["request"], "add Java")
        self.assertEqual(app.session_state["history"][-1]["status"], "Awaiting approval")
        app.button[0].click().run()
        self.assertEqual(app.session_state["items"], {"Java": False})
        self.assertEqual(app.session_state["history"][-1]["status"], "Completed")
        self.assertFalse(app.exception or app.warning)
