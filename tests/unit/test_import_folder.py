"""The import folder on the file system (research R12), with temporary folders."""

import errno
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agentic_investment_research.infrastructure.brokers.import_folder import (
    FileSystemImportFolder,
)
from agentic_investment_research.infrastructure.clock import FrozenClock

NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)
IMPORTS = "data/imports"
PROCESSED = "data/imports/processed"
FAILED = "data/imports/failed"


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(NOW)


def folder_in(root: Path, clock: FrozenClock) -> FileSystemImportFolder:
    return FileSystemImportFolder(root, IMPORTS, PROCESSED, FAILED, clock)


@pytest.fixture
def folder(tmp_path: Path, clock: FrozenClock) -> FileSystemImportFolder:
    created = folder_in(tmp_path, clock)
    created.prepare()
    return created


def put(path: Path, content: bytes = b"synthetic") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_missing_folders_are_created(tmp_path: Path, clock: FrozenClock) -> None:
    folder = folder_in(tmp_path, clock)

    assert folder.prepare() is True

    for name in (IMPORTS, PROCESSED, FAILED):
        assert (tmp_path / name).is_dir()
    assert folder.prepare() is False


def test_an_existing_import_folder_is_reported_as_present(
    tmp_path: Path, clock: FrozenClock
) -> None:
    (tmp_path / IMPORTS).mkdir(parents=True)

    assert folder_in(tmp_path, clock).prepare() is False
    assert (tmp_path / PROCESSED).is_dir()


def test_folders_outside_the_import_folder_are_created(
    tmp_path: Path, clock: FrozenClock
) -> None:
    folder = FileSystemImportFolder(tmp_path, "in", "done", "bad/files", clock)

    folder.prepare()

    for name in ("in", "done", "bad/files"):
        assert (tmp_path / name).is_dir()


def test_files_lists_only_visible_files_directly_in_the_folder_in_name_order(
    tmp_path: Path, folder: FileSystemImportFolder
) -> None:
    for name in ("b.csv", "a.txt", "C.csv", ".hidden.csv", ".gitkeep"):
        put(tmp_path / IMPORTS / name)
    put(tmp_path / IMPORTS / "nested" / "d.csv")
    put(tmp_path / PROCESSED / "e.csv")
    put(tmp_path / FAILED / "f.csv")

    assert folder.files() == sorted(["b.csv", "a.txt", "C.csv"])


def test_a_file_is_measured_and_read(
    tmp_path: Path, folder: FileSystemImportFolder
) -> None:
    path = put(tmp_path / IMPORTS / "a.csv", b"0123456789")
    modified = NOW - timedelta(days=3, seconds=0.5)
    os.utime(path, (modified.timestamp(), modified.timestamp()))

    assert folder.size("a.csv") == 10
    assert folder.prefix("a.csv", 4) == b"0123"
    assert folder.prefix("a.csv", 100) == b"0123456789"
    assert folder.read("a.csv") == b"0123456789"
    assert folder.modified("a.csv") == modified
    assert folder.modified("a.csv").tzinfo is UTC


@pytest.mark.parametrize("to", ["processed", "failed"])
def test_a_move_sets_the_modification_time_to_now(
    tmp_path: Path, folder: FileSystemImportFolder, to: str
) -> None:
    path = put(tmp_path / IMPORTS / "a.csv", b"content")
    old = (NOW - timedelta(days=400)).timestamp()
    os.utime(path, (old, old))

    moved = folder.move("a.csv", to)  # type: ignore[arg-type]

    target = tmp_path / {"processed": PROCESSED, "failed": FAILED}[to] / "a.csv"
    assert moved == "a.csv"
    assert not path.exists()
    assert target.read_bytes() == b"content"
    assert datetime.fromtimestamp(target.stat().st_mtime, UTC) == NOW


@pytest.mark.parametrize(
    ("name", "existing", "expected"),
    [
        ("a.csv", ["a.csv"], "a (1).csv"),
        ("a.csv", ["a.csv", "a (1).csv"], "a (2).csv"),
        ("export", ["export"], "export (1)"),
        ("a.b.csv", ["a.b.csv"], "a.b (1).csv"),
    ],
)
def test_a_name_clash_adds_a_number_and_overwrites_nothing(
    tmp_path: Path,
    folder: FileSystemImportFolder,
    name: str,
    existing: list[str],
    expected: str,
) -> None:
    for other in existing:
        put(tmp_path / PROCESSED / other, b"earlier")
    put(tmp_path / IMPORTS / name, b"later")

    assert folder.move(name, "processed") == expected

    assert (tmp_path / PROCESSED / expected).read_bytes() == b"later"
    for other in existing:
        assert (tmp_path / PROCESSED / other).read_bytes() == b"earlier"


