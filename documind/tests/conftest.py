"""Use a disposable database before any application module is imported."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


def pytest_configure(config):
    temp = TemporaryDirectory(prefix="documind-tests-")
    config.add_cleanup(temp.cleanup)
    env = pytest.MonkeyPatch()
    config.add_cleanup(env.undo)
    env.setenv("DOCUMIND_DB_PATH", str(Path(temp.name) / "test.db"))
    env.setenv("ANONYMIZED_TELEMETRY", "False")
