# Real-money trading — design document (spec only, NOT implemented)

Status: **proposal for approval. No live code exists or may be written from
this document until every approval in §1 is recorded.** Current production
(HoopStreet / Open Trade) is paper-only: `SimulationEngine`,
`simulated=true`, `live_trading=false`, no exchange credentials, no order
signing (`SECURITY.md`, `test_no_exchange_order_endpoints_in_source`).

## 1. Approval gate (all required, names + dates recorded here later)

- [ ] Product owner approval (scope, symbols, capital at risk)
- [ ] Legal / compliance approval (jurisdiction, licensing, tax, terms)
- [ ] Risk approval (limits in §4)
- [ ] Security approval (key handling §3, audit, incident runbook §8)
- [ ] Explicit decision to amend/remove the no-live tests in a *separate*
      reviewed PR — never silently in the same change as trading code

## 2. Architecture

- Separate execution service/module, isolated from the paper app. The paper
  `SimulationEngine` is never relabelled; a `LiveExecutionAdapter` implements
  the same proposal interface behind risk gates.
- Order flow: signal → risk evaluation → durable intent record (client order
  id) → submit (idempotent `newClientOrderId`) → poll/reconcile →
  fill recording → ledger write. Every step journalled before acknowledgement.
- Reconciliation loop (30–60s): compare local open orders vs exchange;
  repair drift; halt on unreconcilable mismatch.
- Restart recovery: rebuild open-order state from journal + exchange query
  before accepting new intents. Time sync check (drift <1s) before signing.

## 3. Keys and permissions

- Dedicated Binance sub-account, spot only at first. Minimum permissions:
  spot trading **only for whitelisted symbols**; withdrawals, margin,
  futures, universal transfer, convert, earn — disabled.
- Keys only in platform secret store, IP-whitelisted to fixed egress,
  rotation/revocation runbook rehearsed. Any key ever shared in chat is
  revoked first and recreated fresh. No secret in repo/logs/chat/memory.
- Signed requests: HMAC-SHA256, `recvWindow`, timestamp, timeout, retry
  with idempotency key only (never blind-retry a POST).

## 4. Risk limits (values TBD by approvers — placeholders, not approved)

| Limit | Placeholder to be set |
|---|---|
| Symbols whitelist | BTCUSDT, ETHUSDT (initial canary) |
| Max order notional | TBD |
| Max position % of equity | TBD |
| Total exposure cap | TBD |
| Max daily loss % | TBD |
| Max trades/day, max open positions | TBD |
| Max drawdown halt | TBD |
| Slippage/fees model | exchange actuals, reconciled daily |

Kill switch: single action halts new intents and cancels open orders;
tested in testnet and in canary before any size increase. Manual + automatic
(daily-loss breach) triggers.

## 5. Staged rollout with exit criteria

1. **Paper validation**: extended runs, out-of-sample results reviewed.
   Exit: strategy survives fees+slippage out-of-sample; no profit promised.
2. **Binance testnet**: full adapter against testnet, reconciliation +
   restart + kill drills pass.
3. **Canary**: tiny size, whitelisted symbols, human watching, 2+ weeks.
   Exit: zero unreconciled orders, zero limit breaches, clean audit review.
4. **Gradual increase**: size steps only with recorded approval per step.
   Rollback at any stage = kill switch + key permission downgrade.

## 6. Operations

Monitoring/alerts (order failures, drift, drawdown, key-permission drift via
`apiRestrictions`), append-only audit log, daily reconciliation report,
backups + restore drill, always-on host with health checks, incident
runbook (halt → snapshot → investigate → revoke if needed → postmortem).

## 7. Non-goals

- No guaranteed returns, no passive-income promises, no leverage/margin in
  phase 1, no withdrawal automation, no custody beyond the exchange account.
- No removal of paper-mode disclosures from the paper product; live surfaces
  must be visually and structurally separate from simulated ones.

## 8. Decision log

| Date | Decision | By |
|---|---|---|
| — | (empty — approvals pending) | — |
