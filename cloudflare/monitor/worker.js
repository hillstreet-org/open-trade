import { WorkflowEntrypoint } from "cloudflare:workers";
import { assertCmcSuccess, deriveHealthStatus, mergeListingsWithQuotes, normalizeTopTen, shouldSkipIngest } from "./market.js";
import { verifyGitHubActionsOidcToken } from "./auth.js";

const CMC_LISTINGS_URL =
  "https://pro-api.coinmarketcap.com/public-api/v3/cryptocurrency/listings/latest?start=1&limit=10&convert=USD";
const CMC_SIMPLE_PRICE_URL = "https://pro-api.coinmarketcap.com/public-api/v2/simple/price";
const SOURCE = "coinmarketcap-keyless";
const MAX_HISTORY = 500;
const GITHUB_REPOSITORY = "hillstreet-org/open-trade";
const GITHUB_REPOSITORY_ID = "1460415616";
const GITHUB_OWNER = "hillstreet-org";
const GITHUB_OWNER_ID = "362638706";
const GITHUB_WORKFLOW_FILE = ".github/workflows/market-monitor.yml";

const headers = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Content-Type",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
};

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers });
}

async function fetchTopTen() {
  const listingsResponse = await fetch(CMC_LISTINGS_URL, {
    headers: { accept: "application/json" },
    cf: { cacheTtl: 0, cacheEverything: false },
  });
  if (!listingsResponse.ok) throw new Error(`CMC_LISTINGS_HTTP_${listingsResponse.status}`);

  const listingsPayload = await listingsResponse.json();
  assertCmcSuccess(listingsPayload?.status);
  if (!Array.isArray(listingsPayload?.data) || listingsPayload.data.length !== 10) {
    throw new Error("CMC_TOP10_INCOMPLETE");
  }

  const symbols = listingsPayload.data.map((asset) => String(asset.symbol || "").toUpperCase());
  if (symbols.some((symbol) => !symbol)) throw new Error("CMC_TOP10_SYMBOL_MISSING");
  const priceUrl = new URL(CMC_SIMPLE_PRICE_URL);
  priceUrl.searchParams.set("symbol", symbols.join(","));
  priceUrl.searchParams.set("convert", "USD");

  const priceResponse = await fetch(priceUrl.toString(), {
    headers: { accept: "application/json" },
    cf: { cacheTtl: 0, cacheEverything: false },
  });
  if (!priceResponse.ok) throw new Error(`CMC_SIMPLE_PRICE_HTTP_${priceResponse.status}`);

  const pricePayload = await priceResponse.json();
  assertCmcSuccess(pricePayload?.status);
  const observedAt = new Date().toISOString();
  const merged = mergeListingsWithQuotes(listingsPayload.data, pricePayload.data);
  return normalizeTopTen(merged, observedAt);
}

