import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import Assistant
from desktop import DesktopAction, DesktopExecutor, parse_command


@patch("desktop.platform.system", return_value="Darwin")
class FileActionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        for root in ("Downloads", "Documents", "Desktop"):
            (self.home / root).mkdir()
        self.downloads = self.home / "Downloads"
        self.executor = DesktopExecutor(True, self.home)

    def ask(self, prompt):
        flow = Assistant(executor=self.executor)
        result = flow.run({"prompt": prompt, "items": {}, "history": []})
        return flow, result

    def test_create_and_reject(self, _system):
        flow, result = self.ask("Create a folder named Java in Downloads")
        self.assertIn("Create folder", result["__interrupt__"][0].value["title"])
        self.assertFalse((self.downloads / "Java").exists())
        flow.decide(False)
        self.assertFalse((self.downloads / "Java").exists())
        flow, _result = self.ask("Create folder Downloads/Java")
        self.assertIn("Created folder", flow.decide(True)["reply"])
        self.assertTrue((self.downloads / "Java").is_dir())

    def test_combined_move(self, _system):
        (self.downloads / "notes.txt").write_text("hello")
        (self.downloads / "study.pdf").write_text("pdf")
        (self.downloads / ".hidden").write_text("hidden")
        (self.downloads / "folder").mkdir()
        (self.downloads / "link").symlink_to(self.downloads / "notes.txt")
        flow, result = self.ask(
            "Create a folder named Java in Downloads and move all files into it"
        )
        review = result["__interrupt__"][0].value["title"]
        self.assertIn("Move 2 file(s)", review)
        self.assertIn("notes.txt", review)
        self.assertIn("study.pdf", review)
        self.assertFalse((self.downloads / "Java").exists())
        self.assertIn("Moved 2 of 2", flow.decide(True)["reply"])
        self.assertEqual((self.downloads / "Java/notes.txt").read_text(), "hello")
        self.assertEqual((self.downloads / "Java/study.pdf").read_text(), "pdf")
        self.assertFalse((self.downloads / "notes.txt").exists())
        self.assertTrue((self.downloads / ".hidden").exists())
        self.assertTrue((self.downloads / "link").is_symlink())
        self.assertTrue((self.downloads / "folder").is_dir())

    def test_reject_move_and_stale_preview(self, _system):
        file = self.downloads / "file.txt"
        file.write_text("initial")
        flow, _result = self.ask("Move all files from Downloads to Downloads/Archive")
        flow.decide(False)
        self.assertTrue(file.exists())
        self.assertFalse((self.downloads / "Archive").exists())
        flow, _result = self.ask("Move all files from Downloads to Downloads/Archive")
        file.write_text("changed after review")
        result = flow.decide(True)
        self.assertIn("changed", result["reply"].lower())
        self.assertTrue(file.exists())
        self.assertFalse((self.downloads / "Archive").exists())

    def test_delete_requires_approval_and_preserves_other_items(self, _system):
        target = self.downloads / "notes.txt"
        target.write_text("approved target")
        other = self.downloads / "keep.txt"
        other.write_text("not selected")
        (self.downloads / ".hidden.txt").write_text("hidden")
        (self.downloads / "folder.txt").mkdir()
        (self.downloads / "link.txt").symlink_to(other)

        flow, result = self.ask("Delete file notes.txt from Downloads")
        review = result["__interrupt__"][0].value["title"]
        self.assertIn("Permanently delete 1 file(s)", review)
        self.assertIn("notes.txt", review)
        self.assertTrue(target.exists())
        flow.decide(False)
        self.assertTrue(target.exists())

        flow, result = self.ask("Delete file notes.txt from Downloads")
        self.assertIn("__interrupt__", result)
        reply = flow.decide(True)["reply"]
        self.assertIn("Deleted 1 of 1", reply)
        self.assertFalse(target.exists())
        self.assertTrue(other.exists())
        self.assertTrue((self.downloads / ".hidden.txt").exists())
        self.assertTrue((self.downloads / "folder.txt").is_dir())
        self.assertTrue((self.downloads / "link.txt").is_symlink())

    def test_delete_extension_filter_and_stale_preview(self, _system):
        pdf = self.downloads / "notes.pdf"
        pdf.write_text("original")
        other = self.downloads / "notes.txt"
        other.write_text("keep")
        flow, result = self.ask("Delete all PDF files from Downloads")
        self.assertIn(
            "Permanently delete 1 file(s)", result["__interrupt__"][0].value["title"]
        )
        pdf.write_text("changed after review")
        reply = flow.decide(True)["reply"]
        self.assertIn("changed", reply.lower())
        self.assertTrue(pdf.exists())
        self.assertTrue(other.exists())

        action = parse_command("Delete all PDF files from Downloads")
        self.assertEqual(action.suffix, ".PDF")

    def test_filter_and_collision(self, _system):
        dest = self.home / "Documents/Java"
        dest.mkdir()
        pdf = self.downloads / "first.PDF"
        pdf.write_text("data")
        (self.downloads / "other.txt").write_text("other")
        (dest / "first.PDF").write_text("existing")
        _flow, result = self.ask("Move all PDF files from Downloads to Documents/Java")
        self.assertNotIn("__interrupt__", result)
        self.assertIn("already contains", result["reply"])
        self.assertEqual((dest / "first.PDF").read_text(), "existing")
        (dest / "first.PDF").unlink()
        flow, result = self.ask("Move all PDF files from Downloads to Documents/Java")
        self.assertIn("Move 1 file(s)", result["__interrupt__"][0].value["title"])
        self.assertIn("Moved 1 of 1", flow.decide(True)["reply"])
        self.assertTrue((self.downloads / "other.txt").exists())
        self.assertTrue((dest / "first.PDF").exists())

    def test_path_escape_and_symlink(self, _system):
        for target in ("Downloads/../escape", "/tmp/escape", "Downloads/.secret"):
            action = DesktopAction(action="create_folder", target=target)
            with self.assertRaises(ValueError):
                self.executor.preview_files(action)
        (self.downloads / "unsafe").symlink_to(
            self.home / "Documents", target_is_directory=True
        )
        action = DesktopAction(action="create_folder", target="Downloads/unsafe/folder")
        with self.assertRaises(OSError):
            self.executor.preview_files(action)
        self.assertFalse((self.home / "Documents/folder").exists())

    def test_search_downloads(self, _system):
        (self.downloads / "Java Interview Fundamentals - 48 Questions.pdf").write_text(
            "abc"
        )
        flow, result = self.ask(
            "Find documents Java Interview Fundamentals 48 Questions"
        )
        self.assertIn("__interrupt__", result)
        self.assertIn(
            "Downloads/Java Interview Fundamentals - 48 Questions.pdf",
            flow.decide(True)["reply"],
        )

    def test_no_location_does_not_move(self, _system):
        action = parse_command("Create a folder Java")
        self.assertIsNotNone(action)
        _flow, result = self.ask("Create a folder Java")
        self.assertNotIn("__interrupt__", result)
        self.assertIn("Allowed folders", result["reply"])

    def test_intellij_fallback(self, _system):
        import subprocess

        with patch("desktop.subprocess.run") as run:
            run.side_effect = [subprocess.CalledProcessError(1, ["open"]), None]
            action = parse_command("Open IntelliJ editor")
            self.assertIn("IntelliJ IDEA CE", self.executor.execute(action))
            self.assertEqual(run.call_count, 2)

    def test_inferred_move_review_and_no_repeat_model_call(self, _system):
        original = self.downloads / "java.pdf"
        original.write_text("notes")
        model = Mock()
        model.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"role":"desktop","action":"move_files","text":"Downloads -> Documents/Java | .pdf"}'
                    )
                )
            ]
        )
        assistant = Assistant(client=model, executor=self.executor)
        result = assistant.run(
            {
                "prompt": "Please organize my Java PDFs into a folder under Documents",
                "items": {},
                "history": [],
            }
        )
        self.assertIn("java.pdf", result["__interrupt__"][0].value["title"])
        self.assertTrue(original.exists())
        self.assertIn("Moved 1 of 1", assistant.decide(True)["reply"])
        model.chat.completions.create.assert_called_once()

    def test_added_file_rejected_after_preview(self, _system):
        (self.downloads / "first.txt").write_text("first")
        flow, result = self.ask("Move all files from Downloads to Downloads/Archive")
        self.assertIn("__interrupt__", result)
        (self.downloads / "new.txt").write_text("new")
        self.assertIn("changed", flow.decide(True)["reply"].lower())
        self.assertTrue((self.downloads / "first.txt").exists())
        self.assertTrue((self.downloads / "new.txt").exists())
        self.assertFalse((self.downloads / "Archive").exists())
