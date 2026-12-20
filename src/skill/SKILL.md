---
name: binance-trading
description: |
  End-to-end Binance trading integration for OpenClaw AI agents. Spot trading,
  futures (USDS-M & COIN-M), options, margin, portfolio margin, algo trading,
  copy trading, staking, earn, crypto loan, VIP loan, Binance Pay, Web3,
  agentic wallet, prediction trading, feature toggles, trade limits, balance
  sync, audit logging, and dashboard. Testnet/sandbox by default. Live
  real-money trading requires explicit user approval. Withdrawal is permanently
  disabled.
metadata:
  version: "2.0.0"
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

# Binance Trading — OpenClaw Skill (Professional Edition)

Professional Binance trading integration that AI agents can use through OpenClaw.
Built for testnet-first validation, with real-money live trading only after
explicit user approval and verified Binance API permissions.

## Prerequisites

1. **Binance API key + secret** stored securely via OpenClaw secrets:
   - `BINANCE_API_KEY` — stored (ref: `BINANCE_API_KEY`)
   - `BINANCE_API_SECRET` — stored (ref: `BINANCE_API_SECRET`)
2. **Binance API permissions verified** on Binance's website:
   - Spot trading enabled (required for bot trading)
   - Futures (USDS-M / COIN-M) enabled (required for futures trading)
   - Options enabled (required for options trading)
   - Margin enabled (required for margin trading)
   - Portfolio Margin enabled (required for portfolio margin trading)
   - Staking / Simple Earn enabled (required for auto-stake / auto-subscribe)
   - Crypto Loan / VIP Loan enabled (required for loan features)
   - Binance Pay enabled (required for payments)
   - Web3 Connect enabled (required for Web3 integration)
   - Agentic Wallet enabled (required for AI agent wallet)
   - Prediction Trading enabled (required for prediction trading)
3. **Testnet-first** — integration defaults to `https://testnet.binance.vision`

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
| spotTrading | Spot market access | SPOT |
| futuresUsdsTrading | USDS-M Futures | FUTURES |
| futuresCoinTrading | COIN-M Futures | FUTURES |
| optionsTrading | Options trading | OPTIONS |
| marginTrading | Margin trading | MARGIN |
| portfolioMarginTrading | Portfolio Margin | PORTFOLIO_MARGIN |
| portfolioMarginProTrading | Portfolio Margin Pro | PORTFOLIO_MARGIN |
| algoTrading | Algo trading (TWAP/VWAP) | ALGO |
| copyTrading | Copy elite traders | COPY_TRADING |
| staking | Automatic staking | STAKING |
| simpleEarn | Simple Earn subscription | EARN |
| cryptoLoan | Crypto loans | CRYPTO_LOAN |
| vipLoan | VIP loans | VIP_LOAN |
| binancePay | Binance Pay payments | PAY |
| web3Dapp | Web3 DApp integration | WEB3 |
| binanceWeb3Connect | Web3 wallet connect | WEB3_CONNECT |
| agenticWallet | Agentic AI wallet | AGENTIC_WALLET |
| predictionTrading | Prediction trading | PREDICTION |
| earnRewards | Earn rewards | EARN |
| taskRewards | Task rewards | — |
| realtimeBalanceSync | Balance polling (30s default) | SPOT (read) |
| coinConversion | Convert between coins | SPOT |
| realtimeDataVisuals | Charting/kline data | SPOT (read) |
| agenticAiTrading | AI agent autonomous trading | AGENTIC_WALLET |
| selfLearning | Self-learning capability | AGENTIC_WALLET |
| autoDecisionMaking | Auto decision making | AGENTIC_WALLET |
| profitablePriority | Profitable priority | AGENTIC_WALLET |

## Trade Limits (Backend-Enforced)

Limits are validated in code before every order. Not just UI — enforced server-side.

| Limit | Default | Purpose |
|-------|---------|---------|
| maxPositionSizeUsdt | 10,000 USDT | Max per single trade |
| maxDailyLossUsdt | 5,000 USDT | Max daily loss |
| maxOpenOrders | 50 | Max simultaneous open orders |
| minOrderSizeUsdt | 5 USDT | Min per trade |
| maxSlippagePercent | 2.0% | Max allowed slippage |
| maxLeverage | 125x | Max leverage for futures |
| maxMarginRatio | 0.5 | Max margin ratio |
| allowedPairs | 65+ pairs | Tradable pairs (two-way) |

## Conversion Pairs (Two-Way)

All major coins trade in both directions:

**USDT pairs:** BTC, ETH, BNB, SOL, ADA, XRP, DOGE, TRX, TON, DOT, LINK, MATIC

**BTC pairs:** ETH, BNB, SOL, ADA, XRP, DOGE

**BNB pairs:** ETH, SOL, ADA

**USDC pairs:** BTC, ETH, BNB, SOL, ADA, XRP

**EUR pairs:** BTC, ETH, BNB

**USD1 pairs:** BTC, ETH, BNB

**USD pairs:** BTC, ETH, BNB

**Cross pairs:** SOL/ETH, POL/BNB

**Stablecoin pairs:** USDC/USDT, USDT/USD, USDC/USD