def test_a_failed_file_is_not_given_the_name_of_an_existing_report(
    tmp_path: Path, folder: FileSystemImportFolder
) -> None:
    put(tmp_path / FAILED / "a.csv.error.txt", b"earlier report")
    put(tmp_path / IMPORTS / "a.csv")

    assert folder.move("a.csv", "failed") == "a (1).csv"
    assert (tmp_path / FAILED / "a.csv.error.txt").read_bytes() == b"earlier report"


def test_the_report_is_written_beside_the_failed_file(
    tmp_path: Path, folder: FileSystemImportFolder
) -> None:
    put(tmp_path / IMPORTS / "a.csv")
    moved = folder.move("a.csv", "failed")
    text = "Import failed: matched no enabled mapping\nBroker: æøå\n"

    place = folder.write_report(moved, text)

    report = tmp_path / FAILED / "a.csv.error.txt"
    assert place == f"{FAILED}/a.csv.error.txt"
    assert report.read_bytes() == text.encode("utf-8")
    assert datetime.fromtimestamp(report.stat().st_mtime, UTC) == NOW


def test_a_report_never_overwrites_a_file(
    tmp_path: Path, folder: FileSystemImportFolder
) -> None:
    put(tmp_path / FAILED / "a.csv.error.txt", b"earlier")

    with pytest.raises(FileExistsError):
        folder.write_report("a.csv", "Import failed\n")

    assert (tmp_path / FAILED / "a.csv.error.txt").read_bytes() == b"earlier"


# T018: retention

DAYS = 30


def aged(path: Path, age: timedelta) -> Path:
    put(path)
    stamp = (NOW - age).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_retention_deletes_only_files_older_than_the_limit(
    tmp_path: Path, folder: FileSystemImportFolder
) -> None:
    over = timedelta(days=DAYS, seconds=1)
    old = [
        aged(tmp_path / PROCESSED / "old.csv", over),
        aged(tmp_path / FAILED / "bad.csv", over),
        aged(tmp_path / FAILED / "bad.csv.error.txt", over),
        aged(tmp_path / PROCESSED / ".hidden-old.csv", over),
    ]
    kept = [
        aged(tmp_path / PROCESSED / "exactly.csv", timedelta(days=DAYS)),
        aged(tmp_path / FAILED / "under.csv", timedelta(days=DAYS, seconds=-1)),
        aged(tmp_path / IMPORTS / "waiting.csv", over),
        aged(tmp_path / PROCESSED / "kept" / "nested.csv", over),
        aged(tmp_path / FAILED / "kept" / "nested.csv", over),
    ]
    # The subfolders are old too, so only the check for files keeps them
    for subfolder in (tmp_path / PROCESSED / "kept", tmp_path / FAILED / "kept"):
        stamp = (NOW - over).timestamp()
        os.utime(subfolder, (stamp, stamp))

    result = folder.delete_old(NOW, DAYS)

    assert (result.deleted, result.not_deleted) == (len(old), 0)
    assert not any(path.exists() for path in old)
    assert all(path.exists() for path in kept)
    assert (tmp_path / PROCESSED / "kept").is_dir()
    assert (tmp_path / FAILED / "kept").is_dir()


def test_retention_with_nothing_to_delete(folder: FileSystemImportFolder) -> None:
    result = folder.delete_old(NOW, DAYS)

    assert (result.deleted, result.not_deleted) == (0, 0)


def test_a_file_that_cannot_be_deleted_is_counted_while_the_others_go(
    tmp_path: Path, folder: FileSystemImportFolder, monkeypatch: pytest.MonkeyPatch
) -> None:
    over = timedelta(days=DAYS + 1)
    stuck = aged(tmp_path / PROCESSED / "a-stuck.csv", over)
    others = [aged(tmp_path / PROCESSED / f"b-{n}.csv", over) for n in range(2)]
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path.name == stuck.name:
            raise PermissionError("synthetic")
        unlink(path, missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)

    result = folder.delete_old(NOW, DAYS)

    assert (result.deleted, result.not_deleted) == (2, 1)
    assert stuck.exists()
    assert not any(path.exists() for path in others)


def test_a_moved_file_starts_its_age_at_the_move(
    tmp_path: Path, folder: FileSystemImportFolder, clock: FrozenClock
) -> None:
    aged(tmp_path / IMPORTS / "a.csv", timedelta(days=400))
    folder.move("a.csv", "processed")
    clock.advance(timedelta(days=DAYS))

    assert folder.delete_old(clock.now(), DAYS).deleted == 0


# Review finding 5: a refused move leaves the file whole, where it was

MODULE = "agentic_investment_research.infrastructure.brokers.import_folder"


