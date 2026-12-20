# Read-only Binance wallet sync — design (not implemented)

Status: **design only**. No code, no keys, no live connection exists until
the prerequisites below are met and a separate implementation PR is reviewed.

## Goal

Show real Binance spot balances and recent trade history inside Open Trade,
clearly separated from the simulated paper book, without ever giving the
application the ability to trade, transfer, or withdraw.

## Non-goals

- No order placement, margin, futures, options, prediction, convert, earn
  subscription, transfer, withdrawal, or leverage. Ever, in this design.
- No custody. Assets stay on Binance; this app only reads.
- Paper trading (`SimulationEngine`, `simulated=true`) remains the only
  execution path and must never be relabelled as wallet truth.

## Prerequisites (all required before implementation)

1. **Fresh key.** Any credential ever pasted in chat/screenshots is burned:
   revoke and recreate. Never reuse it, never paste the replacement anywhere.
2. **Read-only only.** New Binance API key with *Enable Reading* only.
   Spot/margin/futures trading, withdrawals, and universal transfer disabled.
3. **Fixed egress IP.** Binance IP whitelisting needs a stable source IP.
   Railway's default egress is not guaranteed static — use a static-egress
   option or a small egress proxy, and whitelist only that IP. The design
   must record the actual egress IP(s) before the key is created.
4. **Fail-closed permission check.** On boot and hourly, call
   `GET /sapi/v1/account/apiRestrictions` (signed GET) and verify
   `enableReading=true`, `enableWithdrawals=false`, all trading permissions
   false. If any check fails or cannot be performed, disable sync and alert.
5. **Secret storage.** Key/secret live only in the platform secret store
   (Railway variables), never in the repo, logs, chat, or memory. Config
   field names are added deliberately (`OPEN_TRADE_BINANCE_READONLY_*`) and
   `test_no_binance_credentials_in_config` is amended in the same PR with
   reviewer acknowledgement — not silently weakened.

## Data flow

- Signed **GET only**: `/api/v3/account` (balances),
  `/api/v3/myTrades` (recent fills, per symbol, paginated by time),
  `/api/v1/capital/config/getall` is **not** used (deposit config is
  unnecessary exposure). Each request: `timestamp`, `recvWindow=5000`,
  HMAC-SHA256 signature, `X-MBX-APIKEY` header, 10s timeout.
- Poll every 60s server-side. Store timestamped snapshots
  (`origin="binance_readonly"`) separate from simulated ledger rows.
  UI must label the two origins distinctly; never merge them into one balance.
- Paper book untouched: reads never write to `TradingAccount` paper state.

## Failure behaviour

- API errors, clock drift >1s, permission-check failure, or HTTP 401/403 →
  sync pauses, last good snapshot shown with age, alert raised.
- Time sync: compare server time (`GET /api/v3/time`) before signing;
  abort sync if drift exceeds 1s.

## Rollout

1. Egress IP fixed and recorded. 2. Key created read-only + IP-locked.
3. Implementation PR (signed GET client, permission gate, snapshot store,
tests with mocked transport, no-live order tests still green except the
deliberate config-test amendment). 4. Deploy with sync flag OFF.
5. Enable for operator account only; verify balances match Binance UI.
6. Revoke/rotate runbook rehearsed (delete key → sync fails closed).

## Open questions for approver

- Single operator key (v1) vs per-user keys (v2, needs per-user encryption)?
- Retention period for balance snapshots?
- Static egress product choice and cost owner?
