"""Recording fixtures that sit in scenario folders (spec 012, research R15).

A replay client loads every file under its folder, sub-folders included, and refuses two
files with the same request. A scenario needs its own answer to a request that another
scenario answers differently, so each folder that holds files is loaded on its own.
"""

import shutil
from pathlib import Path


def groups(root: Path) -> list[Path]:
    """Every folder at or under `root` that directly holds files, root first."""
    return sorted(
        folder
        for folder in [root, *root.rglob("*")]
        if folder.is_dir() and any(each.is_file() for each in folder.iterdir())
    )


def direct_copy(folder: Path, destination: Path) -> Path:
    """A copy of the files that are directly in `folder`, which a client can load on
    its own. Returns the new folder."""
    target = destination / "_".join(folder.parts[-3:]).replace(":", "")
    target.mkdir(parents=True, exist_ok=True)
    for each in folder.iterdir():
        if each.is_file():
            shutil.copy(each, target / each.name)
    return target
