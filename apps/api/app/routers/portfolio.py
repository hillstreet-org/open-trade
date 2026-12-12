"""Portfolio, orders, fills, ledger."""

from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from open_trade_market_data import MarketDataUnavailable
from open_trade_simulation import OrderStatus, Side, SimulationEngine
from open_trade_simulation.money import D, q2, q8
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..db import get_db
from ..models import (
    Fill as FillRow,
    LedgerEntry as LedgerRow,
    Order as OrderRow,
    Position as PositionRow,
    TradingAccount,
)
from ..schemas import (
    CostPreviewOut,
    CostPreviewRequest,
    FillOut,
    LedgerEntryOut,
    MarketOrderAmount,
    OrderCreate,
    OrderOut,
    SwapCreate,
    PortfolioOut,
    PositionOut,
)
from ..security import client_ip, require_permission
from ..services import fx_converter, market_service
from ..services import settings_service
from ..services import trading as trading_svc
from ..services.risk import RiskEngine

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


def get_account(db: Session, user_id: str) -> TradingAccount:
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user_id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        raise HTTPException(status_code=404, detail="no active trading account")
    return account


async def current_prices(symbols: list[str]) -> dict[str, Decimal]:
    svc = market_service()
    prices: dict[str, Decimal] = {}
    for symbol in symbols:
        try:
            prices[symbol] = D(str(await svc.get_price(symbol)))
        except MarketDataUnavailable:
            continue
    return prices


@router.get("", response_model=PortfolioOut)
async def get_portfolio(
    user=Depends(require_permission("portfolio:read")), db: Session = Depends(get_db)
) -> PortfolioOut:
    account = get_account(db, user.id)
    engine = trading_svc.load_engine(account)
    positions = list(
        db.scalars(select(PositionRow).where(PositionRow.account_id == account.id))
    )
    prices = await current_prices([p.symbol for p in positions] or list(account.base_currency and []))
    snap = engine.snapshot(prices)
    fx = await fx_converter().rate()
    return PortfolioOut(
        account_id=account.id,
        name=account.name,
        base_currency=account.base_currency,
        display_currency=account.display_currency,
        cash=str(snap.cash),
        positions_value=str(snap.positions_value),
        equity=str(snap.equity),
        equity_php=str(q2(snap.equity * fx.php_per_usdt)),
        initial_capital=str(snap.initial_capital),
        initial_capital_php=str(account.initial_capital_php),
        realized_pnl=str(snap.realized_pnl),
        unrealized_pnl=str(snap.unrealized_pnl),
        fees_paid=str(snap.fees_paid),
        total_return_pct=str(snap.total_return_pct),
        fx_rate=str(fx.php_per_usdt),
        fx_observed_at=fx.observed_at,
        fx_is_live=fx.is_live,
        positions=[
            PositionOut(
                symbol=p.symbol,
                quantity=str(p.quantity),
                average_cost=str(p.average_cost),
                realized_pnl=str(p.realized_pnl),
                fees_paid=str(p.fees_paid),
                last_mark=str(prices.get(p.symbol, p.last_mark)),
                opened_at=p.opened_at,
            )
            for p in positions
            if p.quantity > 0
        ],
        as_of=datetime.now(timezone.utc),
    )


def _order_quantity(
    payload: MarketOrderAmount, engine: SimulationEngine, price: Decimal
) -> Decimal:
    if payload.quantity is not None:
        return payload.quantity
    assert payload.quote_budget is not None
    if payload.quote_budget > engine.portfolio.cash:
        raise HTTPException(status_code=422, detail="Insufficient simulated USDT balance")
    quantity = engine.max_affordable_quantity(
        symbol=payload.symbol, reference_price=price, budget=payload.quote_budget
    )
    preview = engine.cost_preview(
        symbol=payload.symbol, side=Side.BUY, quantity=quantity, reference_price=price
    )
    if quantity <= 0 or preview.notional <= 0 or preview.notional + preview.fee > payload.quote_budget:
        raise HTTPException(status_code=422, detail="USDT budget is too small")
    return quantity


