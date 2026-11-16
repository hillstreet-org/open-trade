# Integrations — Open Trade

**Status:** ⛔ **NOT INTEGRATED.** No connector was created and no scheduled job was
registered. This document records what was checked, what is blocked, and the rule that
govers any future integration.

---

## 1. Governing rule

> Integrate **only where the endpoint and the permission scope are verified**.
> Never create a connector or a scheduled job that duplicates one that already exists.

Both halves were honoured: nothing was created, so **no duplicate connector and no
duplicate scheduled job exists**.

## 2. Open Connect

| Check | Result |
|---|---|
| Authorization | ❌ **expired or revoked** |
| Error returned | *"The authorization for MCP server 'open-connect' has expired or was revoked. Ask the user to reconnect it under Settings > Connectors."* |
| Action taken | **None** — the tool was not retried, per the error's own instruction |
| Connectors created | **0** |
| Scheduled jobs created | **0** |

**Blocker:** the Open Connect connector must be reconnected by the user under
**Settings → Connectors** before any endpoint or permission can be verified. Until then,
no Open Connect integration can be claimed.

## 3. Composio

| Check | Result |
|---|---|
| Composio-backed toolkits connected | ✅ GitHub, Gmail, Notion, Linear, Sentry, Supabase, Google Sheets, Google Super |
| Used in this task | ✅ **GitHub only** — repository inspection and file commits |
| Open Trade–specific connector created | ❌ none |
| Duplicate connector created | ❌ none |

The Composio GitHub toolkit was used for the work in
[`DEPLOYMENT_VERIFICATION.md`](DEPLOYMENT_VERIFICATION.md) §3. No other toolkit was
touched, because no other toolkit's endpoint or scope was needed or verified for this
task.

## 4. Scheduled jobs

| Check | Result |
|---|---|
| Triggers registered | **0** |
| Duplicates | **0** |
| Reason | The scheduler is an **in-process** component of the application (`APScheduler`, `OPEN_TRADE_SCHEDULER_ENABLED`), not a platform-level scheduled trigger. Registering a platform trigger would duplicate it. |

**Deliberate decision:** the application's own scheduler owns recurring work. A
platform-level scheduled trigger would be a **duplicate scheduled job** and was
therefore not created. If a platform trigger is ever wanted (e.g. an external health
probe), it must be checked against the in-process scheduler first.

## 5. What would be needed to integrate

| Integration | Prerequisite | Verification required before use |
|---|---|---|
| Open Connect | User reconnects under Settings → Connectors | Confirm the endpoint responds and the granted scope covers the intended call |
| Composio (any new toolkit) | Toolkit connected to the account | `discover_user_mcp_servers` → confirm exact tool names and scopes |
| Railway | API token or MCP server added | Confirm project/service list is readable before creating anything |
| Sentry | `SENTRY_DSN` set on the API and worker | Confirm events actually arrive |

## 6. Anti-duplication checklist (apply before any future integration)

1. List existing connectors (`list_connections` / `get_credential_profiles`).
2. List existing scheduled triggers (`get_scheduled_triggers`).
3. Confirm the application's in-process scheduler does not already own the job.
4. Confirm the endpoint responds and the scope covers the call.
5. Only then create — and record the connector id and job id.

---

**DISCLAIMER:** As an AI Agent, I cannot provide legally protected, personalized
investment advice. This analysis is for informational purposes only and does not
constitute investment advice or recommendations. Consult a licensed financial advisor
before making investment decisions.
