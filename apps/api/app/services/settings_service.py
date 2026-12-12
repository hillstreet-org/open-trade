"""Per-user simulation and risk settings.

The Settings page is not decoration: every value here is read by the paper
trading engine before it prices a fill or accepts an order. The defaults are
seeded into the ``settings`` table on first read, so the page is populated on
first load instead of showing empty inputs.

Scope is deliberately narrow. These values change how a *simulated* order is
priced and gated. They cannot enable live trading, and nothing here is read by
any code path that could reach an exchange.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings as app_settings
from ..models import Setting

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Field:
    """One editable setting, with the bounds the API enforces."""

    key: str
    label: str
    kind: str  # "text" | "number" | "int"
    default: Any
    minimum: float | None = None
    maximum: float | None = None
    unit: str = ""
    help: str = ""


# Order matters: the Settings page renders in this order.
FIELDS: tuple[Field, ...] = (
    Field("display_currency", "Display currency", "text", "PHP", help="PHP or USDT"),
    Field("fee_taker_bps", "Taker fee (bps)", "number", 10.0, 0, 500, "bps"),
    Field("slippage_base_bps", "Base slippage (bps)", "number", 2.0, 0, 500, "bps"),
    Field("risk_max_position_pct", "Max position (% equity)", "number", 40.0, 1, 100, "%"),
    Field("risk_max_daily_loss_pct", "Max daily loss (%)", "number", 10.0, 0.1, 100, "%"),
    Field("risk_max_drawdown_pct", "Max drawdown (%)", "number", 25.0, 0.1, 100, "%"),
    Field("risk_max_open_positions", "Max open positions", "int", 3, 1, 50, ""),
    Field(
        "auto_trade_band_pct",
        "Buy-low / sell-high band (%)",
        "number",
        1.0,
        0.1,
        20,
        "%",
        help="How far from the recent mean counts as low or high",
    ),
    Field(
        "auto_trade_lookback",
        "Strategy lookback (candles)",
        "int",
        48,
        10,
        200,
        "1h",
        help="Number of 1h candles the mean is taken over",
    ),
)

BY_KEY = {f.key: f for f in FIELDS}

# Non-editable preferences that still need a default row.
EXTRA_DEFAULTS: dict[str, Any] = {
    "theme": "dark",
    "notifications_email": False,
    "notifications_agent": True,
    "notifications_risk": True,
    "confirm_orders": True,
    "auto_trade_enabled": False,
    "auto_trade_interval_seconds": 900,
    # BTC and ETH run first; SOL is configured but idle until switched on.
    "auto_trade_symbols": (
        "BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,LINKUSDT,AVAXUSDT,LTCUSDT,DOTUSDT"
    ),
    "auto_trade_active_symbols": "BTCUSDT,ETHUSDT",
    "auto_trade_all_in": True,
    "auto_trade_lookback": 48,
    "auto_trade_band_pct": 1.0,
}

DEFAULTS: dict[str, Any] = {f.key: f.default for f in FIELDS} | EXTRA_DEFAULTS


class SettingError(ValueError):
    """A value the caller supplied is outside the allowed range."""


def coerce(field: Field, raw: Any) -> Any:
    """Validate and normalise one value. Raises ``SettingError``."""
    if field.kind == "text":
        value = str(raw).strip()
        if field.key == "display_currency":
            value = value.upper()
            if value not in {"PHP", "USDT"}:
                raise SettingError("display currency must be PHP or USDT")
        if not value:
            raise SettingError(f"{field.label} cannot be blank")
        return value

    try:
        number = Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SettingError(f"{field.label} must be a number") from exc
    if number != number or number.is_infinite():  # NaN / inf
        raise SettingError(f"{field.label} must be a finite number")
    if field.minimum is not None and number < Decimal(str(field.minimum)):
        raise SettingError(f"{field.label} must be at least {field.minimum}")
    if field.maximum is not None and number > Decimal(str(field.maximum)):
        raise SettingError(f"{field.label} must be at most {field.maximum}")

    if field.kind == "int":
        if number != number.to_integral_value():
            raise SettingError(f"{field.label} must be a whole number")
        return int(number)
    return float(number)


def seed(db: Session, user_id: str) -> None:
    """Insert any missing default rows for this user. Idempotent."""
    existing = {
        row.key
        for row in db.scalars(select(Setting).where(Setting.user_id == user_id))
    }
    missing = [k for k in DEFAULTS if k not in existing]
    for key in missing:
        db.add(Setting(user_id=user_id, key=key, value=DEFAULTS[key]))
    if missing:
        db.flush()
        logger.info("seeded %d default settings for user %s", len(missing), user_id)


def all_for(db: Session, user_id: str) -> dict[str, Any]:
    """Every setting for a user, defaults filled in and seeded."""
    seed(db, user_id)
    rows = {r.key: r.value for r in db.scalars(select(Setting).where(Setting.user_id == user_id))}
    return {**DEFAULTS, **rows}


def get(db: Session, user_id: str, key: str) -> Any:
    return all_for(db, user_id).get(key, DEFAULTS.get(key))


def set_value(db: Session, user_id: str, key: str, raw: Any) -> Any:
    """Validate and persist one setting. Returns the stored value."""
    field = BY_KEY.get(key)
    value = coerce(field, raw) if field else raw

    row = db.scalar(select(Setting).where(Setting.user_id == user_id, Setting.key == key))
    if row is None:
        row = Setting(user_id=user_id, key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.flush()

    # Turning automated paper trading on must also enable the agent that drives
    # it, otherwise the switch would silently do nothing (the cycle refuses to
    # run when the agent is disabled). Turning it off leaves the agent alone.
    if key == "auto_trade_enabled" and value is True:
        _enable_agent(db, user_id)

    return value


def _enable_agent(db: Session, user_id: str) -> None:
    """Ensure an enabled AgentConfig row exists for this user."""
    from ..models import AgentConfig

    cfg = db.scalar(select(AgentConfig).where(AgentConfig.user_id == user_id))
    if cfg is None:
        db.add(AgentConfig(user_id=user_id, enabled=True))
    elif not cfg.enabled:
        cfg.enabled = True
    db.flush()


@dataclass(frozen=True, slots=True)
class SimParams:
    """The subset the engine and risk gate actually consume."""

    display_currency: str
    fee_taker_bps: Decimal
    slippage_base_bps: Decimal
    max_position_pct: Decimal
    max_daily_loss_pct: Decimal
    max_drawdown_pct: Decimal
    max_open_positions: int

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> SimParams:
        def dec(key: str, fallback: float) -> Decimal:
            try:
                return Decimal(str(values.get(key, fallback)))
            except (InvalidOperation, TypeError, ValueError):
                return Decimal(str(fallback))

        try:
            max_open = int(values.get("risk_max_open_positions", 3))
        except (TypeError, ValueError):
            max_open = 3
        return cls(
            display_currency=str(values.get("display_currency", "PHP")),
            fee_taker_bps=dec("fee_taker_bps", app_settings.fee_taker_bps),
            slippage_base_bps=dec("slippage_base_bps", app_settings.slippage_base_bps),
            max_position_pct=dec("risk_max_position_pct", app_settings.risk_max_position_pct),
            max_daily_loss_pct=dec(
                "risk_max_daily_loss_pct", app_settings.risk_max_daily_loss_pct
            ),
            max_drawdown_pct=dec("risk_max_drawdown_pct", app_settings.risk_max_drawdown_pct),
            max_open_positions=max_open,
        )


def params_for(db: Session, user_id: str) -> SimParams:
    """Resolve the effective simulation parameters for a user."""
    return SimParams.from_values(all_for(db, user_id))
