"""Open Trade simulation engine.

Everything here is SIMULATED. No order produced by this package reaches a real
venue, and no balance it reports is real money.

Public surface:
    SimulationEngine  - order intake, fills, ledger, persistence
    Portfolio         - cash + positions + mark-to-market
    FeeModel / SlippageModel - explicit, configurable cost simulation
    Backtester        - deterministic historical replay
    PerformanceAnalyzer - returns, drawdown, Sharpe, win rate
    FXConverter       - PHP/USDT with timestamps
"""

from .money import D, ZERO, q2, q8, pct
from .models import (
    Side,
    OrderType,
    OrderStatus,
    Order,
    Fill,
    Position,
    LedgerEntry,
    LedgerEntryType,
    PortfolioSnapshot,
    EquityPoint,
    TradeRecord,
)
from .fees import FeeModel, SlippageModel, CostBreakdown
from .portfolio import Portfolio
from .ledger import Ledger
from .engine import SimulationEngine, SimulationError, InsufficientFunds, InsufficientPosition
from .backtest import (
    Backtester,
    BacktestConfig,
    BacktestResult,
    Bar,
    Signal,
    buy_and_hold,
    momentum,
    sma_crossover,
)
from .performance import PerformanceAnalyzer, PerformanceMetrics
from .fx import (
    FXConverter,
    FXQuote,
    FXProvider,
    FXRate,
    LiveFXProvider,
    StaticFXProvider,
)
from .persistence import JsonSnapshotStore, JournalStore, RestartSafeStore

__all__ = [
    "D", "ZERO", "q2", "q8", "pct",
    "Side", "OrderType", "OrderStatus", "Order", "Fill", "Position",
    "LedgerEntry", "LedgerEntryType", "PortfolioSnapshot", "EquityPoint", "TradeRecord",
    "FeeModel", "SlippageModel", "CostBreakdown",
    "Portfolio", "Ledger",
    "SimulationEngine", "SimulationError", "InsufficientFunds", "InsufficientPosition",
    "Backtester", "BacktestConfig", "BacktestResult",
    "Bar", "Signal", "buy_and_hold", "momentum", "sma_crossover",
    "PerformanceAnalyzer", "PerformanceMetrics",
    "FXConverter", "FXRate", "FXQuote", "StaticFXProvider", "FXProvider", "LiveFXProvider",
    "JsonSnapshotStore", "JournalStore", "RestartSafeStore",
]

__version__ = "0.1.0"
