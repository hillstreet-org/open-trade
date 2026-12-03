"""``/health/ready`` must signal not-ready with a non-2xx status.

A readiness probe is consumed by its **status code**, not by the JSON body:
Railway, Kubernetes, load balancers and the deploy scripts all treat any 2xx as
"ready". The endpoint used to return ``200`` with ``{"status": "not_ready"}``
when the database probe failed, so every status-code-based probe saw a broken
instance as ready and kept routing traffic to it.

These tests pin the contract: ready -> 200, not ready -> 503.
"""

from __future__ import annotations

from sqlalchemy.exc import OperationalError


def _break_db(monkeypatch):
    """Make every ``db.execute`` raise, as a dead database would."""
    from sqlalchemy.orm import Session

    def _boom(self, *args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(Session, "execute", _boom)


def test_ready_returns_200_when_database_is_up(client):
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready"


def test_ready_returns_503_when_database_is_down(client, monkeypatch):
    _break_db(monkeypatch)
    r = client.get("/api/v1/health/ready")
    # The defect: this used to be 200 with {"status": "not_ready"}.
    assert r.status_code == 503, (
        f"readiness returned {r.status_code} while the database was down; "
        "a status-code probe would treat this instance as ready"
    )
    assert r.json()["status"] == "not_ready"
