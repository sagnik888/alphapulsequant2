"""Run tests in a disposable copy without workspace credentials or saved state."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MARKER = "_ALPHAPULSE_TEST_WORKSPACE"
SKIP_DIRS = {".git", ".venv", ".pytest_cache", ".benchmarks", "__pycache__", "output", "cache", "node_modules"}
PRIVATE_FILES = {
    ".env", "broker_secrets.env", "upstox_secrets.env", "angel_session.json", "upstox_session.json",
    "operations_settings.json", "angel_lockout.json", "operator_token.txt",
}


def in_test_workspace():
    return os.environ.get(MARKER) == str(ROOT)


def _ignore(directory, names):
    return {
        name for name in names
        if name.lower() in SKIP_DIRS | PRIVATE_FILES
        or Path(directory, name).is_symlink()
        or name.lower().endswith((".sqlite3-wal", ".sqlite3-shm", ".pyc"))
    }


def _translate(arg, source_cwd, copy):
    path, sep, test = arg.partition("::")
    if path.startswith("-"):
        return arg
    resolved = (source_cwd / path).resolve()
    if not resolved.exists() or not resolved.is_relative_to(ROOT):
        return arg
    return str(copy / resolved.relative_to(ROOT)) + sep + test


def run(args=(), source_cwd=None):
    source_cwd = Path(source_cwd or ROOT).resolve()
    with tempfile.TemporaryDirectory(prefix="alphapulse-pytest-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "workspace"
        shutil.copytree(ROOT, copy, ignore=_ignore)
        env = {key: val for key, val in os.environ.items() if not key.upper().startswith(
            ("ALPHAPULSE_", "UPSTOX_", "ANGEL_", "ANGELONE_", "MACRO_BROKER_")
        ) and key.upper() not in {"PYTHONPATH", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"}}
        env.update({MARKER: str(copy), "PYTHONUTF8": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"})
        arguments = [_translate(arg, source_cwd, copy) for arg in args]
        print("AlphaPulse tests use a temporary workspace.", flush=True)
        return subprocess.run([sys.executable, "-m", "pytest", *arguments], cwd=copy, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:] or ["-q", "tests", "--disable-warnings"]))