@router.post("/orders", response_model=OrderOut, status_code=201)
async def create_order(
    payload: OrderCreate,
    request: Request,
    user=Depends(require_permission("orders:write")),
    db: Session = Depends(get_db),
) -> OrderOut:
    account = get_account(db, user.id)
    params = settings_service.params_for(db, user.id)

    try:
        price = D(str(await market_service().get_price(payload.symbol)))
    except MarketDataUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"no price for {payload.symbol}") from exc

    engine = trading_svc.load_engine(account, params)
    ref = D(payload.limit_price) if payload.order_type == "limit" and payload.limit_price else price
    quantity = _order_quantity(payload, engine, price)
    notional = q2(quantity * ref)
    open_positions = sum(1 for p in engine.portfolio.positions.values() if p.is_open)
    # The side and the position being traded are what let the gate tell a
    # risk-reducing sell from a risk-increasing buy. Without them a sell that
    # closed a position was refused for being "too large".
    held = engine.portfolio.position(payload.symbol)
    check = RiskEngine.from_params(params).pre_trade_check(
        equity=engine.snapshot({payload.symbol: price}).equity,
        order_notional=notional,
        open_positions=open_positions,
        side=payload.side,
        current_position_notional=q2(held.quantity * ref),
    )
    if not check.passed:
        record_audit(
            db, action="order.rejected", user_id=user.id, actor=user.email,
            resource_type="order", outcome="failure", ip_address=client_ip(request),
            detail={"symbol": payload.symbol, "reason": check.message},
        )
        raise HTTPException(status_code=422, detail=check.message)

    order = engine.submit_order(
        symbol=payload.symbol,
        side=Side(payload.side),
        quantity=quantity,
        order_type=payload.order_type,
        reference_price=price,
        limit_price=payload.limit_price,
        client_order_id=payload.client_order_id,
        strategy_id=payload.strategy_id,
    )
    engine.persist()
    row = trading_svc.persist_order(db, account, order)
    trading_svc.persist_new_fills(db, account, engine, row)
    trading_svc.reconcile(db, account, engine)
    record_audit(
        db, action="order.submit", user_id=user.id, actor=user.email,
        resource_type="order", resource_id=row.id, ip_address=client_ip(request),
        detail={
            "symbol": order.symbol, "side": order.side.value,
            "quantity": str(order.quantity), "status": order.status.value,
        },
    )
    db.flush()
    return OrderOut.model_validate(row)