def test_a_refused_move_copies_nothing(
    tmp_path: Path, folder: FileSystemImportFolder, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = put(tmp_path / IMPORTS / "open.csv")

    def refuse(*_: object) -> None:
        raise PermissionError(errno.EACCES, "synthetic: open in another program")

    monkeypatch.setattr(f"{MODULE}.os.replace", refuse)

    with pytest.raises(OSError):
        folder.move("open.csv", "processed")

    assert source.exists()
    assert list((tmp_path / PROCESSED).iterdir()) == []


def cross_device(*_: object) -> None:
    raise OSError(errno.EXDEV, "synthetic: another drive")


def test_a_move_to_another_drive_copies_then_deletes(
    tmp_path: Path, folder: FileSystemImportFolder, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = put(tmp_path / IMPORTS / "a.csv")
    data = source.read_bytes()
    monkeypatch.setattr(f"{MODULE}.os.replace", cross_device)

    assert folder.move("a.csv", "processed") == "a.csv"

    assert not source.exists()
    assert (tmp_path / PROCESSED / "a.csv").read_bytes() == data


def test_a_copy_whose_original_cannot_be_deleted_is_removed(
    tmp_path: Path, folder: FileSystemImportFolder, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = put(tmp_path / IMPORTS / "open.csv")
    data = source.read_bytes()
    monkeypatch.setattr(f"{MODULE}.os.replace", cross_device)
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path == source:
            raise PermissionError(errno.EACCES, "synthetic: open in another program")
        unlink(path, missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)

    with pytest.raises(OSError):
        folder.move("open.csv", "failed")

    assert source.read_bytes() == data
    assert list((tmp_path / FAILED).iterdir()) == []


# Spec review finding 4: a move is done once the file is in place


def refuse_utime(*_: object, **__: object) -> None:
    raise PermissionError(errno.EPERM, "synthetic: times cannot be set")


@pytest.mark.parametrize("cross", [False, True], ids=["same drive", "other drive"])
def test_a_file_time_that_cannot_be_set_does_not_undo_the_move(
    tmp_path: Path,
    folder: FileSystemImportFolder,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    cross: bool,
) -> None:
    source = put(tmp_path / IMPORTS / "Plantedname.csv")
    if cross:
        monkeypatch.setattr(f"{MODULE}.os.replace", cross_device)
    monkeypatch.setattr(f"{MODULE}.os.utime", refuse_utime)

    with caplog.at_level(logging.DEBUG):
        moved = folder.move("Plantedname.csv", "failed")
        report = folder.write_report(moved, "Import failed: synthetic\n")

    assert moved == "Plantedname.csv"
    assert not source.exists()
    assert (tmp_path / FAILED / "Plantedname.csv").exists()
    assert report == f"{FAILED}/Plantedname.csv.error.txt"
    assert (tmp_path / report).read_text("utf-8") == "Import failed: synthetic\n"
    assert [r.getMessage() for r in caplog.records] == ["import_file_time_not_set"] * 2
    assert "Plantedname" not in repr([r.__dict__ for r in caplog.records])


def test_a_copy_that_fails_part_way_leaves_only_the_original(
    tmp_path: Path, folder: FileSystemImportFolder, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = put(tmp_path / IMPORTS / "big.csv", b"synthetic " * 1000)
    data = source.read_bytes()
    monkeypatch.setattr(f"{MODULE}.os.replace", cross_device)

    def copy_part(from_: Path, to: Path) -> None:
        Path(to).write_bytes(Path(from_).read_bytes()[:10])
        raise OSError(errno.ENOSPC, "synthetic: the drive is full")

    monkeypatch.setattr(f"{MODULE}.shutil.copyfile", copy_part)

    with pytest.raises(OSError):
        folder.move("big.csv", "processed")

    assert source.read_bytes() == data
    assert list((tmp_path / PROCESSED).iterdir()) == []


# Retention skips what this run moved, whatever its time (maintainer's decision)


def test_retention_keeps_files_moved_in_this_run_and_their_reports(
    tmp_path: Path, folder: FileSystemImportFolder
) -> None:
    over = timedelta(days=DAYS + 1)
    # Moved in this run, but their time could not be set: still old
    moved = aged(tmp_path / PROCESSED / "moved.csv", over)
    failed = aged(tmp_path / FAILED / "bad.csv", over)
    report = aged(tmp_path / FAILED / "bad.csv.error.txt", over)
    # From an earlier run
    earlier = [
        aged(tmp_path / PROCESSED / "earlier.csv", over),
        aged(tmp_path / FAILED / "earlier.csv", over),
        aged(tmp_path / FAILED / "earlier.csv.error.txt", over),
        # The same name in the other folder is another file
        aged(tmp_path / FAILED / "moved.csv", over),
    ]

    result = folder.delete_old(
        NOW, DAYS, moved=[("processed", "moved.csv"), ("failed", "bad.csv")]
    )

    assert (result.deleted, result.not_deleted) == (len(earlier), 0)
    assert all(path.exists() for path in (moved, failed, report))
    assert not any(path.exists() for path in earlier)