**Futures pairs:** BTC/USDT:USDT, ETH/USDT:USDT, BNB/USDT:USDT, SOL/USDT:USDT (USDS-M)
                  BTC/USD:USD, ETH/USD:USD, BNB/USD:USD, SOL/USD:USD (COIN-M)

## CLI Commands

The integration exposes a CLI at `node src/cli.js <command>`.

```
Core:           status, balances, limits, features, toggle, set-limit, init, audit, dashboard, server
Spot:           order, cancel, order-status, open-orders
Futures:        futures-order, futures-perms
Options:        options-order, options-perms
Margin:         margin-order, margin-perms, borrow, repay-loan
Portfolio Margin: pm-order
Algo Trading:   algo-order, algo-cancel
Copy Trading:   copy-trader, copy-stop
Staking:        stake, unstake
Simple Earn:    subscribe, redeem
Crypto Loan:    borrow-crypto, repay-loan
VIP Loan:       vip-loan, repay-vip-loan
Binance Pay:    pay
Web3:           connect-web3, register-dapp
Agentic Wallet: create-agent-wallet, create-agent-session
Prediction:     predict, resolve-pred
Permissions:    all-perms, earn-perms, futures-perms, margin-perms, options-perms
```

## Skill Actions for AI Agents

AI agents can invoke these operations through the OpenClaw skill:

### getStatus()
Returns: mode, testnet, initialized, features, tradeLimits, balances, withdrawal status, timestamp

### getBalances()
Returns: timestamp, totalUsdt, balances array, assetCount

### getTradeLimits()
Returns: all limit values, current daily loss, open orders count

### getFeatures()
Returns: all feature toggle states (requested + active)

### setFeature(featureName, requested)
Enable or disable a feature toggle. Returns new state.

### setTradeLimit(key, value)
Update a trade limit value. Returns new limits status.

### placeOrder({ symbol, side, type, quantityUsdt?, quantity?, price? })
Place a spot order. Validated against trade limits before submission.

### placeFuturesOrder({ symbol, side, type, quantity, price?, leverage?, marketType? })
Place a futures order (USDS-M or COIN-M).

### placeOptionsOrder({ symbol, side, type, quantity, price?, strikePrice?, expiry?, optionType? })
Place an options order.

### placeMarginOrder({ symbol, side, type, quantity, price?, marginType?, marginRatio? })
Place a margin order.

### placePortfolioMarginOrder({ symbol, side, type, quantity, price?, marginType? })
Place a portfolio margin order.

### createAlgoOrder({ symbol, side, type, quantity, price?, algoType? })
Create an algo trading order (TWAP, VWAP, ICEBERG).

### copyTrader({ traderId, copyAmount, copyRatio?, maxCopyAmount?, stopLoss?, takeProfit? })
Copy an elite trader's strategy.

### stakeAsset({ asset, amount, productId?, lockPeriod?, apr? })
Stake an asset for rewards.

### subscribeProduct({ productId, asset, amount, productType?, duration?, apr? })
Subscribe to Simple Earn product.

### borrowCrypto({ borrowAsset, borrowAmount, collateralAsset, collateralAmount, loanTerm?, interestRate? })
Borrow crypto via Crypto Loan.

### borrowVipLoan({ borrowAsset, borrowAmount, collateralAsset, collateralAmount, loanTerm?, interestRate?, vipLevel? })
Borrow via VIP Loan.

### createPayment({ payerId, payeeId, amount, currency, memo?, paymentType? })
Send Binance Pay payment.

### connectWallet({ walletAddress, chainId, network? })
Connect Web3 wallet.

### registerDApp({ name, url, description?, category? })
Register Web3 DApp.

### createAgentWallet({ agentId, network?, permissions? })
Create agentic wallet for AI agent.

### createAgentSession({ agentId, walletId, capabilities?, maxTradeAmount? })
Create agent session for autonomous trading.

### placePrediction({ symbol, direction, amount, duration?, entryPrice? })
Place prediction trading bet.

### getAuditLog(limit)
Return recent audit log entries.

### checkAllPermissions()
Check permissions for all market services.

## Initialization Flow

1. `init` — connect to Binance, verify account permissions
2. Features are set active based on verified Binance permissions
3. Start background services (balance sync)
4. User enables features via `setFeature` or CLI toggles
5. Place orders (validated against trade limits)

## Audit Trail

Every action is logged to `./logs/audit.log`:
- Order placed/rejected/failed (all markets)
- Feature toggle changes
- Trade limit updates
- Earn/stake/loan operations
- Web3/Pay/Agentic operations
- Errors and rejections

Read with: `node src/cli.js audit`

## Testnet Base URL

`https://testnet.binance.vision`

## Live Mode Warning

Live mode (`BINANCE_MODE=live`) connects to `https://api.binance.com`.
Real money is at risk. Enable only after:
1. Testnet validation is complete
2. Binance API permissions are verified
3. Explicit user approval for live funds

## Disclaimer

Cryptocurrency trading involves substantial risk of loss. Test on Binance
Testnet before using real funds. No guarantee of profit. The author is not
responsible for financial losses.