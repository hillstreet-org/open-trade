# Personal / developer tokens and the MCP server registry.
#
# A token authenticates as the user who minted it. Its authority is the
# intersection of the account's role permissions and the token's own scopes, so
# a token can never exceed the account that created it.
#
# The scope catalogue below is what the UI offers. It deliberately has no
# live-trading, withdrawal, transfer or key-access entry - so even a full-admin
# token cannot place a live order or move funds.
SCOPES: list[dict] = [
    {
        "id": "admin",
        "label": "Full admin control (all in)",
        "description": (
            "Every permission this account's role holds, so the token can do "
            "anything the account can. Still bounded by the role, and still "
            "unable to reach live trading, withdrawals, transfers or keys."
        ),
        "full_access": True,
    },
    {"id": "market:read", "label": "Read market data", "description": "Prices, candles, exchange info."},
    {"id": "portfolio:read", "label": "Read portfolio", "description": "Simulated balances and positions."},
    {"id": "portfolio:write", "label": "Trade the virtual portfolio", "description": "Place simulated orders and reset the paper account."},
    {"id": "orders:write", "label": "Place simulated orders", "description": "Simulated fills only; no exchange is contacted."},
    {"id": "analytics:read", "label": "Read analytics", "description": "Performance, earnings, reconciliation."},
    {"id": "agent:read", "label": "Read agent runs", "description": "Run history, decisions and evidence."},
    {"id": "agent:write", "label": "Run the agent", "description": "Trigger a paper-trading cycle."},
    {"id": "agent:admin", "label": "Administer the agent layer", "description": "Providers, knowledge, skills and findings."},
    {"id": "risk:read", "label": "Read risk", "description": "Risk limits, exposure and kill switch state."},
    {"id": "risk:write", "label": "Change risk limits", "description": "Adjust the limits applied to future simulated orders."},
    {"id": "notifications:read", "label": "Read notifications", "description": "Alerts and summaries."},
    {"id": "notifications:write", "label": "Manage notifications", "description": "Mark read, change preferences."},
    {"id": "journal:read", "label": "Read the trade journal", "description": "Journal entries and notes."},
    {"id": "journal:write", "label": "Write the trade journal", "description": "Add and edit journal entries."},
    {"id": "strategy:read", "label": "Read strategies", "description": "Strategy definitions and versions."},
    {"id": "strategy:write", "label": "Edit strategies", "description": "Create and change strategy definitions."},
    {"id": "backtest:run", "label": "Run backtests", "description": "Backtest a strategy against historical data."},
    {"id": "integrations:read", "label": "Read integrations", "description": "MCP servers and token metadata."},
    {"id": "integrations:write", "label": "Manage integrations", "description": "Add MCP servers, mint and revoke tokens."},
    {"id": "settings:read", "label": "Read settings", "description": "Simulation and risk settings."},
    {"id": "settings:write", "label": "Change settings", "description": "Edit simulation and risk settings."},
    {"id": "audit:read", "label": "Read the audit log", "description": "The append-only audit trail and reconciliation."},
    {"id": "users:admin", "label": "Administer users", "description": "Invite users and manage accounts."},
    {"id": "profile:read", "label": "Read the profile", "description": "The account's own profile and sessions."},
    {"id": "profile:write", "label": "Edit the profile", "description": "Change the account's own profile and password."},
]
SCOPE_IDS = {s["id"] for s in SCOPES}
