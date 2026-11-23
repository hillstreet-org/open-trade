    agent_queue: dict[str, Any]
    uptime_seconds: float
    # Required, not defaulted: a default here would let the handler omit the
    # field and still emit "paper", so the config-drift gate in
    # .github/workflows/maintenance.yml (which asserts trading_mode == "paper")
    # could never fail. The handler must state the mode from real config.
    trading_mode: str
