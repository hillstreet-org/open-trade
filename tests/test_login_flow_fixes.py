"""Login-flow defects found while fixing the sign-in path.

Two things were wrong, and both made the login page look broken with no reason
given:

1. **OAuth redirect URI.** The API mints the provider authorize URL with
   ``OPEN_TRADE_OAUTH_REDIRECT_URI``. Left at its ``http://localhost:3000/login``
   default in a deployed environment, Google answers ``redirect_uri_mismatch``
   and the user is bounced back to a page that said nothing. The boot check now
   refuses to start in that state, and the page surfaces a provider error.

2. **MFA challenge header.** ``X-MFA-Challenge`` carries the short-lived token
   that lets a not-yet-enrolled account finish enrollment during sign-in. It was
   missing from the CORS allow-list, so the browser blocked the request and
   enrollment could never complete from the login page.
"""

from __future__ import annotations

from app.config import Settings


def _prod(**overrides) -> Settings:
    base = {
        "environment": "production",
        "debug": False,
        "jwt_secret": "x" * 48,
        "cors_origins": ["https://dashboard.example.com"],
        "secrets_key": "y" * 48,
    }
    base.update(overrides)
    return Settings(**base)


def test_localhost_redirect_uri_blocks_a_production_boot():
    problems = _prod(
        oauth_google_client_id="client-123",
        oauth_redirect_uri="http://localhost:3000/login",
    ).validate_for_runtime()

    assert any("OAUTH_REDIRECT_URI" in p for p in problems), problems


def test_public_redirect_uri_is_accepted():
    problems = _prod(
        oauth_google_client_id="client-123",
        oauth_redirect_uri="https://dashboard.example.com/login",
    ).validate_for_runtime()

    assert not any("OAUTH_REDIRECT_URI" in p for p in problems), problems


def test_no_google_client_means_no_redirect_complaint():
    """OAuth simply is not offered; that is not a misconfiguration."""
    problems = _prod(oauth_redirect_uri="http://localhost:3000/login").validate_for_runtime()
    assert not any("OAUTH_REDIRECT_URI" in p for p in problems), problems


def test_mfa_challenge_header_is_allowed_by_cors():
    """The browser must be allowed to send the enrollment challenge token."""
    import inspect

    from app import main

    source = inspect.getsource(main)
    assert "X-MFA-Challenge" in source
    # And it must be in the allow_headers list, not merely mentioned.
    start = source.index("allow_headers=")
    assert "X-MFA-Challenge" in source[start : start + 200]


def test_trading_mode_header_replaced_the_simulated_flag():
    """The old flag must not be *set* anywhere; the mode header must be."""
    import ast
    import inspect

    from app import main

    tree = ast.parse(inspect.getsource(main))
    # Strip docstrings: the middleware's own comment explains what it replaced,
    # and that history is worth keeping.
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                if isinstance(body[0].value.value, str):
                    node.body = body[1:] or [ast.Pass()]

    code = ast.unparse(tree)
    assert "X-Open-Trade-Trading-Mode" in code
    assert "X-Open-Trade-Simulated" not in code
