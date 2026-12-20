"use client";

import { MarketSwap } from "@/components/market-swap";
import { RefreshCw, Wifi, WifiOff } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, money, pct, php, tone } from "@/lib/format";
import type { Candle, MarketOverview } from "@/lib/types";

// Binance-style ranges. "1y" and "max" are resolved to a candle interval and a
// limit that reaches back to the pair's earliest available data.
const RANGES = [
  { key: "1d", label: "1D", interval: "15m", limit: 96 },
  { key: "1w", label: "1W", interval: "1h", limit: 168 },
  { key: "1m", label: "1M", interval: "4h", limit: 180 },
  { key: "1y", label: "1Y", interval: "1d", limit: 365 },
  { key: "max", label: "MAX", interval: "1w", limit: 1000 },
] as const;

type RangeKey = (typeof RANGES)[number]["key"];

function Sparkline({ candles }: { candles: Candle[] }) {
  if (candles.length < 2) return <div className="h-16" />;
  const closes = candles.map((c) => Number(c.close));
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = max - min || 1;
  const w = 240;
  const h = 56;
  const pts = closes
    .map((c, i) => `${(i / (closes.length - 1)) * w},${h - ((c - min) / span) * h}`)
    .join(" ");
  const up = closes[closes.length - 1] >= closes[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-14 w-full" preserveAspectRatio="none">
      <polyline
        points={pts}
        fill="none"
        stroke={up ? "#4ade80" : "#f87171"}
        strokeWidth="1.5"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

export default function MarketPage() {
  const [data, setData] = useState<MarketOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [range, setRange] = useState<RangeKey>("1w");
  const [fxBusy, setFxBusy] = useState(false);
  const [series, setSeries] = useState<Record<string, Candle[]>>({});
  const active = RANGES.find((r) => r.key === range) ?? RANGES[1];
  const interval = active.interval;
  const limit = active.limit;

  const load = useCallback(async () => {
    try {
      const overview = await api.marketOverview();
      setData(overview);
      setError(null);
      const entries = await Promise.all(
        overview.tickers.map(async (t) => {
          try {
            return [t.symbol, await api.candles(t.symbol, interval, limit)] as const;
          } catch {
            return [t.symbol, []] as const;
          }
        }),
      );
      setSeries(Object.fromEntries(entries));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [interval, limit]);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(id);
  }, [load]);

  // Ask the API to re-quote immediately, then fold the fresh rate into the
  // overview so the card and its "Observed" line update at once.
  const refreshFx = useCallback(async () => {
    setFxBusy(true);
    try {
      const fx = await api.marketFx(true);
      setData((prev) => (prev ? { ...prev, fx: { ...prev.fx, ...fx } } : prev));
    } catch {
      /* a failed manual refresh leaves the last known rate on screen */
    } finally {
      setFxBusy(false);
    }
  }, []);

  const status = data?.status;
  const offline = data?.tickers.some((t) => t.source === "offline-reference");

  return (
    <Shell>
      <PageHeader
        title="Market Overview"
        description="Public Binance spot data for the tracked markets. Prices are real market data; every position and balance built on them is simulated."
        actions={
          <>
            <div className="flex rounded-lg border border-ink-700 p-0.5">
              {RANGES.map((r) => (
                <button
                  key={r.key}
                  onClick={() => setRange(r.key)}
                  className={`rounded-md px-2 py-1 text-2xs font-medium ${
                    range === r.key ? "bg-ink-700 text-slate-100" : "text-slate-500"
                  }`}
                >
                  {r.label}
                </button>
              ))}
            </div>
            <button className="btn" onClick={() => void load()}>
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
          </>
        }
      />

      {loading && !data ? (
        <Panel>
          <Loading label="Loading market data" />
        </Panel>
      ) : error && !data ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <MarketSwap symbols={data?.tickers.map((ticker) => ticker.symbol) ?? []} />
          {status && (
            <div
              className={`flex flex-wrap items-center gap-3 rounded-xl border px-4 py-2.5 text-xs ${
                status.level === "live"
                  ? "border-accent/25 bg-accent/5 text-accent"
                  : status.level === "offline"
                    ? "border-danger/25 bg-danger/5 text-danger"
                    : "border-warn/25 bg-warn/5 text-warn"
              }`}
            >
              {status.level === "live" ? (
                <Wifi className="h-3.5 w-3.5" />
              ) : (
                <WifiOff className="h-3.5 w-3.5" />
              )}
              <span className="font-medium uppercase tracking-wide">{status.level}</span>
              <span className="text-slate-400">{status.message}</span>
              <span className="ml-auto flex flex-wrap gap-3 text-2xs text-slate-500">
                <span>WS {status.ws_connected ? "connected" : "down"}</span>
                <span>REST {status.rest_healthy ? "healthy" : "failing"}</span>
                <span>last tick {ago(status.last_tick_at)}</span>
                <span>weight left {status.rate_limit_remaining}</span>
              </span>
            </div>
          )}

          {offline && (
            <div className="rounded-xl border border-warn/30 bg-warn/5 px-4 py-2.5 text-xs leading-relaxed text-warn">
              The exchange is unreachable from this server, so the prices below come from a
              deterministic offline reference feed. They are <strong>not live market prices</strong> and
              must not be used for any real decision.
            </div>
          )}

          <div className="grid gap-4 md:grid-cols-3">
            {data?.tickers.map((t) => (
              <Panel key={t.symbol} className="overflow-hidden">
                <div className="flex items-start justify-between px-4 pt-3">
                  <div>
                    <p className="text-sm font-semibold text-slate-100">{t.display_symbol}</p>
                    <p className="text-2xs text-slate-500">{t.symbol}</p>
                  </div>
                  <Badge tone={t.source === "offline-reference" ? "warn" : "good"}>
                    {t.source === "offline-reference" ? "offline" : "live"}
                  </Badge>
                </div>
                <div className="px-4 pt-2">
                  <p className="num text-2xl font-semibold tracking-tight text-slate-100">
                    ${money(t.last_price, Number(t.last_price) < 10 ? 4 : 2)}
                  </p>
                  <p className={`num mt-0.5 text-xs ${tone(t.price_change_percent)}`}>
                    {pct(t.price_change_percent)} · {money(t.price_change, 2)} USDT
                  </p>
                </div>
                <div className="px-2">
                  <Sparkline candles={series[t.symbol] ?? []} />
                </div>
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 border-t border-ink-700/60 px-4 py-3 text-2xs">
                  <div>
                    <dt className="text-slate-600">24h high</dt>
                    <dd className="num text-slate-300">{money(t.high_24h, 2)}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-600">24h low</dt>
                    <dd className="num text-slate-300">{money(t.low_24h, 2)}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-600">24h volume</dt>
                    <dd className="num text-slate-300">{money(t.volume_24h, 0)}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-600">Quote volume</dt>
                    <dd className="num text-slate-300">{money(t.quote_volume_24h, 0)}</dd>
                  </div>
                </dl>
              </Panel>
            ))}
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel
              title="FX reference"
              subtitle="PHP per USDT, with the time it was observed"
              className="lg:col-span-1"
            >
              {data && (
                <div className="space-y-2">
                  <div className="flex items-baseline justify-between gap-2">
                    <p className="num text-2xl font-semibold text-slate-100">
                      ₱{money(data.fx.php_per_usdt, 2)}
                    </p>
                    <button
                      onClick={() => void refreshFx()}
                      disabled={fxBusy}
                      title="Re-quote now"
                      className="rounded-md border border-ink-700 p-1 text-slate-500 transition hover:text-slate-200 disabled:opacity-40"
                    >
                      <RefreshCw className={`h-3 w-3 ${fxBusy ? "animate-spin" : ""}`} />
                    </button>
                  </div>
                  <p className="text-2xs text-slate-500">per 1 USDT</p>
                  <div className="space-y-1 border-t border-ink-700/60 pt-2 text-2xs">
                    <p className="flex justify-between">
                      <span className="text-slate-600">Source</span>
                      <span className="text-slate-400">{data.fx.source}</span>
                    </p>
                    <p className="flex justify-between">
                      <span className="text-slate-600">Observed</span>
                      <span className="text-slate-400">{ago(data.fx.observed_at)}</span>
                    </p>
                    <p className="flex justify-between">
                      <span className="text-slate-600">Live quote</span>
                      <span className={data.fx.is_live ? "text-accent" : "text-warn"}>
                        {data.fx.is_live ? "yes" : "indicative"}
                      </span>
                    </p>
                    <p className="flex justify-between">
                      <span className="text-slate-600">Auto-refresh</span>
                      <span className="text-slate-400">
                        {data.fx.stale ? "stale" : "fresh"}
                      </span>
                    </p>
                  </div>
                  <p className="text-2xs leading-relaxed text-slate-600">{data.fx.note}</p>
                  <p className="text-2xs leading-relaxed text-slate-600">
                    Quoted from a public, keyless endpoint and refreshed automatically, so the
                    rate and its timestamp move on their own. The page polls every 30s.
                  </p>
                </div>
              )}
            </Panel>

            <Panel
              title="Data quality gate"
              subtitle="Every series is scored before it can feed a backtest"
              className="lg:col-span-2"
            >
              <QualityTable interval={interval} />
            </Panel>
          </div>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}

function QualityTable({ interval }: { interval: string }) {
  const [rows, setRows] = useState<
    { symbol: string; score: string; passed: boolean; gap_count: number; issues: string[] }[] | null
  >(null);

  useEffect(() => {
    api
      .quality(interval)
      .then(setRows)
      .catch(() => setRows([]));
  }, [interval]);

  if (rows === null) return <Loading label="Scoring series" />;
  if (rows.length === 0)
    return (
      <Empty
        title="No quality reports yet"
        body="Quality is scored the first time a candle series is loaded for a symbol and interval."
      />
    );

  return (
    <table className="w-full">
      <thead>
        <tr className="border-b border-ink-700/60">
          <th className="th">Symbol</th>
          <th className="th">Score</th>
          <th className="th">Gaps</th>
          <th className="th">Status</th>
          <th className="th">Issues</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.symbol} className="border-b border-ink-800/60 last:border-0">
            <td className="td font-medium text-slate-200">{r.symbol}</td>
            <td className="td num">{Number(r.score).toFixed(3)}</td>
            <td className="td num">{r.gap_count}</td>
            <td className="td">
              <Badge tone={r.passed ? "good" : "bad"}>{r.passed ? "pass" : "fail"}</Badge>
            </td>
            <td className="td text-2xs text-slate-500">
              {r.issues.length ? r.issues.join("; ") : "clean"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
