# Binance Trading Integration — Professional Edition

> **Combined repo note:** This standalone Binance Trading Integration lives under
> `binance-trading/` inside the canonical `hillstreet-org/open-trade` monorepo.
> The production Open Trade app at `hoopstreet.space` is the Next.js/FastAPI
> stack at the repository root. Run the commands below from `binance-trading/`.

End-to-end Binance trading integration connected to OpenClaw AI agents.
**Testnet/sandbox first, no live real money, no withdrawal.**

## Status

| Component | Status |
|---|---|
| `BINANCE_API_KEY` / `BINANCE_API_SECRET` | Stored securely in OpenClaw secret store |
| Binance trading permissions | Must be verified on Binance website |
| Testnet connection | ✅ Code ready |
| Live real-money trading | ❌ Requires explicit user approval |
| Withdrawal | ❌ Permanently disabled |
| GitHub repo | ✅ https://github.com/hillstreet-org/open-trade |

## What This Is

A professional Node.js scaffold for connecting to Binance's API with support for **ALL** Binance markets:

- **Spot Trading** — buy/sell crypto pairs (two-way)
- **Futures (USDS-M & COIN-M)** — leveraged trading
- **Options** — call/put options trading
- **Margin** — isolated/cross margin trading
- **Portfolio Margin / Pro** — portfolio-level margin
- **Algo Trading** — TWAP, VWAP, ICEBERG orders
- **Copy Trading** — copy elite traders
- **Staking** — stake assets for rewards
- **Simple Earn** — savings products
- **Crypto Loan** — borrow crypto with collateral
- **VIP Loan** — institutional-grade loans
- **Binance Pay** — payments and transfers
- **Web3 Connect** — Web3 wallet integration
- **Agentic Wallet** — AI agent native wallet
- **Prediction Trading** — predict price movements

## What This Is NOT

- **Not a live trading bot.** Runs on Binance Testnet by default.
- **Not connected to real money.** No live Binance production URL is used unless you explicitly switch modes.
- **No withdrawal.** Withdrawal is permanently disabled by design.
- **No gold/forex.** Binance does not offer gold or forex trading directly.
- **Not a guarantee of profit.** Trading involves risk. You can lose money.

## Setup

1. **Verify Binance API key permissions** — Log into Binance, go to API Management, and confirm:
   - Spot trading is enabled on your API key
   - Futures, Options, Margin, Staking, Earn (as needed)
   - IP whitelisting (add this Gateway's IP)

2. **Start with testnet** — The integration defaults to `https://testnet.binance.vision`. Validate everything on testnet before considering live funds.

3. **Enable features** — Use the feature toggles to turn on bot trading, balance sync, etc.

4. **Deploy** — Deploy to hoopstreet.space or any Node.js host.

## Features

### Feature Toggles

Each toggle has two states:
- **Requested** — what you asked for (UI setting)
- **Active** — whether the backend actually has it enabled

### Trade Limits (Backend-Enforced)

- Max position size per trade (USDT)
- Max daily loss (USDT)
- Max open orders
- Min order size (USDT)
- Max slippage %
- Max leverage (futures)
- Max margin ratio
- Allowed pairs list

Limits are validated in code before every order is submitted.

### Markets

Binance offers spot crypto pairs, futures, options, margin, and more. Default pairs include 65+ two-way trading pairs.

### AI Agent Features

- Agentic Wallet for autonomous trading
- Self-learning capability
- Auto decision making
- Profitable priority
- Web3 Connect integration
- Prediction trading

### Audit Trail

Every order, toggle change, rejection, and error is logged to `./logs/audit.log`.

## CLI Commands

```
status          Show full system status
balances        Fetch realtime Binance balances
limits          Show trade limits and current usage
features        Show all feature toggle states
toggle <name> <on|off>  Enable/disable a feature
set-limit <key> <value>   Update a trade limit
order           Place a spot order
futures-order   Place a futures order
options-order   Place an options order
margin-order    Place a margin order
pm-order        Place a portfolio margin order
algo-order      Place an algo order
copy-trader     Copy a trader
stake           Stake an asset
subscribe       Subscribe to earn product
borrow-crypto   Borrow crypto (loan)
vip-loan        VIP loan
pay             Send Binance Pay payment
connect-web3    Connect Web3 wallet
create-agent-wallet   Create agentic wallet
create-agent-session    Create agent session
predict         Place prediction trade
init            Initialize and verify Binance connection
audit [limit]   Show recent audit log entries
all-perms       Check all market permissions
server          Start the HTTP server
dashboard       Show dashboard HTML file path
```

## Environment Variables

```
BINANCE_API_KEY=your-api-key
BINANCE_API_SECRET=your-api-secret
BINANCE_MODE=testnet  (or 'live' for production)
PORT=3000             (for HTTP server)
HOST=0.0.0.0          (for HTTP server)
```

## Quick Start

```bash
cd /data/workspace/binance-trading
npm install
BINANCE_MODE=testnet BINANCE_API_KEY=<key> BINANCE_API_SECRET=<secret> node src/cli.js init
BINANCE_MODE=testnet BINANCE_API_KEY=<key> BINANCE_API_SECRET=<secret> node src/cli.js status
BINANCE_MODE=testnet BINANCE_API_KEY=<key> BINANCE_API_SECRET=<secret> node src/cli.js toggle botTrading on
BINANCE_MODE=testnet BINANCE_API_KEY=<key> BINANCE_API_SECRET=<secret> node src/cli.js order BTC/USDT BUY MARKET 50
```

Or start the HTTP server:

```bash
BINANCE_MODE=live BINANCE_API_KEY=<key> BINANCE_API_SECRET=<secret> npm start
```

## Docker

```bash
docker build -t binance-trading .
docker run -p 3000:3000 -e BINANCE_API_KEY=<key> -e BINANCE_API_SECRET=<secret> -e BINANCE_MODE=live binance-trading
```

## Security

- API credentials are stored via OpenClaw SecretRefs — never in code
- Withdrawal endpoints are never called
- All trade limits enforced server-side
- Audit log records all operations
- API credentials never logged or echoed

## Disclaimer

This is a trading scaffold. Cryptocurrency trading involves substantial risk of loss. Test on Binance Testnet before using real funds. The author is not responsible for financial losses.