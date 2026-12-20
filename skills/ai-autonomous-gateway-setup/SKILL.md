# AI Autonomous Gateway Setup (TEMPLATE ONLY)

## PURPOSE
One-script orchestrator that generates config files for a local AI gateway stack
(LibreChat, Claude Code, Open-Connect credential store, fallback/router rules).
Uses only Python std-lib. Makes NO network calls. Writes NO real secrets.

## SECURITY — READ BEFORE USE
- All `YOUR_...` values are **placeholders**. Replace them with your own keys
  locally. Never commit real tokens to git.
- You pasted several real API keys into this chat. They are now exposed.
  **Rotate every key you shared** before using it anywhere.
- This script does NOT scrape providers, NOT perform OAuth, NOT create accounts,
  NOT run Docker. Those steps are manual on your machine.

## FILES IN THIS SKILL
| File | Purpose |
|------|---------|
| `providers.json` | Provider registry with placeholder credentials |
| `credential_store.template.json` | Open-Connect credential store skeleton |
| `claude_settings.template.json` | Claude Code `settings.json` skeleton |
| `librechat.env.template` | LibreChat `.env` skeleton |
| `router_fallback.json` | Warm/fallback/retry/fixer routing rules |
| `setup_autonomous.py` | Orchestrator that writes all the above from `providers.json` |
| `requirements.txt` | Std-lib only |

## QUICK RUN (on your own machine, after filling placeholders)
```bash
cd skills/ai-autonomous-gateway-setup
python3 setup_autonomous.py
# Follow the printed checklist (OAuth, Docker, LibreChat, etc.)
```

## WHAT IS NOT AUTOMATED (manual on your machine)
- OAuth / Google account sign-in for any provider
- Docker Desktop/Engine startup (`docker compose up -d`)
- Token rotation and secret storage hygiene
- Committing real credentials to any repository
