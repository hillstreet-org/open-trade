"""Every outcome we write must fit the column we write it into.

``audit_logs.outcome`` was ``varchar(16)`` while the login path wrote
``"mfa_enrollment_required"`` (23 characters). The insert raised
``StringDataRightTruncation`` inside ``record_audit``, so every sign-in to an
account with ``mfa_required`` set returned a bare HTTP 500 -- and the audit row
that would have explained it could not be written, because that insert was the
thing that failed.

No test caught it because nothing compared the *values* the code writes against
the *width* of the column they land in. These tests do exactly that, for both
audit tables.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app.models import AuditLog, LoginActivity

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOTS = ("apps", "packages", "agents")

# Matches the literals the code passes as an outcome, in either quote style.
_OUTCOME_KWARG = re.compile(r"""outcome\s*=\s*["']([^"']+)["']""")


def _iter_python_files():
    for root in SOURCE_ROOTS:
        base = REPO_ROOT / root
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            yield path


def _written_outcomes() -> dict[str, set[str]]:
    """Map every outcome literal to the files that write it."""
    found: dict[str, set[str]] = {}
    for path in _iter_python_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):  # pragma: no cover - defensive
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "outcome":
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    found.setdefault(node.value.value, set()).add(
                        str(path.relative_to(REPO_ROOT))
                    )
        # Also catch the plain-text form (e.g. inside a helper default).
        text = path.read_text(encoding="utf-8")
        for match in _OUTCOME_KWARG.finditer(text):
            found.setdefault(match.group(1), set()).add(str(path.relative_to(REPO_ROOT)))
    return found


def _column_length(model) -> int:
    return model.__table__.c.outcome.type.length


def test_outcome_literals_were_actually_found():
    """Guard the premise: a refactor must not make the scan pass vacuously."""
    outcomes = _written_outcomes()
    assert "success" in outcomes, "the outcome scan found no known value"
    assert len(outcomes) >= 5, f"only found {sorted(outcomes)}"


def test_mfa_enrollment_required_is_still_written():
    """The value that caused the outage must still be exercised."""
    assert "mfa_enrollment_required" in _written_outcomes()


@pytest.mark.parametrize("model", [AuditLog, LoginActivity], ids=["audit_logs", "login_activity"])
def test_every_written_outcome_fits_its_column(model):
    """The core assertion: no literal may exceed the column width.

    On the old ``varchar(16)`` this fails and names the offender, which is what
    the suite should have said the first time.
    """
    width = _column_length(model)
    assert width, f"{model.__tablename__}.outcome has no length bound"

    too_long = {
        value: sorted(files)
        for value, files in _written_outcomes().items()
        if len(value) > width
    }
    assert not too_long, (
        f"these outcome values exceed {model.__tablename__}.outcome "
        f"({width} chars) and would raise StringDataRightTruncation at "
        f"runtime: {too_long}"
    )


def test_mfa_enrollment_required_specifically_fits():
    """Pin the exact value from the incident, independent of the general scan."""
    assert len("mfa_enrollment_required") <= _column_length(AuditLog)


def test_neither_table_is_narrower_than_the_longest_outcome():
    """Both tables must fit every value, whatever their widths happen to be.

    They are not required to be *equal* -- ``login_activity`` at 24 comfortably
    holds the longest literal. What matters is that neither can overflow.
    """
    longest = max(len(v) for v in _written_outcomes())
    for model in (AuditLog, LoginActivity):
        assert _column_length(model) >= longest, (
            f"{model.__tablename__}.outcome is {_column_length(model)} chars "
            f"but the longest written outcome is {longest}"
        )
