# Validation record

- Local test suite: 22 tests passed with Node 22 `node --test`; `worker.js` syntax check passed.
- Dedicated GitHub monitor CI: passed on PR head commit `3802736f54690fb846aad5bfb807ed3235d38267` (workflow run `52298795062`).
- Full repository CI: passed on the same PR head (workflow run `52298794893`): web lint/typecheck/build, Pages export, Python lint/tests, migration apply/reversibility, secret scan, Docker build, container health smoke test, Python security scans, and workflow lint.
- PR Validation: passed on the same PR head (workflow run `52298795026`).
- Latest Cloudflare Worker deployment: `open-trade-monitor`, deployment `1e18a4ecb97147b4acf4783ffd9befe1`, deployed 2026-12-28T12:21:16Z.
- Storage: existing D1 database bound as `DB`; additive `monitor_*` tables only.
- Public surface: `workers.dev` subdomain enabled; read endpoints are market-data only.
- Ingestion authorization: GitHub Actions OIDC signature, audience, repository, owner, workflow path, and event claims are validated; no static trigger secret is stored.
- Scheduler: 15-minute GitHub Actions schedule is included; scheduled events activate after merge to the default branch.
- Feed correction: collector uses the USD quote embedded in CoinMarketCap's public listings response and makes one request per poll. It no longer calls the separate keyless simple-price endpoint that omitted BTC.
- Cloudflare preview: manual preview build `bb68fe92-a562-4ff5-9d34-800962ecb0ed` completed successfully with `npx wrangler preview --config cloudflare/monitor/wrangler.toml`. Preview URL: `https://feat-cloudflare-top10-monitor-20261228-open-trade-app.tanauancharles1.workers.dev`. The preview intentionally has no D1 binding; do not attach the production D1 database to an untrusted preview. A separate preview D1 database would be needed for data-backed preview testing.
- Production ingestion: pending. A successful 10-asset production snapshot has not yet been verified.
- Execution boundary: public market data only; no exchange account API keys, wallet signing, order placement, transfers, or reward claims.
- Existing integrations and credentials: left unchanged.
- Runtime policy: Cloudflare Worker + existing D1 and GitHub-hosted Actions only; no Cloud Run, Railway, or paid runtime fallback.
- PR #191 remains open/draft pending a fresh Cloudflare GitHub check after the preview build configuration correction and a verified production ingestion snapshot.
