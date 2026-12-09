"""Guards a Python child process of a test. The only file in its folder.

The guard plugin puts this folder first on `PYTHONPATH` and names its report file in
`NETWORK_GUARD_REPORT`, so Python imports this at start-up in every child that
inherits the test's environment. It loads the guard by its file path, because the
child may not be able to import `tests`.
"""

import importlib.util
import os
import sys
from pathlib import Path


def _install() -> None:
    report = os.environ.get("NETWORK_GUARD_REPORT")
    if not report:
        return
    path = Path(__file__).parents[1] / "__init__.py"
    spec = importlib.util.spec_from_file_location("_network_guard_child", path)
    if spec is None or spec.loader is None:
        return
    guard = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = guard
    spec.loader.exec_module(guard)
    guard.install(Path(report))


_install()
