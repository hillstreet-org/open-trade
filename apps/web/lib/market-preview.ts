// Public market preview for the landing page.
// Data source: Binance public REST endpoints only (no keys, no signing).
// Any failure degrades to `source: "unavailable"` so the landing page
// never breaks and never invents prices.

export type PreviewSymbol = {
  symbol: string;
  price: string;
  changePct: string;
  positive: boolean;
};

export type MarketPreview = {
  source: "binance-public" | "unavailable";
  symbols: PreviewSymbol[];
  btcClose: number[];
};

type FetchFn = (url: string, init?: RequestInit) => Promise<Response>;

const TICKER_URL =
  "https://api.binance.com/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT%22,%22ETHUSDT%22,%22SOLUSDT%22%5D";
const KLINES_URL =
  "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1h&limit=48";

export function formatUsd(value: string | number): string {
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function buildSparklinePoints(
  closes: number[],
  width: number,
  height: number,
): { x: number; y: number }[] {
  if (closes.length === 0) return [];
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = max - min;
  return closes.map((close, i) => ({
    x: closes.length === 1 ? 0 : (i / (closes.length - 1)) * width,
    y: span === 0 ? height / 2 : height - ((close - min) / span) * height,
  }));
}

export async function getMarketPreview(
  fetchFn: FetchFn = (url, init) =>
    fetch(url, { ...init, signal: AbortSignal.timeout(4000), cache: "no-store" }),
): Promise<MarketPreview> {
  try {
    const [tickerRes, klinesRes] = await Promise.all([
      fetchFn(TICKER_URL),
      fetchFn(KLINES_URL),
    ]);
    if (!tickerRes.ok || !klinesRes.ok) throw new Error("public API non-200");
    const tickers = (await tickerRes.json()) as Array<{
      symbol: string;
      lastPrice: string;
      priceChangePercent: string;
    }>;
    const klines = (await klinesRes.json()) as unknown[][];
    const symbols: PreviewSymbol[] = tickers.map((t) => {
      const change = Number(t.priceChangePercent);
      return {
        symbol: t.symbol,
        price: formatUsd(t.lastPrice),
        changePct: `${change >= 0 ? "+" : ""}${change.toFixed(2)}%`,
        positive: change >= 0,
      };
    });
    const btcClose = klines
      .map((row) => Number(row[4]))
      .filter((n) => Number.isFinite(n));
    return { source: "binance-public", symbols, btcClose };
  } catch {
    return { source: "unavailable", symbols: [], btcClose: [] };
  }
}
