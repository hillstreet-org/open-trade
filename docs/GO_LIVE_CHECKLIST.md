# Go-Live Checklist — Open Trade

**This document is documentation only.** Nothing in it has been executed by the
AI agent that wrote it, and nothing in it can be executed by Open Trade itself.
Every step is performed by **you**, on **your own** Binance account, with **your
own** API key. Open Trade ships with no live-execution path, no exchange
credential field, and no code that can sign an exchange request.

Read the whole page before you start. If any step does not match what you see,
stop and ask — do not improvise.

---

## 0. What you are actually turning on

Open Trade today is a **paper-trading** system. It:

- reads **real** market prices (Binance public REST/WebSocket, CoinMarketCap,
  CoinGecko);
- fills orders against an **in-memory simulation engine** — no exchange is
  contacted, no order is sent;
- enforces risk limits, writes an audit trail, and runs a 24/7 scheduler.

"Going live" means **you** put a real order-placing system in front of your own
exchange account. Open Trade does not become that system by flipping a flag.
The checklist below is the work of building that bridge safely — and the honest
answer is that the last step is a **product decision plus a code change**, not a
setting.

### The three things that must be true before real money is at risk

| # | Requirement | Why |
|---|---|---|
| 1 | A reviewed, tested execution adapter that signs exchange requests | Open Trade has none, by design. It must be written, reviewed and tested separately. |
| 2 | A key with **trade** permission and **no** withdrawal permission | Limits the blast radius to trading losses only. |
| 3 | A kill switch you have actually tested | An untested kill switch is not a kill switch. |

---

## 1. Harden the account before you create any key

Do these in the Binance web UI, in this order.

- [ ] **Enable 2FA** (authenticator app, not SMS) on the Binance account.
- [ ] **Enable anti-phishing code.**
- [ ] **Set a withdrawal address whitelist** — even though the API key will not
      have withdrawal permission, this is defence in depth.
- [ ] **Confirm the account is not in a jurisdiction where automated trading is
      restricted**, and that you accept your local tax obligations.
- [ ] **Decide the maximum you are willing to lose.** Write the number down.
      This is your `MAX_LOSS_PHP`. It is not the account balance.

---

## 2. Create the API key — least privilege

- [ ] Binance → **API Management** → **Create API** → *System generated*.
- [ ] Label it something you will recognise later, e.g. `open-trade-live-1`.
- [ ] **Enable: "Enable Spot & Margin Trading".**
- [ ] **Disable: "Enable Withdrawals".** ← non-negotiable.
- [ ] **Disable: "Enable Futures".** ← no leverage, ever.
- [ ] **Disable: "Enable Internal Transfer".**
- [ ] **Restrict to your own IP address.** Use the static egress IP of whatever
      host will run the executor. A key that works from anywhere is a key that
      works from anywhere.
- [ ] Copy the key and secret **once** into a password manager. Binance will not
      show the secret again.

> If you cannot restrict the key to an IP, stop. Do not proceed with an
> unrestricted trade-enabled key.

---

## 3. Prove the key is read-only-capable before it is trade-capable

Run these **yourself**, from the host that will run the executor. They are
read-only calls; they place no order.

```bash
# 3a. Does the key authenticate at all?
curl -s -H "X-MBX-APIKEY: $BINANCE_API_KEY" \
  "https://api.binance.com/api/v3/account?timestamp=$(date +%s000)&signature=..."

# 3b. Confirm withdrawals are DISABLED. Expect "enableWithdrawals": false.
curl -s -H "X-MBX-APIKEY: $BINANCE_API_KEY" \
  "https://api.binance.com/sapi/v1/account/apiRestrictions?timestamp=...&signature=..."
```

- [ ] `3b` shows `"enableWithdrawals": false`
- [ ] `3b` shows `"enableFutures": false`
- [ ] `3b` shows `"ipRestrict": true`

If any of those is wrong, **delete the key and start again at step 2.**

---

## 4. Configure Open Trade's risk layer

These are the limits that already exist in the product and that the executor
must honour. Set them **before** any live order, not after.

