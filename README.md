# Binance Trading Integration

End-to-end Binance trading integration scaffold — **testnet/sandbox first, no live real money, no withdrawal.**

## Status

| Component | Status |
|---|---|
| `BINANCE_API_KEY` | Stored securely in OpenClaw secret store |
| `BINANCE_API_SECRET` | Stored securely in OpenClaw secret store |
| Binance trading permissions | ❌ Not verified — must be checked on Binance website |
| Testnet connection | ✅ Code ready, awaiting initialization |
| Live real-money trading | ❌ Not enabled — testnet first |
| Withdrawal | ❌ Permanently disabled |

## What This Is

A Node.js scaffold for connecting to Binance's API with:
- **On/Off feature toggles** — each shows requested vs. actual active state
- **Backend-enforced trade limits** — max position size, max daily loss, max open orders, min order size
- **Realtime balance sync** — polls Binance account endpoint
- **Spot order placement** — buy/sell orders with limit validation
- **Audit logging** — every action recorded for traceability
- **Auto-stake / auto-subscribe / earn rewards** — structure built, disabled until Binance permissions verified
- **Coin conversion** — BTC/USDT, ETH/USDT, BNB/USDT, ADA/USDT, SOL/USDT, XRP/USDT

## What This Is NOT

- **Not a live trading bot.** Runs on Binance Testnet by default.
- **Not connected to real money.** No live Binance production URL is used unless you explicitly switch modes.
- **No withdrawal.** Withdrawal is permanently disabled by design.
- **No gold/forex.** Binance does not offer gold or forex trading directly. Those would require separate data sources.
- **Not a guarantee of profit.** Trading involves risk. You can lose money.

## Setup

1. **Verify Binance API key permissions** — Log into Binance, go to API Management, and confirm:
   - Spot trading is enabled on your API key
   - Staking / Simple Earn permissions (if you want auto-stake / auto-subscribe)
   - IP whitelisting (if enabled, add this Gateway's IP)

2. **Start with testnet** — The integration defaults to `https://testnet.binance.vision/api`. Validate everything on testnet before considering live funds.

3. **Enable features** — Use the feature toggles to turn on bot trading, balance sync, etc. Each feature shows requested vs. active state.

## Features

### Feature Toggles
- `botTrading` — spot buy/sell orders
- `autoStake` — automatic staking (requires Binance staking permission)
- `autoSubscribe` — automatic savings subscription (requires Binance earn permission)
- `earnRewards` — claim earn rewards
- `taskRewards` — task-based rewards
- `realtimeBalanceSync` — balance polling
- `coinConversion` — convert between coins
- `realtimeDataVisuals` — charting data

Each toggle has two states:
- **Requested** — what you asked for (UI setting)
- **Active** — whether the backend actually has it enabled

### Trade Limits (Backend-Enforced)
- Max position size per trade (USDT)
- Max daily loss (USDT)
- Max open orders
- Min order size (USDT)
- Max slippage %
- Allowed pairs list

Limits are validated in code before every order is submitted.

### Audit Trail
Every order, toggle change, rejection, and error is logged to `./logs/audit.log`.

## Markets

Binance offers spot crypto pairs. Gold and forex are **not** available on Binance directly. Default pairs:
- BTC/USDT, ETH/USDT, BNB/USDT, ADA/USDT, SOL/USDT, XRP/USDT

Coin conversion (BTC/USDT, USDT→BTC) uses spot market orders.

## Security

- API credentials are stored via OpenClaw SecretRefs (`${secret:BINANCE_API_KEY}`, `${secret:BINANCE_API_SECRET}`) — never in code
- Withdrawal endpoints are never called
- All trade limits enforced server-side
- Audit log records all operations

## Disclaimer

This is a trading scaffold. Cryptocurrency trading involves substantial risk of loss. Test on Binance Testnet before using real funds. The author is not responsible for financial losses.