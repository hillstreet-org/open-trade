function finiteOrNull(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function usdQuote(asset) {
  const quote = asset?.quote;
  if (Array.isArray(quote)) {
    return quote.find((item) => String(item?.symbol || "").toUpperCase() === "USD") || null;
  }
  return quote?.USD || null;
}

export function normalizeTopTen(data, observedAt) {
  if (!Array.isArray(data) || data.length !== 10) {
    throw new Error("CMC_TOP10_INCOMPLETE");
  }

  const rows = data.map((asset) => {
    const quote = usdQuote(asset);
    const price = finiteOrNull(quote?.price);
    const id = Number(asset?.id);
    const rank = Number(asset?.cmc_rank);
    if (!Number.isInteger(id) || id < 1 || !Number.isInteger(rank) || rank < 1) {
      throw new Error("CMC_ASSET_ID_OR_RANK_INVALID");
    }
    if (!asset?.symbol || !asset?.name || price === null || price <= 0) {
      throw new Error(`CMC_ASSET_DATA_INVALID_${id}`);
    }
    return {
      cmc_id: id,
      symbol: String(asset.symbol).toUpperCase(),
      name: String(asset.name),
      slug: String(asset.slug || ""),
      cmc_rank: rank,
      price_usd: price,
      market_cap_usd: finiteOrNull(quote?.market_cap),
      volume_24h_usd: finiteOrNull(quote?.volume_24h),
      percent_change_1h: finiteOrNull(quote?.percent_change_1h),
      percent_change_24h: finiteOrNull(quote?.percent_change_24h),
      percent_change_7d: finiteOrNull(quote?.percent_change_7d),
      last_updated: quote?.last_updated || asset?.last_updated || observedAt,
      observed_at: observedAt,
    };
  });

  const ids = new Set(rows.map((row) => row.cmc_id));
  if (ids.size !== 10) throw new Error("CMC_TOP10_DUPLICATE_IDS");
  return rows;
}

export async function fetchCmcTopTen(fetcher = fetch, observedAt = new Date().toISOString()) {
  const endpoint = "https://pro-api.coinmarketcap.com/public-api/v3/cryptocurrency/listings/latest?start=1&limit=10&convert=USD";
  const response = await fetcher(endpoint, {
    headers: { accept: "application/json" },
    cf: { cacheTtl: 0, cacheEverything: false },
  });
  if (!response.ok) throw new Error(`CMC_LISTINGS_HTTP_${response.status}`);
  const payload = await response.json();
  assertCmcSuccess(payload?.status);
  if (!Array.isArray(payload?.data) || payload.data.length !== 10) {
    throw new Error("CMC_TOP10_INCOMPLETE");
  }
  return normalizeTopTen(payload.data, observedAt);
}

export function deriveHealthStatus(lastRun) {
  if (!lastRun) return "starting";
  return lastRun.status === "ok" ? "ok" : "degraded";
}

export function assertCmcSuccess(status) {
  const code = Number(status?.error_code);
  if (!Number.isFinite(code) || code !== 0) {
    throw new Error(`CMC_API_${status?.error_code ?? "UNKNOWN"}`);
  }
}

export function shouldSkipIngest(lastRun, now = Date.now(), minimumIntervalMs = 10 * 60 * 1000) {
  if (!lastRun?.observed_at) return false;
  const previous = Date.parse(lastRun.observed_at);
  return Number.isFinite(previous) && now - previous < minimumIntervalMs;
}

export function mergeListingsWithQuotes(listings, priceData) {
  if (!Array.isArray(listings) || listings.length !== 10) {
    throw new Error("CMC_TOP10_INCOMPLETE");
  }

  const entries = Array.isArray(priceData)
    ? priceData.map((item) => [item?.symbol, item])
    : Object.entries(priceData || {});
  const quoteBySymbol = new Map();

  for (const [key, value] of entries) {
    const symbol = String(value?.symbol || key || "").toUpperCase();
    const quote = value?.quote?.USD || value?.USD || value?.quote?.usd ||
      (value?.price !== undefined ? value : null);
    if (symbol && quote) quoteBySymbol.set(symbol, quote);
  }

  return listings.map((asset) => {
    const symbol = String(asset?.symbol || "").toUpperCase();
    const quote = quoteBySymbol.get(symbol);
    if (!quote) throw new Error(`CMC_PRICE_MISSING_${symbol || "UNKNOWN"}`);
    return { ...asset, quote: { USD: quote } };
  });
}