| Setting | Where | Recommended starting value | What it does |
|---|---|---|---|
| `max_position_pct` | Settings → Risk | **5** | No single position may exceed 5% of equity. |
| `max_daily_loss_pct` | Settings → Risk | **2** | Trading halts for the day at −2%. |
| `max_drawdown_pct` | Settings → Risk | **10** | Trading halts entirely at −10% from peak. |
| `max_open_positions` | Settings → Risk | **3** | Caps concurrent exposure. |
| Kill switch | Agent → Control Center | **engaged until tested** | Blocks every order path. |
| Symbol allowlist | Agent → Config | **BTCUSDT, ETHUSDT only** | Nothing outside the list is tradeable. |
| Live-trading denylist | code (`tool_contracts.py`) | **on, not configurable** | Refuses any tool whose effect is not `read` or `paper`. |

- [ ] Every value above is set and saved.
- [ ] The kill switch is **engaged** right now.

---

## 5. Test the kill switch — before it matters

- [ ] With the kill switch engaged, attempt an order. It must be **refused**.
- [ ] Disengage, place one **paper** order, confirm it fills in the simulation.
- [ ] Re-engage the kill switch mid-cycle. Confirm the next cycle is **blocked**
      and the audit log records `agent.kill_switch`.
- [ ] Check `GET /api/v1/audit/verify` returns `"valid": true`.

If the kill switch does not block, **stop**. Do not go live with a kill switch
you have not seen work.

---

## 6. Run the paper loop for at least two weeks

This is the step people skip. Do not skip it.

- [ ] `auto_trade_enabled` on, `auto_trade_all_in` off, small `band_pct`.
- [ ] Let it run 24/7 for **≥ 14 days** on real prices with paper fills.
- [ ] Each week, review:
  - `GET /api/v1/analytics` — win rate, expectancy, max drawdown
  - `GET /api/v1/risk/events` — every limit that fired
  - `GET /api/v1/audit` — every decision and its reason
  - `GET /api/v1/agent/queue` — `dead` count must be **0**
- [ ] Compare paper results against what the same strategy would have done with
      real fills (fees, slippage, partial fills). Paper fills are optimistic.

**Go/no-go:** if the paper loop is not profitable after fees and slippage
modelled, going live only makes the loss real.

---

## 7. Build the execution adapter (a code change, reviewed)

This is the part Open Trade deliberately does not contain. If you decide to
proceed, it is a **separate, reviewed pull request** — not a config flag.

Minimum requirements for that PR:

- [ ] A single module that is the **only** place an exchange request is signed.
- [ ] HMAC signing with a per-request timestamp and `recvWindow`.
- [ ] Idempotent `newClientOrderId` so a retry cannot double-fill.
- [ ] Every order passes `RiskEngine.pre_trade_check` **before** signing.
- [ ] Every order writes an audit row **before** the network call, and updates
      it after — so a crash mid-flight is visible.
- [ ] A hard `MAX_NOTIONAL_PER_ORDER` constant, checked in code, not config.
- [ ] The existing `test_no_exchange_order_endpoints_in_source` test must be
      **deliberately** updated in that PR, with the reviewer acknowledging it.
      That test is the boundary; changing it is the moment the boundary moves.
- [ ] A dry-run mode that signs nothing and logs the intended request.
- [ ] Integration tests against Binance **testnet**, not mainnet.

> Until that PR is merged and reviewed, there is no live path. That is the
> current, correct state of the product.

---

## 8. First live week — minimum size

- [ ] Start with the **smallest order size Binance allows** for the pair.
- [ ] `max_position_pct` at **1%**.
- [ ] `max_daily_loss_pct` at **1%**.
- [ ] Watch the first 20 orders manually. Compare each fill to the paper fill
      for the same signal.
- [ ] Keep the kill switch within reach — a browser tab, not a script.

---

## 9. Ongoing

- [ ] Rotate the API key every 90 days.
- [ ] Re-verify `apiRestrictions` after every rotation (step 3b).
- [ ] Review `GET /api/v1/audit/verify` weekly — a broken chain means tampering
      or a bug.
- [ ] Keep `dead` events at 0. A growing dead-letter queue means cycles are
      failing silently.
- [ ] Never enable withdrawals on the key. Not once, not "just to move funds".

---

## What Open Trade will never do for you

- It will not create an API key.
- It will not store an exchange secret.
- It will not sign an exchange request.
- It will not place a live order.
- It will not withdraw, transfer, or use leverage.

Those are not limitations to be worked around. They are the reason the paper
system is safe to run 24/7 unattended.

---

## Disclaimer

As an AI Agent, I cannot provide legally protected, personalized investment
advice. This document is for informational purposes only and does not constitute
investment advice or recommendations. Trading digital assets carries a risk of
total loss. Consult a licensed financial advisor before making investment
decisions.
