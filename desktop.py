"""Allowlisted desktop actions. No arbitrary shell or generated AppleScript."""

import os
import platform
import re
import subprocess
import unicodedata
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlencode, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from file_actions import FileManager

APPS = {
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "finder": "Finder",
    "calculator": "Calculator",
    "notes": "Notes",
    "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "intellij": "IntelliJ IDEA",
    "intellij idea": "IntelliJ IDEA",
    "intellij editor": "IntelliJ IDEA",
    "intellij idea editor": "IntelliJ IDEA",
    "pycharm": "PyCharm",
    "calendar": "Calendar",
}
MEDIA_PROVIDERS = {
    "youtube": "youtube",
    "youtube music": "youtube_music",
    "spotify": "spotify",
    "apple music": "apple_music",
    "vimeo": "vimeo",
}
Action = Literal[
    "open_app",
    "open_website",
    "website_search",
    "youtube_search",
    "media_search",
    "set_volume",
    "find_documents",
    "create_project",
    "create_folder",
    "move_files",
    "delete_files",
    "clarify",
]


class DesktopAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Action
    target: str = Field(max_length=500)
    source: str = Field(default="", max_length=500)
    suffix: str = Field(default="", max_length=15)


def parse_command(prompt: str) -> DesktopAction | None:
    """Recognize explicit actions without sending them to a cloud model."""
    text = prompt.strip().rstrip(".")
    if match := re.fullmatch(
        r"delete (?:the )?file (.+?) from (.+)", text, re.IGNORECASE
    ):
        filename, source = match.groups()
        return DesktopAction(
            action="delete_files", target=filename.strip().strip('"\''), source=source
        )
    if match := re.fullmatch(
        r"delete (?:all )?(?:([a-z0-9]+) )?files from (.+)",
        text,
        re.IGNORECASE,
    ):
        filetype, source = match.groups()
        return DesktopAction(
            action="delete_files",
            target="*",
            source=source,
            suffix=f".{filetype}" if filetype else "",
        )
    if match := re.fullmatch(
        r"create (?:a )?folder(?: named| called)? (.+?) in (.+?) and move all (?:([a-z0-9]+) )?files (?:into|to) it",
        text,
        re.IGNORECASE,
    ):
        name, source, filetype = match.groups()
        if "/" in name or name in {"", ".", ".."}:
            return None
        return DesktopAction(
            action="move_files",
            source=source,
            target=f"{source}/{name}",
            suffix=f".{filetype}" if filetype else "",
        )
    if match := re.fullmatch(
        r"move (?:all )?(?:([a-z0-9]+) )?files from (.+?) (?:to|into) (.+)",
        text,
        re.IGNORECASE,
    ):
        filetype, source, dest = match.groups()
        return DesktopAction(
            action="move_files",
            source=source,
            target=dest,
            suffix=f".{filetype}" if filetype else "",
        )
    if match := re.fullmatch(
        r"create (?:a )?folder(?: named| called)? (.+?) in (.+)", text, re.IGNORECASE
    ):
        name, parent = match.groups()
        return DesktopAction(action="create_folder", target=f"{parent}/{name}")
    if match := re.fullmatch(
        r"(?:create|make) (?:a )?folder(?: named| called)? (.+)", text, re.IGNORECASE
    ):
        return DesktopAction(action="create_folder", target=match[1])
    if match := re.fullmatch(
        r"(?:open|launch|start)\s+(?:my\s+)?(.+)", text, re.IGNORECASE
    ):
        target = match[1].strip()
        if target.casefold() in APPS:
            return DesktopAction(action="open_app", target=target.casefold())
        if target.casefold() == "youtube":
            return DesktopAction(
                action="open_website", target="https://www.youtube.com"
            )
        if target.casefold() == "google":
            return DesktopAction(action="open_website", target="https://www.google.com")
        if target.startswith(("https://", "http://")):
            return DesktopAction(action="open_website", target=target)
        if re.fullmatch(
            r"(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d{1,5})?(?:/[^\s]*)?",
            target,
            re.IGNORECASE,
        ):
            return DesktopAction(action="open_website", target=f"https://{target}")
    if match := re.fullmatch(r"play\s+(https?://\S+)", text, re.IGNORECASE):
        return DesktopAction(action="open_website", target=match[1])
    media_search = re.fullmatch(
        r"(?:search|find|play)\s+(.+?)\s+(?:on|in)\s+(youtube music|youtube|spotify|apple music|vimeo)",
        text,
        re.IGNORECASE,
    )
    if media_search:
        query, provider = media_search.groups()
        provider_key = MEDIA_PROVIDERS[provider.casefold()]
        if provider_key == "youtube":
            return DesktopAction(action="youtube_search", target=query.strip())
        return DesktopAction(
            action="media_search", target=query.strip(), source=provider_key
        )
    media_search = re.fullmatch(
        r"(?:search|find)\s+(youtube music|spotify|apple music|vimeo)\s+for\s+(.+)",
        text,
        re.IGNORECASE,
    )
    if media_search:
        provider, query = media_search.groups()
        return DesktopAction(
            action="media_search",
            target=query.strip(),
            source=MEDIA_PROVIDERS[provider.casefold()],
        )
    site_search = re.fullmatch(
        r"(?:search|find)\s+(.+?)\s+(?:on|in)\s+(https?://\S+|(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s]*)?)",
        text,
        re.IGNORECASE,
    )
    if site_search:
        query, website = site_search.groups()
        if not website.startswith(("http://", "https://")):
            website = f"https://{website}"
        return DesktopAction(
            action="website_search", target=query.strip(), source=website
        )
    search = re.fullmatch(
        r"(?:search (?:on )?youtube for|search youtube|find (?:on )?youtube|"
        r"open youtube and (?:play|search for|find)|play on youtube|play)\s+(.+)",
        text,
        re.IGNORECASE,
    )
    if search:
        return DesktopAction(action="youtube_search", target=search[1].strip())
    if match := re.fullmatch(
        r"(?:set|change) (?:the )?volume (?:to )?(\d{1,3})\s*%?", text, re.IGNORECASE
    ):
        return DesktopAction(action="set_volume", target=match[1])
    if match := re.fullmatch(
        r"(?:find|search for) (?:my )?(?:documents?|files?)\s*(.*)", text, re.IGNORECASE
    ):
        return DesktopAction(action="find_documents", target=match[1].strip())
    if match := re.fullmatch(
        r"create (?:a )?(?:python )?project(?: named| called)?\s+(.+)",
        text,
        re.IGNORECASE,
    ):
        return DesktopAction(action="create_project", target=match[1].strip())
    return None


