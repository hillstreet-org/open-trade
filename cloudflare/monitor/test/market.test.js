import test from "node:test";
import assert from "node:assert/strict";
import { fetchCmcTopTen, mergeListingsWithQuotes, normalizeTopTen } from "../market.js";

const observedAt = "2026-12-28T12:00:00.000Z";

function asset(id, rank, symbol, price) {
  return {
    id,
    cmc_rank: rank,
    symbol,
    name: `Asset ${symbol}`,
    slug: symbol.toLowerCase(),
    quote: {
      USD: {
        price,
        market_cap: 1000000,
        volume_24h: 25000,
        percent_change_1h: 0.2,
        percent_change_24h: -1.1,
        percent_change_7d: 2.5,
        last_updated: observedAt,
      },
    },
  };
}

const tenAssets = Array.from({ length: 10 }, (_, i) => asset(i + 1, i + 1, `T${i + 1}`, i + 10));
const tenAssetsV3 = tenAssets.map(({ quote, ...rest }) => ({
  ...rest,
  quote: [{ symbol: "USD", ...quote.USD }],
}));

test("normalizes exactly ten valid ranked assets with V3 array-shaped USD quotes", () => {
  const rows = normalizeTopTen(tenAssetsV3, observedAt);
  assert.equal(rows.length, 10);
  assert.equal(rows[0].cmc_id, 1);
  assert.equal(rows[0].symbol, "T1");
  assert.equal(rows[0].price_usd, 10);
  assert.equal(rows[0].market_cap_usd, 1000000);
  assert.equal(rows[0].volume_24h_usd, 25000);
  assert.equal(rows[0].observed_at, observedAt);
});

test("continues to normalize legacy object-shaped USD quotes", () => {
  const rows = normalizeTopTen(tenAssets, observedAt);
  assert.equal(rows.length, 10);
  assert.equal(rows[0].price_usd, 10);
});

test("rejects an incomplete top-ten response", () => {
  assert.throws(() => normalizeTopTen(tenAssetsV3.slice(0, 9), observedAt), /INCOMPLETE/);
});

test("rejects duplicate CoinMarketCap IDs", () => {
  const duplicate = [...tenAssetsV3];
  duplicate[9] = { ...tenAssetsV3[9], id: 1, cmc_rank: 10, symbol: "DUP" };
  assert.throws(() => normalizeTopTen(duplicate, observedAt), /DUPLICATE/);
});

test("rejects zero or invalid prices", () => {
  const invalid = [...tenAssetsV3];
  invalid[0] = { ...tenAssetsV3[0], quote: [{ symbol: "USD", price: 0 }] };
  assert.throws(() => normalizeTopTen(invalid, observedAt), /DATA_INVALID/);
});

test("reports degraded health when the most recent collection failed", async () => {
  const { deriveHealthStatus } = await import("../market.js");
  assert.equal(deriveHealthStatus({ status: "degraded" }), "degraded");
});

test("reports starting health before the first collection", async () => {
  const { deriveHealthStatus } = await import("../market.js");
  assert.equal(deriveHealthStatus(null), "starting");
});

test("accepts CoinMarketCap success code as a number or string", async () => {
  const { assertCmcSuccess } = await import("../market.js");
  assert.doesNotThrow(() => assertCmcSuccess({ error_code: 0 }));
  assert.doesNotThrow(() => assertCmcSuccess({ error_code: "0" }));
});

test("rejects non-zero CoinMarketCap API status", async () => {
  const { assertCmcSuccess } = await import("../market.js");
  assert.throws(() => assertCmcSuccess({ error_code: 100 }), /CMC_API_100/);
});

test("skips a duplicate ingest inside the cooldown window", async () => {
  const { shouldSkipIngest } = await import("../market.js");
  const now = Date.parse("2026-12-28T12:15:00.000Z");
  assert.equal(shouldSkipIngest({ observed_at: "2026-12-28T12:10:00.000Z" }, now), true);
});

test("allows ingest after the cooldown window", async () => {
  const { shouldSkipIngest } = await import("../market.js");
  const now = Date.parse("2026-12-28T12:15:00.000Z");
  assert.equal(shouldSkipIngest({ observed_at: "2026-12-28T12:00:00.000Z" }, now), false);
});

test("merges symbol-keyed public simple-price quotes into top-ten listings", () => {
  const prices = Object.fromEntries(tenAssets.map((item) => [item.symbol, {
    symbol: item.symbol,
    price: item.quote.USD.price,
    last_updated: observedAt,
  }]));
  const merged = mergeListingsWithQuotes(tenAssets, prices);
  assert.equal(merged.length, 10);
  assert.equal(merged[0].quote.USD.price, 10);
  assert.equal(normalizeTopTen(merged, observedAt).length, 10);
});

test("merges array-shaped simple-price responses", () => {
  const prices = tenAssets.map((item) => ({
    symbol: item.symbol,
    quote: { USD: { price: item.quote.USD.price } },
  }));
  const merged = mergeListingsWithQuotes(tenAssets, prices);
  assert.equal(merged[9].quote.USD.price, 19);
});

test("rejects a missing simple-price quote rather than storing a zero price", () => {
  assert.throws(() => mergeListingsWithQuotes(tenAssets, {}), /CMC_PRICE_MISSING/);
});

test("fetches top ten once and uses V3 array-shaped USD quotes embedded in listings", async () => {
  let calls = 0;
  const response = {
    ok: true,
    json: async () => ({ status: { error_code: "0" }, data: tenAssetsV3 }),
  };
  const rows = await fetchCmcTopTen(async (url, options) => {
    calls += 1;
    assert.match(url, /listings\/latest/);
    assert.equal(options.headers.accept, "application/json");
    return response;
  }, observedAt);
  assert.equal(calls, 1);
  assert.equal(rows.length, 10);
  assert.equal(rows[0].symbol, "T1");
  assert.equal(rows[0].price_usd, 10);
});

test("does not call a second price endpoint when listing data is incomplete", async () => {
  let calls = 0;
  await assert.rejects(fetchCmcTopTen(async () => {
    calls += 1;
    return { ok: true, json: async () => ({ status: { error_code: 0 }, data: tenAssetsV3.slice(0, 9) }) };
  }, observedAt), /CMC_TOP10_INCOMPLETE/);
  assert.equal(calls, 1);
});
