"""Local-only, non-overwriting file operations with an exact approval snapshot."""

import os
import stat
from contextlib import contextmanager
from pathlib import Path

ROOTS = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads"}
MAX_FILES = 200


def identity(info):
    return [info.st_dev, info.st_ino]


def fingerprint(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode]


class FileManager:
    def __init__(self, home: Path):
        self.home = home

    def relative(self, value: str, *, root_allowed=True):
        """Accept Downloads/file or ~/Downloads/file (or absolute home path)."""
        value = value.strip().strip('"').strip("'")
        if not value or len(value) > 500 or not value.isprintable():
            raise ValueError("Provide a local path, for example Downloads/Java.")
        path = Path(value)
        if value.startswith("~/"):
            path = Path(value[2:])
        elif path.is_absolute():
            try:
                path = path.relative_to(self.home)
            except ValueError as exc:
                raise ValueError("Use a location inside your home folder.") from exc
        parts = path.parts
        if not parts or parts[0].casefold() not in ROOTS:
            raise ValueError("Allowed folders: Downloads, Documents and Desktop.")
        if any(
            p in {"..", "."} or p.startswith(".") or not p.isprintable() for p in parts
        ):
            raise ValueError("Hidden paths and parent traversal are not allowed.")
        if not root_allowed and len(parts) < 2:
            raise ValueError("Choose a subfolder, for example Downloads/Java.")
        return Path(ROOTS[parts[0].casefold()], *parts[1:])

    @contextmanager
    def open_dir(self, relative: Path):
        # Walk directory descriptors without following symlinks.
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(self.home, flags)
        try:
            for part in relative.parts:
                next_fd = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            yield fd
        finally:
            os.close(fd)

    @staticmethod
    def lookup(fd, name):
        try:
            return os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None

    def preview(self, action):
        """Create an immutable, serializable plan; never modifies the filesystem."""
        kind = action.action
        if kind == "delete_files":
            source = self.relative(action.source)
            selector = action.target
            suffix = action.suffix.casefold()
            if suffix and (
                not suffix.startswith(".")
                or not suffix[1:].isalnum()
                or len(suffix) > 15
            ):
                raise ValueError("Use a simple extension such as .pdf.")
            if selector != "*" and (
                not selector
                or selector in {".", ".."}
                or "/" in selector
                or "\\" in selector
                or selector.startswith(".")
                or not selector.isprintable()
            ):
                raise ValueError("Choose a visible file name in the selected folder.")
            matches = []
            skipped = 0
            with self.open_dir(source) as srcfd:
                source_id = identity(os.fstat(srcfd))
                for name in sorted(os.listdir(srcfd), key=str.casefold):
                    if name.startswith(".") or not name.isprintable():
                        skipped += 1
                        continue
                    if selector != "*" and name != selector:
                        continue
                    info = self.lookup(srcfd, name)
                    if not info or not stat.S_ISREG(info.st_mode):
                        skipped += 1
                        continue
                    if suffix and not name.casefold().endswith(suffix):
                        continue
                    matches.append({"name": name, "fingerprint": fingerprint(info)})
                    if len(matches) > MAX_FILES:
                        raise ValueError(
                            f"More than {MAX_FILES} files match. Use a narrower selection."
                        )
            if not matches:
                raise ValueError("No matching regular files to delete.")
            return {
                "action": kind,
                "target": str(source),
                "source": str(source),
                "selector": selector,
                "suffix": suffix,
                "parent_id": None,
                "destination_id": None,
                "source_id": source_id,
                "files": matches,
                "skipped": skipped,
            }

        dest = self.relative(action.target, root_allowed=False)
        with self.open_dir(dest.parent) as parentfd:
            parent_id = identity(os.fstat(parentfd))
            existing = self.lookup(parentfd, dest.name)
            if existing and not stat.S_ISDIR(existing.st_mode):
                raise ValueError(
                    "Destination is not a real directory (or it is a symlink)."
                )
            destination_id = identity(existing) if existing else None
        if kind == "create_folder":
            if existing:
                raise ValueError("That folder already exists. No changes needed.")
            return {
                "action": kind,
                "target": str(dest),
                "source": "",
                "suffix": "",
                "parent_id": parent_id,
                "destination_id": None,
                "source_id": None,
                "files": [],
                "skipped": 0,
            }

        source = self.relative(action.source)
        suffix = action.suffix.casefold()
        if suffix and (
            not suffix.startswith(".") or not suffix[1:].isalnum() or len(suffix) > 15
        ):
            raise ValueError("Use a simple extension such as .pdf.")
        if source == dest:
            raise ValueError("Source and destination must be different.")
        matches = []
        skipped = 0
        with self.open_dir(source) as srcfd:
            source_id = identity(os.fstat(srcfd))
            if destination_id == source_id:
                raise ValueError("Source and destination refer to the same folder.")
            for name in sorted(os.listdir(srcfd), key=str.casefold):
                if name.startswith(".") or not name.isprintable():
                    skipped += 1
                    continue
                info = self.lookup(srcfd, name)
                if not info or not stat.S_ISREG(info.st_mode):
                    skipped += 1
                    continue
                if suffix and not name.casefold().endswith(suffix):
                    continue
                matches.append({"name": name, "fingerprint": fingerprint(info)})
                if len(matches) > MAX_FILES:
                    raise ValueError(
                        f"More than {MAX_FILES} files match. Use a narrower folder or extension."
                    )
        if not matches:
            raise ValueError("No matching regular files to move.")
        if destination_id:
            with self.open_dir(dest) as dstfd:
                for entry in matches:
                    if self.lookup(dstfd, entry["name"]):
                        raise ValueError(
                            f"Destination already contains {entry['name']!r}. No files will be overwritten."
                        )
        return {
            "action": kind,
            "target": str(dest),
            "source": str(source),
            "suffix": suffix,
            "parent_id": parent_id,
            "destination_id": destination_id,
            "source_id": source_id,
            "files": matches,
            "skipped": skipped,
        }

    @staticmethod
    def describe(plan):
        dest = "~/" + plan["target"]
        if plan["action"] == "create_folder":
            return f"Create folder: {dest}\nNo files will be moved."
        files = plan["files"]
        if plan["action"] == "delete_files":
            return (
                f"Permanently delete {len(files)} file(s)\nFrom: ~/{plan['source']}\n"
                "This cannot be undone. No folders, hidden files or links will be deleted.\n\n"
                + "\n".join(f"• {entry['name']}" for entry in files)
            )
        status = (
            "Create destination folder"
            if plan["destination_id"] is None
            else "Use existing destination folder"
        )
        return (
            f"Move {len(files)} file(s)\nFrom: ~/{plan['source']}\nTo: {dest}\n"
            f"{status}. No overwrite; no subfolders or hidden files.\n"
            f"Skipped hidden items, directories or links: {plan['skipped']}\n\n"
            + "\n".join(f"• {e['name']}" for e in files)
        )

    def execute(self, plan, action):
        """Re-check the approved snapshot, then perform same-filesystem moves."""
        try:
            if self.preview(action) != plan:
                return "Contents changed since the preview. Nothing was changed. Send the command again to review a fresh list."
        except (ValueError, OSError):
            return "Folder state changed or became inaccessible. Nothing was changed. Review a fresh list."
        if plan["action"] == "delete_files":
            deleted = []
            errors = []
            try:
                with self.open_dir(Path(plan["source"])) as srcfd:
                    if identity(os.fstat(srcfd)) != plan["source_id"]:
                        return "Source folder changed. Nothing was deleted. Review again."
                    for entry in plan["files"]:
                        info = self.lookup(srcfd, entry["name"])
                        if (
                            not info
                            or not stat.S_ISREG(info.st_mode)
                            or fingerprint(info) != entry["fingerprint"]
                        ):
                            return "A selected file changed. Nothing was deleted. Review again."
                    for entry in plan["files"]:
                        name = entry["name"]
                        try:
                            info = self.lookup(srcfd, name)
                            if (
                                not info
                                or not stat.S_ISREG(info.st_mode)
                                or fingerprint(info) != entry["fingerprint"]
                            ):
                                errors.append(f"{name}: changed; not deleted")
                                continue
                            os.unlink(name, dir_fd=srcfd)
                            deleted.append(name)
                        except OSError as exc:
                            errors.append(f"{name}: {type(exc).__name__}")
            except OSError as exc:
                errors.append(
                    f"Operation stopped: {type(exc).__name__}. Check folder permissions."
                )
            parts = [
                f"Deleted {len(deleted)} of {len(plan['files'])} approved file(s) from ~/"
                f"{plan['source']}. This deletion is permanent."
            ]
            if errors:
                parts.append("Not completed:\n" + "\n".join(errors))
            return "\n".join(parts)

        dest = Path(plan["target"])
        created = False
        moved = []
        errors = []
        try:
            with self.open_dir(dest.parent) as parentfd:
                if identity(os.fstat(parentfd)) != plan["parent_id"]:
                    return "Destination parent changed. No action taken."
                if plan["destination_id"] is None:
                    os.mkdir(dest.name, dir_fd=parentfd)
                    created = True
                if plan["action"] == "create_folder":
                    return f"Created folder: ~/{dest}"
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                dstfd = os.open(dest.name, flags, dir_fd=parentfd)
                try:
                    dest_id = identity(os.fstat(dstfd))
                    if plan["destination_id"] and dest_id != plan["destination_id"]:
                        return "Destination changed. No files moved."
                    with self.open_dir(Path(plan["source"])) as srcfd:
                        if identity(os.fstat(srcfd)) != plan["source_id"]:
                            return "Source changed. No files moved."
                        # Preflight every file before the first move.
                        for entry in plan["files"]:
                            name = entry["name"]
                            source_info = self.lookup(srcfd, name)
                            if (
                                not source_info
                                or fingerprint(source_info) != entry["fingerprint"]
                            ):
                                return "Source changed. No files moved. Review again."
                            if self.lookup(dstfd, name):
                                return (
                                    "A destination file already exists. No files moved."
                                )
                            if source_info.st_dev != os.fstat(dstfd).st_dev:
                                return "Cross-volume moves are not supported. No files moved."
                        for entry in plan["files"]:
                            name = entry["name"]
                            try:
                                source_info = self.lookup(srcfd, name)
                                if (
                                    not source_info
                                    or fingerprint(source_info) != entry["fingerprint"]
                                ):
                                    errors.append(f"{name}: source changed")
                                    continue
                                # Hard link is exclusive: fails if target already exists.
                                os.link(
                                    name,
                                    name,
                                    src_dir_fd=srcfd,
                                    dst_dir_fd=dstfd,
                                    follow_symlinks=False,
                                )
                                src_after = self.lookup(srcfd, name)
                                dst_after = self.lookup(dstfd, name)
                                if (
                                    not src_after
                                    or not dst_after
                                    or fingerprint(src_after) != entry["fingerprint"]
                                    or fingerprint(dst_after) != entry["fingerprint"]
                                ):
                                    errors.append(
                                        f"{name}: changed during move; retained available copies"
                                    )
                                    continue
                                os.unlink(name, dir_fd=srcfd)
                                moved.append(name)
                            except (OSError, NotImplementedError) as exc:
                                errors.append(
                                    f"{name}: {type(exc).__name__} (source preserved if unlink failed)"
                                )
                finally:
                    os.close(dstfd)
        except OSError as exc:
            errors.append(
                f"Operation stopped: {type(exc).__name__}. Check folder permissions."
            )
        parts = [
            f"Moved {len(moved)} of {len(plan['files'])} approved files to ~/{dest}."
        ]
        if created:
            parts.append("Destination folder created.")
        if errors:
            parts.append("Not completed:\n" + "\n".join(errors))
        if moved:
            parts.append("Moved:\n" + "\n".join(moved))
        return "\n".join(parts)
