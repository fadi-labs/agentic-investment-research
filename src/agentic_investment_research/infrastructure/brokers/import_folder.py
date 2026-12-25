"""The import folder on the file system (research R12).

Only files directly in the import folder are candidates; hidden files and folders are
skipped. A moved file never overwrites another: a clash adds ` (1)`, ` (2)` and so on
before the extension. A move sets the file's modification time to the clock's now,
which starts its retention age. Nothing here logs a name.
"""

import errno
import logging
import os
import shutil
from collections.abc import Collection
from datetime import UTC, datetime
from pathlib import Path

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.update.importing import (
    Destination,
    RetentionResult,
)
from agentic_investment_research.domain.portfolio.portfolio import is_expired

REPORT_SUFFIX = ".error.txt"

_logger = logging.getLogger(__name__)


class FileSystemImportFolder:
    """An `ImportFolder`. The folders are relative to `root`, as in the settings."""

    def __init__(
        self,
        root: Path,
        import_folder: str,
        processed_folder: str,
        failed_folder: str,
        clock: Clock,
    ) -> None:
        self._root = root
        self._shown = {
            "imports": import_folder.rstrip("/"),
            "processed": processed_folder.rstrip("/"),
            "failed": failed_folder.rstrip("/"),
        }
        self._clock = clock

    def _folder(self, which: str) -> Path:
        return self._root / self._shown[which]

    def _file(self, name: str) -> Path:
        return self._folder("imports") / name

    def prepare(self) -> bool:
        missing = not self._folder("imports").is_dir()
        for which in self._shown:
            self._folder(which).mkdir(parents=True, exist_ok=True)
        return missing

    def files(self) -> list[str]:
        return sorted(
            entry.name
            for entry in self._folder("imports").iterdir()
            if not entry.name.startswith(".") and entry.is_file()
        )

    def size(self, name: str) -> int:
        return self._file(name).stat().st_size

    def prefix(self, name: str, size: int) -> bytes:
        with self._file(name).open("rb") as file:
            return file.read(size)

    def read(self, name: str) -> bytes:
        return self._file(name).read_bytes()

    def modified(self, name: str) -> datetime:
        return datetime.fromtimestamp(self._file(name).stat().st_mtime, UTC)

    def move(self, name: str, to: Destination) -> str:
        folder = self._folder(to)
        moved = _free_name(folder, name, with_report=to == "failed")
        source, target = self._file(name), folder / moved
        try:
            os.replace(source, target)
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise  # such as a file open in another program: it stays whole
            self._copy_then_delete(source, target)
        self._touch(target)
        return moved

    @staticmethod
    def _copy_then_delete(source: Path, target: Path) -> None:
        """Move to another drive. If the original cannot go, nor does the copy, so
        that the file is never in two places."""
        try:
            shutil.copyfile(source, target)
        except OSError:
            target.unlink(missing_ok=True)  # a part copied is not the file
            raise
        try:
            source.unlink()
        except OSError:
            target.unlink(missing_ok=True)
            raise

    def write_report(self, moved: str, text: str) -> str:
        name = f"{moved}{REPORT_SUFFIX}"
        path = self._folder("failed") / name
        # "x": never replace a file
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
        self._touch(path)
        return f"{self._shown['failed']}/{name}"

    def delete_old(
        self,
        now: datetime,
        days: int,
        moved: Collection[tuple[Destination, str]] = (),
    ) -> RetentionResult:
        """Delete files directly in `processed/` and `failed/` older than `days`.

        Their age counts from the move, which set their modification time. Subfolders
        and the import folder itself are never touched, nor the files in `moved`
        and their reports, which this run put there.
        """
        kept = set(moved)
        kept |= {("failed", f"{n}{REPORT_SUFFIX}") for w, n in moved if w == "failed"}
        deleted = not_deleted = 0
        for which in ("processed", "failed"):
            for entry in sorted(self._folder(which).iterdir()):
                if (which, entry.name) in kept:
                    continue
                try:
                    if not entry.is_file():
                        continue
                    modified = datetime.fromtimestamp(entry.stat().st_mtime, UTC)
                    if not is_expired(modified, now, days):
                        continue
                    entry.unlink()
                except OSError:
                    not_deleted += 1
                else:
                    deleted += 1
        return RetentionResult(deleted, not_deleted)

    def _touch(self, path: Path) -> None:
        """Start the file's retention age now. The file is in place whatever happens:
        if the time cannot be set, retention counts from its old time instead."""
        now = self._clock.now().timestamp()
        try:
            os.utime(path, (now, now))
        except OSError:
            # The event only: never the name
            _logger.warning("import_file_time_not_set", extra={"outcome": "failed"})


def _free_name(folder: Path, name: str, *, with_report: bool) -> str:
    """The name, or the first numbered one that is free, with its report if needed."""
    stem, dot, extension = name.rpartition(".")
    if not stem:  # no extension, or a name that starts with "."
        stem, dot, extension = name, "", ""
    candidate, number = name, 0
    while (folder / candidate).exists() or (
        with_report and (folder / f"{candidate}{REPORT_SUFFIX}").exists()
    ):
        number += 1
        candidate = f"{stem} ({number}){dot}{extension}"
    return candidate
