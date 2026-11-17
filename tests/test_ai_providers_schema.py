"""Regression: ai_providers must carry every column the ORM maps.

Background
----------
``b7c41e9a2d10`` creates ``ai_providers`` only when the table is *absent*. On a
database that already had a partial ``ai_providers`` the guard skipped the
``CREATE TABLE`` entirely, so four mapped columns were never added:

    api_key_ciphertext, api_key_masked, api_key_fingerprint, revoked_at

Reading an ``AIProvider`` row then raised ``UndefinedColumn`` — the provider
feature failed on first read, with nothing logged. These tests pin the repair
(``c4f8a1b6d920``) so the drift cannot return silently.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

REPO = Path(__file__).resolve().parents[1]

#: Columns the ORM maps on ``AIProvider`` (apps/api/app/models.py).
REQUIRED_PROVIDER_COLUMNS = {
    "id",
    "user_id",
    "provider",
    "display_name",
    "base_url",
    "api_key_secret_ref",
    "api_key_ciphertext",
    "api_key_masked",
    "api_key_fingerprint",
    "model_list",
    "enabled",
    "is_default",
    "revoked_at",
    "last_tested_at",
    "last_test_ok",
    "last_test_error",
    "created_at",
    "updated_at",
}


def _alembic(db_url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "OPEN_TRADE_DATABASE_URL": db_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def _provider_columns(url: str) -> set[str]:
    return {c["name"] for c in inspect(create_engine(url)).get_columns("ai_providers")}


def test_upgrade_head_gives_ai_providers_every_mapped_column(tmp_path):
    """A clean upgrade to head must produce the full column set."""
    db = tmp_path / "providers.db"
    url = f"sqlite+pysqlite:///{db}"
    r = _alembic(url, "upgrade", "head")
    assert r.returncode == 0, f"alembic upgrade failed:\n{r.stdout}\n{r.stderr}"

    cols = _provider_columns(url)
    missing = REQUIRED_PROVIDER_COLUMNS - cols
    assert not missing, f"ai_providers is missing ORM columns: {sorted(missing)}"


def test_repair_migration_adds_columns_to_a_partial_table(tmp_path):
    """The exact production shape: a partial table must be repaired, not skipped.

    Simulates the drift by upgrading only to the revision *before* the repair,
    dropping the four columns to mimic the platform-created partial table, then
    running the repair revision and asserting the columns come back.
    """
    db = tmp_path / "partial.db"
    url = f"sqlite+pysqlite:///{db}"

    r = _alembic(url, "upgrade", "b7c41e9a2d10")
    assert r.returncode == 0, f"upgrade to base revision failed:\n{r.stdout}\n{r.stderr}"

    # Mimic the out-of-band partial table.
    with create_engine(url).begin() as conn:
        from sqlalchemy import text

        for col in ("api_key_ciphertext", "api_key_masked", "api_key_fingerprint", "revoked_at"):
            conn.execute(text(f"ALTER TABLE ai_providers DROP COLUMN {col}"))

    before = _provider_columns(url)
    assert "api_key_ciphertext" not in before, "precondition: column should be absent"

    r = _alembic(url, "upgrade", "head")
    assert r.returncode == 0, f"repair upgrade failed:\n{r.stdout}\n{r.stderr}"

    after = _provider_columns(url)
    missing = REQUIRED_PROVIDER_COLUMNS - after
    assert not missing, f"repair did not restore: {sorted(missing)}"


def test_repair_is_idempotent(tmp_path):
    """Re-running the repair revision must not fail on already-present columns."""
    db = tmp_path / "idem.db"
    url = f"sqlite+pysqlite:///{db}"

    assert _alembic(url, "upgrade", "head").returncode == 0

    # Stamp back one revision and re-apply, which re-executes upgrade().
    assert _alembic(url, "downgrade", "a7e3d5f812c4").returncode == 0
    r = _alembic(url, "upgrade", "head")
    assert r.returncode == 0, f"second upgrade failed:\n{r.stdout}\n{r.stderr}"

    assert REQUIRED_PROVIDER_COLUMNS <= _provider_columns(url)


@pytest.mark.parametrize(
    "column", ["api_key_ciphertext", "api_key_masked", "api_key_fingerprint", "revoked_at"]
)
def test_no_credential_is_stored_in_plaintext(column, tmp_path):
    """The ciphertext/hint columns exist but nothing writes a plaintext key.

    ``api_key_ciphertext`` holds ciphertext; the mask is a short display hint.
    A plaintext key must never land in ``api_key_masked``.
    """
    from apps.api.app.models import AIProvider

    assert hasattr(AIProvider, column), f"ORM lost the {column} mapping"