@router.post("/swap", response_model=list[OrderOut], status_code=201)
async def create_paper_swap(
    payload: SwapCreate,
    request: Request,
    user=Depends(require_permission("orders:write")),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    """Atomically swap one simulated asset for another through USDT.

    Cross-coin swaps are two sequential legs in the paper engine. The complete
    route is first tried on a cloned engine; neither real leg is submitted
    unless both can fill. BTC↔USDT needs one leg, any other USDT pair needs
    one leg, and coin↔coin needs two legs routed through USDT. Paper only.
    """
    account = get_account(db, user.id)
    params = settings_service.params_for(db, user.id)
    engine = trading_svc.load_engine(account, params)

    from_asset = payload.from_asset.upper()
    to_asset = payload.to_asset.upper()
    if from_asset == to_asset:
        raise HTTPException(status_code=422, detail="from_asset and to_asset must differ")
    if not from_asset.replace("-", "").isalnum() or not to_asset.replace("-", "").isalnum():
        raise HTTPException(status_code=422, detail="invalid asset")

    def symbol_for(asset: str) -> str:
        return asset + "USDT"

    async def price_for(asset: str) -> Decimal:
        if asset == "USDT":
            return D(1)
        symbol = symbol_for(asset)
        try:
            price = D(str(await market_service().get_price(symbol)))
        except MarketDataUnavailable as exc:
            raise HTTPException(status_code=503, detail=f"no price for {symbol}") from exc
        if price <= 0:
            raise HTTPException(status_code=503, detail=f"no price for {symbol}")
        return price

    swap_id = (payload.client_order_id or f"swap-{uuid.uuid4().hex[:16]}")[:55]
    source_amount = D(payload.quantity)
    trial = copy.deepcopy(engine)
    trial.store = None
    legs: list[dict] = []

    def reject(reason: str | None, fallback: str) -> None:
        raise HTTPException(status_code=422, detail=reason or fallback)

    def submit_leg(
        target,
        *,
        symbol: str,
        side: Side,
        quantity: Decimal,
        reference_price: Decimal,
        client_order_id: str,
    ):
        order = target.submit_order(
            symbol=symbol,
            side=side,
            quantity=quantity,
            reference_price=reference_price,
            client_order_id=client_order_id,
            strategy_id="paper-swap",
        )
        if order.status != OrderStatus.FILLED:
            reject(order.reject_reason, "paper swap leg could not fill")
        return order

    if from_asset == "USDT":
        to_price = await price_for(to_asset)
        to_symbol = symbol_for(to_asset)
        quantity = trial.max_affordable_quantity(
            symbol=to_symbol, reference_price=to_price, budget=source_amount
        )
        order = submit_leg(
            trial,
            symbol=to_symbol,
            side=Side.BUY,
            quantity=quantity,
            reference_price=to_price,
            client_order_id=f"{swap_id}-leg1",
        )
        legs.append(
            {
                "symbol": to_symbol,
                "side": Side.BUY,
                "quantity": order.quantity,
                "reference_price": to_price,
                "client_order_id": f"{swap_id}-leg1",
            }
        )
    elif to_asset == "USDT":
        from_price = await price_for(from_asset)
        from_symbol = symbol_for(from_asset)
        submit_leg(
            trial,
            symbol=from_symbol,
            side=Side.SELL,
            quantity=source_amount,
            reference_price=from_price,
            client_order_id=f"{swap_id}-leg1",
        )
        legs.append(
            {
                "symbol": from_symbol,
                "side": Side.SELL,
                "quantity": source_amount,
                "reference_price": from_price,
                "client_order_id": f"{swap_id}-leg1",
            }
        )
    else:
        from_price = await price_for(from_asset)
        to_price = await price_for(to_asset)
        from_symbol = symbol_for(from_asset)
        to_symbol = symbol_for(to_asset)
        cash_before = trial.portfolio.cash
        submit_leg(
            trial,
            symbol=from_symbol,
            side=Side.SELL,
            quantity=source_amount,
            reference_price=from_price,
            client_order_id=f"{swap_id}-leg1",
        )
        proceeds = trial.portfolio.cash - cash_before
        legs.append(
            {
                "symbol": from_symbol,
                "side": Side.SELL,
                "quantity": source_amount,
                "reference_price": from_price,
                "client_order_id": f"{swap_id}-leg1",
            }
        )
        quantity = trial.max_affordable_quantity(
            symbol=to_symbol, reference_price=to_price, budget=proceeds
        )
        buy_order = submit_leg(
            trial,
            symbol=to_symbol,
            side=Side.BUY,
            quantity=quantity,
            reference_price=to_price,
            client_order_id=f"{swap_id}-leg2",
        )
        legs.append(
            {
                "symbol": to_symbol,
                "side": Side.BUY,
                "quantity": buy_order.quantity,
                "reference_price": to_price,
                "client_order_id": f"{swap_id}-leg2",
            }
        )

    if not legs or any(D(leg["quantity"]) <= 0 for leg in legs):
        reject(None, "swap amount is too small after fees and slippage")

    created_orders = [submit_leg(engine, **leg) for leg in legs]
    engine.persist()

    output_rows = []
    for order in created_orders:
        row = trading_svc.persist_order(db, account, order, source="swap")
        trading_svc.persist_new_fills(db, account, engine, row)
        output_rows.append(row)
    trading_svc.reconcile(db, account, engine)
    record_audit(
        db,
        action="order.swap",
        user_id=user.id,
        actor=user.email,
        resource_type="order",
        resource_id=output_rows[0].id if output_rows else None,
        ip_address=client_ip(request),
        detail={
            "from_asset": from_asset,
            "to_asset": to_asset,
            "quantity": str(source_amount),
            "legs": len(created_orders),
            "simulated": True,
        },
    )
    db.flush()
    return [OrderOut.model_validate(row) for row in output_rows]


@router.get("/orders", response_model=list[OrderOut])
def list_orders(
    limit: int = Query(default=50, ge=1, le=500),
    user=Depends(require_permission("portfolio:read")),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    account = get_account(db, user.id)
    rows = db.scalars(
        select(OrderRow)
        .where(OrderRow.account_id == account.id)
        .order_by(OrderRow.created_at.desc())
        .limit(limit)
    )
    return [OrderOut.model_validate(r) for r in rows]


@router.delete("/orders/{order_id}", response_model=OrderOut)
def cancel_order(
    order_id: str,
    user=Depends(require_permission("orders:write")),
    db: Session = Depends(get_db),
) -> OrderOut:
    account = get_account(db, user.id)
    row = db.scalar(
        select(OrderRow).where(OrderRow.id == order_id, OrderRow.account_id == account.id)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="order not found")
    engine = trading_svc.load_engine(account)
    engine.cancel_order(row.client_order_id)
    engine.persist()
    trading_svc.reconcile(db, account, engine)
    db.refresh(row)
    return OrderOut.model_validate(row)


@router.get("/fills", response_model=list[FillOut])
def list_fills(
    limit: int = Query(default=50, ge=1, le=500),
    user=Depends(require_permission("portfolio:read")),
    db: Session = Depends(get_db),
) -> list[FillOut]:
    account = get_account(db, user.id)
    rows = db.scalars(
        select(FillRow)
        .where(FillRow.account_id == account.id)
        .order_by(FillRow.filled_at.desc())
        .limit(limit)
    )
    return [FillOut.model_validate(r) for r in rows]


@router.get("/ledger", response_model=list[LedgerEntryOut])
def list_ledger(
    limit: int = Query(default=100, ge=1, le=1000),
    user=Depends(require_permission("portfolio:read")),
    db: Session = Depends(get_db),
) -> list[LedgerEntryOut]:
    account = get_account(db, user.id)
    rows = db.scalars(
        select(LedgerRow)
        .where(LedgerRow.account_id == account.id)
        .order_by(LedgerRow.seq.desc())
        .limit(limit)
    )
    return [LedgerEntryOut.model_validate(r) for r in rows]


@router.post("/cost-preview", response_model=CostPreviewOut)
async def cost_preview(
    payload: CostPreviewRequest,
    user=Depends(require_permission("portfolio:read")),
    db: Session = Depends(get_db),
) -> CostPreviewOut:
    account = get_account(db, user.id)
    engine = trading_svc.load_engine(account, settings_service.params_for(db, user.id))
    try:
        price = D(str(await market_service().get_price(payload.symbol)))
    except MarketDataUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"no price for {payload.symbol}") from exc
    ref = D(payload.limit_price) if payload.limit_price else price
    quantity = _order_quantity(payload, engine, price)
    preview = engine.cost_preview(
        symbol=payload.symbol, side=payload.side, quantity=quantity, reference_price=ref
    )
    return CostPreviewOut(quantity=str(q8(quantity)), **preview.to_dict())


@router.post("/reset", response_model=PortfolioOut)
async def reset_account(
    user=Depends(require_permission("portfolio:write")), db: Session = Depends(get_db)
) -> PortfolioOut:
    account = get_account(db, user.id)
    engine = trading_svc.load_engine(account)
    engine.reset(D(account.initial_capital))
    engine.persist()
    # A reset starts the account over, so the persisted history of the old run
    # must go with it. Deleting only the positions left the previous run's
    # orders, fills and ledger lines behind: the ledger is append-only and
    # ``persist_ledger`` skips any entry whose ``seq`` is not above the highest
    # one already stored, so the fresh opening deposit was silently dropped and
    # the account kept reporting the old run's cash movements. Fills and orders
    # are removed first because ``fills.order_id`` references ``orders.id``.
    for row in db.scalars(select(FillRow).where(FillRow.account_id == account.id)):
        db.delete(row)
    for row in db.scalars(select(OrderRow).where(OrderRow.account_id == account.id)):
        db.delete(row)
    for row in db.scalars(select(LedgerRow).where(LedgerRow.account_id == account.id)):
        db.delete(row)
    for row in db.scalars(select(PositionRow).where(PositionRow.account_id == account.id)):
        db.delete(row)
    db.flush()
    trading_svc.reconcile(db, account, engine)
    record_audit(
        db, action="portfolio.reset", user_id=user.id, actor=user.email,
        resource_type="account", resource_id=account.id,
        detail={"initial_capital": str(account.initial_capital)},
    )
    db.flush()
    return await get_portfolio(user=user, db=db)
