"""The health payload must report the build's real version.

Regression: ``app.__version__`` was hard-coded to ``0.1.0`` while the image was
built with ``APP_VERSION=1.1.0-sha.<sha>``. ``/api/v1/health`` therefore
reported ``0.1.0`` for every release, so the deployed build could not be
identified from the health payload.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest


def _reload_app(monkeypatch: pytest.MonkeyPatch, app_version: str | None):
    """Import ``app`` fresh with a controlled ``APP_VERSION``."""
    if app_version is None:
        monkeypatch.delenv("APP_VERSION", raising=False)
    else:
        monkeypatch.setenv("APP_VERSION", app_version)
    sys.modules.pop("app", None)
    return importlib.import_module("app")


def test_version_comes_from_app_version_env(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _reload_app(monkeypatch, "1.1.0-sha.8a8816d")
    assert app.__version__ == "1.1.0-sha.8a8816d"


def test_version_falls_back_to_version_file(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _reload_app(monkeypatch, None)
    version_file = Path(app.__file__).resolve().parents[3] / "VERSION"
    if not version_file.is_file():
        pytest.skip("VERSION file is not present in this checkout")
    assert app.__version__ == version_file.read_text(encoding="utf-8").strip()


def test_version_never_reports_a_stale_hardcoded_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A build that declares its version must not report the package default."""
    app = _reload_app(monkeypatch, "9.9.9-test")
    assert app.__version__ != "0.1.0"