def validate(action: DesktopAction) -> str | None:
    kind, target = action.action, action.target
    if not target.strip() and kind != "find_documents":
        return "Please provide a target."
    if kind == "open_app" and target.casefold() not in APPS:
        return "That application is not on the allowed list."
    if kind == "open_website":
        try:
            url = urlsplit(target)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username
                or url.password
                or any(c.isspace() for c in target)
            ):
                return "Please provide a valid HTTP or HTTPS website URL."
        except ValueError:
            return "Please provide a valid website URL."
    if kind == "website_search":
        try:
            url = urlsplit(action.source)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username
                or url.password
                or any(c.isspace() for c in action.source)
            ):
                return "Please provide a valid HTTP or HTTPS website URL to search."
        except ValueError:
            return "Please provide a valid website URL to search."
    if kind == "media_search" and action.source not in set(MEDIA_PROVIDERS.values()):
        return "Choose a supported media provider: YouTube Music, Spotify, Apple Music or Vimeo."
    if kind == "set_volume" and (
        not target.isascii() or not target.isdecimal() or not 0 <= int(target) <= 100
    ):
        return "Volume must be between 0 and 100."
    if kind == "create_project" and not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", target
    ):
        return "Project names must use letters, numbers, hyphens or underscores."
    return None


class DesktopExecutor:
    def __init__(self, enabled: bool = False, home: Path | None = None):
        self.enabled = enabled
        self.home = home or Path.home()
        self.files = FileManager(self.home)

    @property
    def available(self):
        return self.enabled and platform.system() == "Darwin"

    @staticmethod
    def _run(*args: str):
        subprocess.run(args, check=True, capture_output=True, timeout=20)

    def preview_files(self, action: DesktopAction):
        if not self.available:
            raise ValueError("Desktop controls disabled.")
        return self.files.preview(action)

    def execute_files(self, plan, action: DesktopAction):
        if not self.available:
            return "Desktop controls disabled. Nothing changed."
        return self.files.execute(plan, action)

    def _open_app(self, name):
        if name != "IntelliJ IDEA":
            self._run("/usr/bin/open", "-a", name)
            return f"Requested macOS to open {name}."
        for candidate in (
            "IntelliJ IDEA",
            "IntelliJ IDEA CE",
            "IntelliJ IDEA Community Edition",
            "IntelliJ IDEA Ultimate",
        ):
            try:
                self._run("/usr/bin/open", "-a", candidate)
                return f"Requested macOS to open {candidate}."
            except subprocess.CalledProcessError:
                continue
        for root in (
            Path("/Applications"),
            self.home / "Applications",
            self.home / "Applications/JetBrains Toolbox",
        ):
            if root.is_dir():
                for candidate in sorted(root.glob("IntelliJ IDEA*.app")):
                    if candidate.is_dir() and not candidate.is_symlink():
                        try:
                            self._run("/usr/bin/open", "-a", str(candidate))
                            return f"Requested macOS to open {candidate.name}."
                        except subprocess.CalledProcessError:
                            continue
        return "IntelliJ IDEA was not found or could not open. Check Finder → Applications or the JetBrains Toolbox installation."

    def execute(self, action: DesktopAction) -> str:
        if not self.available:
            return (
                "Desktop actions are disabled. Run Chitti locally on your Mac "
                "with CHITTI_ENABLE_DESKTOP=1; cloud apps cannot control your Mac directly."
            )
        if error := validate(action):
            return error
        kind, target = action.action, action.target
        try:
            if kind == "open_app":
                name = APPS[target.casefold()]
                return self._open_app(name)
            if kind == "open_website":
                self._run("/usr/bin/open", target)
                return f"Requested your browser to open {target}."
            if kind == "website_search":
                host = urlsplit(action.source).hostname
                search_url = "https://www.google.com/search?" + urlencode(
                    {"q": f"site:{host} {target}"}
                )
                self._run("/usr/bin/open", search_url)
                return (
                    f"Opened web search results for '{target}' limited to {host}. "
                    "This searches publicly indexed pages; it cannot access private, account-only, or live in-site results."
                )
            if kind == "youtube_search":
                url = "https://www.youtube.com/results?" + urlencode(
                    {"search_query": target}
                )
                self._run("/usr/bin/open", url)
                return f"Opened YouTube search for {target}. Select a result to play in your browser."
            if kind == "media_search":
                urls = {
                    "youtube_music": "https://music.youtube.com/search?q="
                    + quote(target, safe=""),
                    "spotify": "https://open.spotify.com/search/"
                    + quote(target, safe=""),
                    "apple_music": "https://music.apple.com/us/search?"
                    + urlencode({"term": target}),
                    "vimeo": "https://vimeo.com/search?" + urlencode({"q": target}),
                }
                url = urls[action.source]
                self._run("/usr/bin/open", url)
                provider = action.source.replace("_", " ").title()
                return f"Opened {provider} search for {target}. Select a result to play in your browser or app."
            if kind == "set_volume":
                self._run(
                    "/usr/bin/osascript",
                    "-e",
                    f"set volume output volume {int(target)}",
                )
                return f"System volume set to {int(target)}%."
            if kind == "find_documents":

                def normalize(text):
                    return " ".join(
                        unicodedata.normalize("NFKC", text)
                        .casefold()
                        .replace("_", " ")
                        .replace("-", " ")
                        .split()
                    )

                matches, searched, inaccessible = [], [], []
                for name in ("Documents", "Downloads", "Desktop"):
                    root = self.home / name
                    if root.is_symlink() or not root.is_dir():
                        inaccessible.append(name)
                        continue
                    searched.append(name)
                    for folder, dirs, files in os.walk(
                        root,
                        followlinks=False,
                        onerror=lambda exc: inaccessible.append(str(exc.filename)),
                    ):
                        dirs[:] = [d for d in dirs if not d.startswith(".")]
                        for filename in files:
                            path = Path(folder) / filename
                            if (
                                not filename.startswith(".")
                                and not path.is_symlink()
                                and normalize(target) in normalize(filename)
                            ):
                                matches.append(str(path.relative_to(self.home)))
                                if len(matches) == 20:
                                    break
                        if len(matches) == 20:
                            break
                    if len(matches) == 20:
                        break
                summary = "Searched: " + (", ".join(searched) or "none available")
                if inaccessible:
                    summary += f" (some locations inaccessible: {len(inaccessible)})"
                return summary + (
                    "\nMatches (up to 20):\n" + "\n".join(matches)
                    if matches
                    else "\nNo matching documents."
                )
            if kind in {"create_folder", "move_files"}:
                return "A file action requires a preview and explicit approval."
            if kind == "create_project":
                root = self.home / "ChittiProjects"
                if root.is_symlink():
                    return "Project location is a symlink; action refused."
                root.mkdir(exist_ok=True)
                project = root / target
                project.mkdir()  # Never overwrite an existing path.
                (project / "README.md").write_text(f"# {target}\n", encoding="utf-8")
                (project / "main.py").write_text(
                    'print("Hello from Chitti")\n', encoding="utf-8"
                )
                return f"Created Python project: {project}"
            return target
        except (OSError, subprocess.SubprocessError) as exc:
            return f"Desktop action could not be completed ({type(exc).__name__}). Check macOS permissions, installation or existing files."
