#!/usr/bin/env python3
"""
setup_autonomous.py — AI Autonomous Gateway Setup orchestrator (TEMPLATE ONLY).

Reads providers.json and writes all config files:
  - credential_store.template.json -> ~/.open-connect/credentials.json
  - claude_settings.template.json -> ~/.claude/settings.json
  - librechat.env.template -> .env.librechat (next to docker-compose.yml)
  - router_fallback.json -> ./router_fallback.json (already static)

Makes NO network calls. Writes NO real secrets. All values are YOUR_...
placeholders that you must replace locally before use.

Requires: Python 3 only (std-lib).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
HOME = Path.home()

CONFIG_FILES = [
    ("credential_store.template.json", HOME / ".open-connect" / "credentials.json"),
    ("claude_settings.template.json", HOME / ".claude" / "settings.json"),
    ("librechat.env.template", SKILL_DIR / ".env.librechat"),
]


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(1)


def load_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        fail(f"Missing required file: {path}")
    except json.JSONDecodeError as exc:
        fail(f"Invalid JSON in {path}: {exc}")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def copy_template(src: Path, dst: Path) -> None:
    ensure_parent(dst)
    shutil.copy2(src, dst)
    print(f"OK   wrote {dst}")


def write_router_fallback() -> None:
    src = SKILL_DIR / "router_fallback.json"
    dst = SKILL_DIR / "router_fallback.json"
    if not src.exists():
        fail(f"Missing router_fallback.json at {src}")
    print(f"OK   router_fallback.json already present at {dst}")


def print_checklist(providers: dict) -> None:
    print("\n" + "=" * 60)
    print("SETUP FILES GENERATED — MANUAL CHECKLIST REMAINS")
    print("=" * 60)
    print("\n1. Fill placeholders")
    print("   Open providers.json and replace every YOUR_... value")
    print("   with your own credentials. Do NOT commit real secrets.")
    print("\n2. Install credential store")
    print(f"   cp {CONFIG_FILES[0][1]} {CONFIG_FILES[0][1]}")
    print("   (already written by this script to ~/.open-connect/credentials.json)")
    print("\n3. Install Claude Code settings")
    print(f"   cp {CONFIG_FILES[1][1]} {CONFIG_FILES[1][1]}")
    print("   (already written by this script to ~/.claude/settings.json)")
    print("\n4. Install LibreChat env")
    print(f"   cp {CONFIG_FILES[2][1]} <your-librechat-dir>/.env.librechat")
    print("   Then: docker compose up -d  (requires Docker)")
    print("\n5. OAuth / Google login (manual, cannot be automated here)")
    print("   - OpenRouter: https://openrouter.ai/keys  (sign in with Google)")
    print("   - Tencent:    thcli auth login  (browser OAuth with kairocasino8@gmail.com)")
    print("   - TheRouter:  https://dashboard.therouter.ai/routing")
    print("   - TeamRouter: https://teamorouter.com/models")
    print("\n6. Verify")
    print("   - claude --version   then /status inside a project")
    print("   - Open http://localhost:3080  (LibreChat, after Docker start)")
    print("\n7. SECURITY — rotate exposed keys")
    print("   Any API key you pasted into this chat is now exposed.")
    print("   Revoke and regenerate every one before production use.")
    print("\n" + "=" * 60)


def main() -> int:
    providers = load_json(SKILL_DIR / "providers.json")
    provider_ids = [p["id"] for p in providers.get("providers", [])]
    print(f"Loaded {len(provider_ids)} provider(s) from providers.json")

    for src_name, dst_path in CONFIG_FILES:
        src = SKILL_DIR / src_name
        if not src.exists():
            fail(f"Missing template: {src}")
        copy_template(src, dst_path)

    write_router_fallback()
    print_checklist(providers)
    print("\nDone. Fill placeholders, then follow the checklist above.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
