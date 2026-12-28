# Validation record

- Local test suite: 19 tests previously passed with Node's built-in test runner; rerun required after the public-listings feed change.
- Latest Cloudflare Worker deployment before this feed correction: `open-trade-monitor`, deployment `5b2164f5b3484987b833c430bf2cc715`.
- Storage: existing D1 database bound as `DB`; additive `monitor_*` tables only.
- Public surface: `workers.dev` subdomain enabled; read endpoints are market-data only.
- Ingestion authorization: GitHub Actions OIDC signature, audience, repository, owner, workflow path, and event claims are validated; no static trigger secret is stored.
- Scheduler: 15-minute GitHub Actions schedule is included; scheduled events activate after merge to the default branch.
- Previous market ingestion failure: CoinMarketCap's separate keyless simple-price response omitted BTC even though the listings request completed. The collector now uses the USD quote embedded in the listings response. Production re-validation is pending.
- Execution boundary: public market data only; no exchange API keys, wallet signing, order placement, account simulation, or fund movement.
- Existing integrations and credentials: left unchanged.
- Runtime policy: Cloudflare Worker + existing D1 only; no Cloud Run, Railway, or paid runtime fallback.
