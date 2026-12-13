---
name: binance-trading
description: |
  End-to-end Binance trading integration for OpenClaw AI agents. Spot trading,
  balance sync, feature toggles, backend-enforced trade limits, auto-stake,
  auto-subscribe, earn rewards, coin conversion, audit logging, and dashboard.
  Testnet/sandbox by default. Live real-money trading requires explicit user
  approval. Withdrawal is permanently disabled.
metadata:
  version: "1.0.0"
  author: openclaw-agent
  openclaw:
    requires:
      bins:
        - node
    install:
      - kind: node
        package: .
        bins: [binance-trade]
        label: Install Binance Trading Integration (local)
license: UNLICENSED
---

# Binance Trading — OpenClaw Skill

Professional Binance trading integration that AI agents can use through OpenClaw.
Built for testnet-first validation, with real-money live trading only after
explicit user approval and verified Binance API permissions.

## Prerequisites

1. **Binance API key + secret** stored securely via OpenClaw secrets:
   - `BINANCE_API_KEY` — stored (ref: `BINANCE_API_KEY`)
   - `BINANCE_API_SECRET` — stored (ref: `BINANCE_API_SECRET`)
2. **Binance API permissions verified** on Binance's website:
   - Spot trading enabled (required for bot trading)
   - Staking / Simple Earn enabled (required for auto-stake / auto-subscribe)
   - KYC / identity verification level sufficient
   - IP whitelisting (if enabled, add this Gateway's IP to Binance allowlist)
3. **Testnet-first** — integration defaults to `https://testnet.binance.vision/api`

## Withdrawal

❌ **Permanently disabled.** No withdrawal endpoints exist in this integration.
This is a user requirement and will not be changed.

## Feature Toggles

Each feature has two states:
- **Requested** — what the user asked for (toggle setting)
- **Active** — whether the backend actually has it enabled

A feature is active only when both requested AND the backend can support it
(Binance permissions, connection, etc.).

| Feature | Description | Requires Binance Permission |
|---------|-------------|------------------------------|
| botTrading | Spot buy/sell orders | SPOT |
| autoStake | Automatic staking | STAKING |
| autoSubscribe | Automatic savings subscription | EARN |
| earnRewards | Claim earn rewards | EARN |
| taskRewards | Task-based rewards | — |
| realtimeBalanceSync | Balance polling (30s default) | SPOT (read) |
| coinConversion | Convert between coins (BTC/USDT, USDT→BTC) | SPOT |
| realtimeDataVisuals | Charting/kline data | SPOT (read) |

## Trade Limits (Backend-Enforced)

Limits are validated in code before every order. Not just UI — enforced server-side.

| Limit | Default | Purpose |
|-------|---------|---------|
| maxPositionSizeUsdt | 1,000 USDT | Max per single trade |
| maxDailyLossUsdt | 500 USDT | Max daily loss |
| maxOpenOrders | 10 | Max simultaneous open orders |
| minOrderSizeUsdt | 10 USDT | Min per trade |
| maxSlippagePercent | 1.0% | Max allowed slippage |
| allowedPairs | BTC/USDT, ETH/USDT, BNB/USDT | Tradable pairs |

## Markets

Binance offers spot crypto pairs. Gold and forex are **not** available on Binance
directly — they require separate data sources.

Default conversion pairs:
- BTC/USDT, ETH/USDT, BNB/USDT, ADA/USDT, SOL/USDT, XRP/USDT

Coin conversion (BTC/USDT, USDT→BTC) uses spot market orders.

## CLI Commands

The integration exposes a CLI at `node src/cli.js <command>`.

```
status          Show full system status (mode, features, limits, balances)
balances        Fetch realtime Binance balances
limits          Show trade limits and current usage
features        Show all feature toggle states
audit           Show recent audit log entries
toggle <name>   Enable/disable a feature (e.g. toggle botTrading on)
set-limit <k> <v>  Update a trade limit (e.g. set-limit maxPositionSizeUsdt 500)
order <args>    Place a spot order (see Order Placement below)
cancel <symbol> <orderId>  Cancel an open order
order-status <symbol> <orderId>  Get order status
earn-perms      Check Binance earn/staking permissions
init            Initialize and verify Binance connection
```

### Order Placement

```
node src/cli.js order --symbol BTC/USDT --side BUY --type MARKET --quantityUsdt 100
node src/cli.js order --symbol BTC/USDT --side SELL --type LIMIT --quantity 0.001 --price 60000
```

Supported types: MARKET, LIMIT. Side: BUY, SELL.

## Skill Actions for AI Agents

AI agents can invoke these operations through the OpenClaw skill:

### getStatus()
Returns: mode, testnet, initialized, features (all states), tradeLimits, balances, withdrawal status, timestamp

### getBalances()
Returns: timestamp, totalUsdt, balances array, assetCount

### getTradeLimits()
Returns: all limit values, current daily loss, open orders count, remaining daily loss

### getFeatures()
Returns: all feature toggle states (requested + active)

### setFeature(featureName, requested)
Enable or disable a feature toggle. Returns new state.

### setTradeLimit(key, value)
Update a trade limit value. Returns new limits status.

### placeOrder({ symbol, side, type, quantityUsdt?, quantity?, price? })
Place a spot order. Validated against trade limits before submission.
Returns order record with id, symbol, side, type, status.

### cancelOrder(symbol, orderId)
Cancel an open order.

### getOrderStatus(symbol, orderId)
Get order status from Binance.

### getOpenOrders(symbol)
Get all open orders for a symbol.

### getAuditLog(limit)
Return recent audit log entries.

### checkEarnPermissions()
Check if Binance API key has staking/earn permissions.

### enableAutoStake({ asset, amount, productId })
Enable auto-stake for an asset (requires staking permission + feature active).

### enableAutoSubscribe({ productId, amount })
Enable auto-subscribe (requires earn permission + feature active).

### claimRewards(productId)
Claim earn rewards (credited to spot balance, not withdrawn).

## Initialization Flow

1. `init` — connect to Binance Testnet, verify account permissions
2. Features are set active based on verified Binance permissions
3. Start background services (balance sync)
4. User enables features via `setFeature` or CLI toggles
5. Place orders (validated against trade limits)

## Audit Trail

Every action is logged to `./logs/audit.log`:
- Order placed/rejected/failed
- Feature toggle changes
- Trade limit updates
- Earn operations
- Errors and rejections

Read with: `node src/cli.js audit`

## Testnet Base URL

`https://testnet.binance.vision/api`

## Live Mode Warning

Live mode (`BINANCE_MODE=live`) connects to `https://api.binance.com/api`.
Real money is at risk. Enable only after:
1. Testnet validation is complete
2. Binance API permissions are verified
3. Explicit user approval for live funds

## Disclaimer

Cryptocurrency trading involves substantial risk of loss. Test on Binance
Testnet before using real funds. No guarantee of profit. The author is not
responsible for financial losses.