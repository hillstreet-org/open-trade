"""Regression tests for the RLS backfill migration (e2b8c4d1f607).

Nine tables in ``open_trade`` carried a ``user_id`` but were created without
row-level security, while the other 39 tenant tables were protected. These
tests pin the fix so a future table cannot be added without a policy, and so
the migration cannot quietly become destructive or break a non-InsForge
database.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "database/migrations/versions/e2b8c4d1f607_rls_tenant_tables.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("rls_mig", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_covers_every_tenant_table_that_was_missing_rls():
    mod = _load()
    assert set(mod.TENANT_TABLES) == {
        "agent_improvement_findings",
        "agent_knowledge_documents",
        "agent_memory_entries",
        "agent_skills",
        "agent_tool_invocations",
        "agent_tool_registry",
        "auto_invest_executions",
        "auto_invest_plans",
        "earn_snapshots",
    }
    assert len(mod.TENANT_TABLES) == 9


def test_oauth_callback_table_is_excluded():
    """The OAuth callback runs before a session exists, so it must stay out.

    A ``current_user_id()`` policy on ``oauth_authorization_requests`` would
    make every authorization-code redemption fail.
    """
    mod = _load()
    assert "oauth_authorization_requests" not in mod.TENANT_TABLES
    assert "alembic_version" not in mod.TENANT_TABLES


def test_policies_match_the_pattern_used_by_the_rest_of_the_schema():
    mod = _load()
    assert "current_user_id()" in mod.OWNER_PREDICATE
    assert "is_admin()" in mod.OWNER_PREDICATE
    assert "user_id" in mod.OWNER_PREDICATE
    # INSERT must not grant the admin bypass: a row is written as its owner.
    assert "is_admin()" not in mod.INSERT_PREDICATE


def test_migration_is_guarded_so_a_bare_database_still_migrates():
    """RLS must be skipped where the InsForge auth helpers do not exist.

    The gate5 tests run ``alembic upgrade head`` against SQLite, which has no
    ``ALTER TABLE ... ENABLE ROW LEVEL SECURITY``. Without this guard the whole
    chain fails and every migration test breaks.
    """
    mod = _load()
    src = MIGRATION.read_text()
    assert "_rls_supported" in src
    assert "to_regprocedure('auth.jwt()')" in src
    assert 'bind.dialect.name != "postgresql"' in src
    # Both directions must bail out early.
    assert src.count("if not _rls_supported():") == 2
    assert callable(mod._rls_supported)


def test_migration_is_non_destructive():
    src = MIGRATION.read_text()
    upgrade = src.split("def upgrade()")[1].split("def downgrade()")[0]
    for forbidden in ("drop_table", "drop_column", "alter_column", "TRUNCATE"):
        assert forbidden not in upgrade
    assert "ENABLE ROW LEVEL SECURITY" in upgrade
    assert "FORCE ROW LEVEL SECURITY" in upgrade


def test_downgrade_reverses_the_upgrade():
    """Every table enabled in upgrade must be disabled in downgrade."""
    mod = _load()
    src = MIGRATION.read_text()
    downgrade = src.split("def downgrade()")[1]
    assert "DISABLE ROW LEVEL SECURITY" in downgrade
    assert "NO FORCE ROW LEVEL SECURITY" in downgrade
    # The downgrade iterates the same tuple, so re-adding a table cannot
    # silently leave it enabled on a rollback.
    assert "TENANT_TABLES" in downgrade
    assert mod.down_revision == "d1a4f7c2b930"