async function persistSnapshot(db, rows) {
  const statements = [];
  for (const row of rows) {
    statements.push(
      db.prepare(
        `INSERT INTO monitor_assets
          (cmc_id, symbol, name, slug, cmc_rank, updated_at)
         VALUES (?, ?, ?, ?, ?, ?)
         ON CONFLICT(cmc_id) DO UPDATE SET
          symbol=excluded.symbol,
          name=excluded.name,
          slug=excluded.slug,
          cmc_rank=excluded.cmc_rank,
          updated_at=excluded.updated_at`,
      ).bind(row.cmc_id, row.symbol, row.name, row.slug, row.cmc_rank, row.observed_at),
    );
    statements.push(
      db.prepare(
        `INSERT INTO monitor_snapshots
          (id, cmc_id, symbol, name, cmc_rank, price_usd, market_cap_usd,
           volume_24h_usd, percent_change_1h, percent_change_24h,
           percent_change_7d, last_updated, observed_at, source)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      ).bind(
        crypto.randomUUID(), row.cmc_id, row.symbol, row.name, row.cmc_rank,
        row.price_usd, row.market_cap_usd, row.volume_24h_usd,
        row.percent_change_1h, row.percent_change_24h, row.percent_change_7d,
        row.last_updated, row.observed_at, SOURCE,
      ),
    );
  }
  statements.push(
    db.prepare(
      `INSERT INTO monitor_runs (id, status, observed_at, asset_count, error)
       VALUES (?, 'ok', ?, ?, NULL)`,
    ).bind(crypto.randomUUID(), rows[0].observed_at, rows.length),
  );

  const now = new Date();
  if (now.getUTCHours() === 0 && now.getUTCMinutes() < 15) {
    statements.push(
      db.prepare(
        `DELETE FROM monitor_snapshots
         WHERE julianday(observed_at) < julianday('now', '-90 days')`,
      ),
    );
    statements.push(
      db.prepare(
        `DELETE FROM monitor_runs
         WHERE julianday(observed_at) < julianday('now', '-30 days')`,
      ),
    );
  }
  await db.batch(statements);
  return { ok: true, asset_count: rows.length, observed_at: rows[0].observed_at };
}

async function recordFailure(db, error) {
  const message = String(error?.message || error || "unknown failure").slice(0, 300);
  await db.prepare(
    `INSERT INTO monitor_runs (id, status, observed_at, asset_count, error)
     VALUES (?, 'degraded', ?, 0, ?)`,
  ).bind(crypto.randomUUID(), new Date().toISOString(), message).run();
}

export class MarketMonitorWorkflow extends WorkflowEntrypoint {
  async run(_event, step) {
    try {
      return await step.do(
        "fetch-validate-and-store-top10",
        {
          retries: { limit: 3, delay: "30 seconds", backoff: "exponential" },
          timeout: "2 minutes",
        },
        async () => {
          const rows = await fetchTopTen();
          return await persistSnapshot(this.env.DB, rows);
        },
      );
    } catch (error) {
      await step.do("record-degraded-run", async () => {
        await recordFailure(this.env.DB, error);
        return { ok: false };
      });
      return { ok: false, status: "degraded" };
    }
  }
}

async function getLatest(db) {
  const result = await db.prepare(
    `SELECT cmc_id, symbol, name, cmc_rank, price_usd, market_cap_usd,
            volume_24h_usd, percent_change_1h, percent_change_24h,
            percent_change_7d, last_updated, observed_at
     FROM monitor_snapshots
     WHERE observed_at = (SELECT MAX(observed_at) FROM monitor_snapshots)
     ORDER BY cmc_rank ASC`,
  ).all();
  return result.results || [];
}

async function triggerIngest(request, env) {
  const authorization = request.headers.get("Authorization") || "";
  const token = authorization.startsWith("Bearer ") ? authorization.slice(7) : "";
  if (!token) return json({ error: "unauthorized" }, 401);

  try {
    await verifyGitHubActionsOidcToken(token, {
      audience: "open-trade-monitor",
      repository: GITHUB_REPOSITORY,
      repositoryId: GITHUB_REPOSITORY_ID,
      owner: GITHUB_OWNER,
      ownerId: GITHUB_OWNER_ID,
      workflowFile: GITHUB_WORKFLOW_FILE,
    });
  } catch (_error) {
    return json({ error: "unauthorized" }, 401);
  }

  const lastRun = await env.DB.prepare(
    `SELECT status, observed_at, asset_count, error
     FROM monitor_runs ORDER BY observed_at DESC LIMIT 1`,
  ).first();
  if (shouldSkipIngest(lastRun)) {
    return json({ ok: true, skipped: true, reason: "cooldown", last_run: lastRun }, 202);
  }

  try {
    const rows = await fetchTopTen();
    return json(await persistSnapshot(env.DB, rows));
  } catch (error) {
    await recordFailure(env.DB, error);
    return json({ ok: false, status: "degraded", reason: "market_data_provider_unavailable" }, 502);
  }
}

async function handleRequest(request, env) {
  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers });
  const url = new URL(request.url);
  if (request.method === "POST" && url.pathname === "/api/v1/ingest") {
    return triggerIngest(request, env);
  }
  if (request.method !== "GET") return json({ error: "method_not_allowed", read_only: true }, 405);

  if (url.pathname === "/" || url.pathname === "/health") {
    const last = await env.DB.prepare(
      `SELECT status, observed_at, asset_count, error
       FROM monitor_runs ORDER BY observed_at DESC LIMIT 1`,
    ).first();
    return json({ service: "open-trade-monitor", status: deriveHealthStatus(last), read_only: true, last_run: last || null });
  }

  if (url.pathname === "/api/v1/markets") {
    const markets = await getLatest(env.DB);
    return json({ source: SOURCE, quote_currency: "USD", count: markets.length, read_only: true, markets });
  }

  if (url.pathname === "/api/v1/history") {
    const symbol = String(url.searchParams.get("symbol") || "").trim().toUpperCase();
    if (!/^[A-Z0-9]{2,16}$/.test(symbol)) return json({ error: "valid_symbol_required" }, 400);
    const requested = Number(url.searchParams.get("limit") || 100);
    const limit = Number.isInteger(requested) ? Math.min(MAX_HISTORY, Math.max(1, requested)) : 100;
    const result = await env.DB.prepare(
      `SELECT cmc_id, symbol, name, cmc_rank, price_usd, market_cap_usd,
              volume_24h_usd, percent_change_1h, percent_change_24h,
              percent_change_7d, last_updated, observed_at
       FROM monitor_snapshots WHERE symbol = ?
       ORDER BY observed_at DESC LIMIT ?`,
    ).bind(symbol, limit).all();
    return json({ symbol, count: result.results?.length || 0, read_only: true, history: result.results || [] });
  }

  if (url.pathname === "/api/v1/runs") {
    const requested = Number(url.searchParams.get("limit") || 20);
    const limit = Number.isInteger(requested) ? Math.min(100, Math.max(1, requested)) : 20;
    const result = await env.DB.prepare(
      `SELECT status, observed_at, asset_count, error
       FROM monitor_runs ORDER BY observed_at DESC LIMIT ?`,
    ).bind(limit).all();
    return json({ count: result.results?.length || 0, read_only: true, runs: result.results || [] });
  }

  if (url.pathname === "/api/v1/paper-mode") {
    return json({ mode: "paper", live_execution: false, exchange_credentials_used: false, note: "The existing Open Trade simulation engine remains separate; this Worker only supplies read-only market data." });
  }

  return json({ error: "not_found" }, 404);
}

export default {
  async fetch(request, env) {
    try {
      return await handleRequest(request, env);
    } catch (_error) {
      return json({ error: "internal_error", read_only: true }, 500);
    }
  },
};