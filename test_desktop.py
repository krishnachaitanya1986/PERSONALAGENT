import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import Assistant
from desktop import DesktopAction, DesktopExecutor, parse_command, validate


class DesktopTests(unittest.TestCase):
    def data(self, prompt):
        return {"prompt": prompt, "items": {}, "history": []}

    def test_parse(self):
        action = parse_command("Open YouTube and play peaceful piano")
        self.assertEqual(action.action, "youtube_search")
        self.assertEqual(action.target, "peaceful piano")
        action = parse_command("Play lo-fi beats on Spotify")
        self.assertEqual(action.action, "media_search")
        self.assertEqual(action.source, "spotify")
        self.assertEqual(action.target, "lo-fi beats")
        action = parse_command("Search Apple Music for jazz classics")
        self.assertEqual(action.source, "apple_music")
        self.assertEqual(action.target, "jazz classics")
        self.assertEqual(
            parse_command("Play https://www.youtube.com/watch?v=abc123").action,
            "open_website",
        )
        action = parse_command("Search buses from Delhi to Jaipur on redbus.in")
        self.assertEqual(action.action, "website_search")
        self.assertEqual(action.target, "buses from Delhi to Jaipur")
        self.assertEqual(action.source, "https://redbus.in")
        action = parse_command("Open https://example.com/help")
        self.assertEqual(action.action, "open_website")
        self.assertEqual(action.target, "https://example.com/help")
        action = parse_command("Open redbus.in")
        self.assertEqual(action.target, "https://redbus.in")
        self.assertEqual(parse_command("Open IntelliJ").action, "open_app")
        self.assertEqual(parse_command("Set volume to 30%").target, "30")
        self.assertIsNotNone(validate(DesktopAction(action="set_volume", target="150")))
        self.assertIsNotNone(
            validate(DesktopAction(action="create_project", target="../escape"))
        )
        self.assertIsNotNone(
            validate(DesktopAction(action="open_website", target="file:///etc/passwd"))
        )
        self.assertIsNotNone(
            validate(
                DesktopAction(action="media_search", target="music", source="other")
            )
        )
        self.assertIsNotNone(
            validate(
                DesktopAction(
                    action="website_search",
                    target="buses",
                    source="file:///etc/passwd",
                )
            )
        )
        self.assertIsNone(parse_command("Run rm -rf"))

    @patch("desktop.platform.system", return_value="Darwin")
    @patch("desktop.subprocess.run")
    def test_open_search(self, run, _system):
        client = Mock()
        assistant = Assistant(client=client, executor=DesktopExecutor(True))
        result = assistant.run(self.data("Open YouTube and play peaceful piano"))
        self.assertIn("Opened YouTube search", result["reply"])
        self.assertEqual(
            run.call_args.args[0],
            (
                "/usr/bin/open",
                "https://www.youtube.com/results?search_query=peaceful+piano",
            ),
        )
        self.assertNotIn("__interrupt__", result)
        client.chat.completions.create.assert_not_called()

    @patch("desktop.platform.system", return_value="Darwin")
    @patch("desktop.subprocess.run")
    def test_media_search_and_direct_video(self, run, _system):
        assistant = Assistant(executor=DesktopExecutor(True))
        result = assistant.run(self.data("Play lo-fi beats on Spotify"))
        self.assertIn("Opened Spotify search", result["reply"])
        self.assertEqual(
            run.call_args.args[0],
            ("/usr/bin/open", "https://open.spotify.com/search/lo-fi%20beats"),
        )
        result = assistant.run(
            self.data("Play https://www.youtube.com/watch?v=abc123")
        )
        self.assertIn("Requested your browser to open", result["reply"])
        self.assertEqual(
            run.call_args.args[0],
            ("/usr/bin/open", "https://www.youtube.com/watch?v=abc123"),
        )

    @patch("desktop.platform.system", return_value="Darwin")
    @patch("desktop.subprocess.run")
    def test_generic_website_search(self, run, _system):
        assistant = Assistant(executor=DesktopExecutor(True))
        result = assistant.run(
            self.data("Search buses from Delhi to Jaipur on redbus.in")
        )
        self.assertIn("limited to redbus.in", result["reply"])
        self.assertIn("publicly indexed pages", result["reply"])
        self.assertEqual(
            run.call_args.args[0],
            (
                "/usr/bin/open",
                "https://www.google.com/search?q=site%3Aredbus.in+buses+from+Delhi+to+Jaipur",
            ),
        )

    @patch("desktop.platform.system", return_value="Darwin")
    def test_project_approval(self, _system):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            executor = DesktopExecutor(True, home)
            a = Assistant(executor=executor)
            result = a.run(self.data("Create Python project Demo"))
            self.assertIn("__interrupt__", result)
            self.assertFalse((home / "ChittiProjects").exists())
            a.decide(False)
            self.assertFalse((home / "ChittiProjects").exists())
            b = Assistant(executor=executor)
            b.run(self.data("Create Python project Demo"))
            self.assertIn("Created Python project", b.decide(True)["reply"])
            self.assertTrue((home / "ChittiProjects/Demo/main.py").exists())
            with self.assertRaises(ValueError):
                b.decide(True)

    def test_cloud_disabled(self):
        result = Assistant(executor=DesktopExecutor(False)).run(
            self.data("Open YouTube")
        )
        self.assertIn("disabled", result["reply"])

    @patch("desktop.platform.system", return_value="Darwin")
    @patch("desktop.subprocess.run")
    def test_inferred_command_needs_approval(self, run, _system):
        def completion(content):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

        for decision in (False, True):
            client = Mock()
            client.chat.completions.create.side_effect = [
                completion(
                    '{"role":"desktop","action":"open_app","text":"calculator"}'
                ),
            ]
            assistant = Assistant(client=client, executor=DesktopExecutor(True))
            result = assistant.run(self.data("Could you start my calculator please?"))
            self.assertIn("__interrupt__", result)
            run.assert_not_called()
            assistant.decide(decision)
            client.chat.completions.create.assert_called_once()
            if decision:
                run.assert_called_once()
            else:
                run.assert_not_called()
