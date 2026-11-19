"""Open Trade API package."""

from __future__ import annotations

import os
from pathlib import Path

_DEFAULT_VERSION = "0.1.0"


def _resolve_version() -> str:
    """Return the version this build actually is.

    The image build passes ``APP_VERSION`` (see .github/workflows/
    docker-publish.yml and release.yml). Before this, the package hard-coded
    ``0.1.0``, so a container running release ``1.1.0-sha.<sha>`` still
    reported ``0.1.0`` from ``/api/v1/health`` and the deployed build could not
    be identified from the health payload.

    Resolution order: ``APP_VERSION`` env var, then the repo ``VERSION`` file
    (present in a source checkout, not copied into the image), then the
    package default.
    """
    from_env = os.environ.get("APP_VERSION", "").strip()
    if from_env:
        return from_env

    version_file = Path(__file__).resolve().parents[3] / "VERSION"
    try:
        from_file = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        from_file = ""
    if from_file:
        return from_file

    return _DEFAULT_VERSION


__version__ = _resolve_version()
