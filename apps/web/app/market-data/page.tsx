"use client";

import { Activity, Database, Eye, RefreshCw, Wifi } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, money, pct, qty, tone, when } from "@/lib/format";
import type {
  CandlesResponse,
  CoverageResponse,
  FreshnessResponse,
  MarketDataHealth,
  MarketPricesResponse,
} from "@/lib/types-readonly";

const SYMBOLS = "BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,LINKUSDT,AVAXUSDT,LTCUSDT,DOTUSDT";
const INTERVALS = "1h,4h,1d";

function statusTone(status: string): "good" | "warn" | "bad" | "neutral" {
  if (status === "healthy" || status === "fresh") return "good";
  if (status === "degraded") return "warn";
  if (status === "stale" || status === "offline") return "bad";
  return "neutral";
}

export default function MarketDataPage() {
  const [health, setHealth] = useState<MarketDataHealth | null>(null);
  const [prices, setPrices] = useState<MarketPricesResponse | null>(null);
  const [coverage, setCoverage] = useState<CoverageResponse | null>(null);
  const [freshness, setFreshness] = useState<FreshnessResponse | null>(null);
  const [candles, setCandles] = useState<CandlesResponse | null>(null);
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [interval, setInterval] = useState("1h");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [h, p, c, f] = await Promise.all([
        api.marketDataHealth(),
        api.marketDataPrices(SYMBOLS),
        api.marketDataCoverage(),
        api.marketDataFreshness(SYMBOLS, INTERVALS),
      ]);
      setHealth(h);
      setPrices(p);
      setCoverage(c);
      setFreshness(f);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadCandles = useCallback(async () => {
    try {
      setCandles(await api.marketDataCandles(symbol, interval, 120));
    } catch {
      setCandles(null);
    }
  }, [symbol, interval]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void loadCandles();
  }, [loadCandles]);

  return (
    <Shell>
      <PageHeader
        title="Market Data"
        description="Public Binance market data from data-api.binance.vision. No API key, no account endpoint, no order path — this connector can only read public prices and candles."
        actions={
          <button className="btn" onClick={() => void load()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-info/30 bg-info/10 px-3 py-2">
        <Eye className="h-3.5 w-3.5 shrink-0 text-info" />
        <span className="text-2xs font-semibold uppercase tracking-wide text-info">Read-only</span>
        <span className="text-2xs leading-relaxed text-slate-400">
          Public endpoints only. No credential is held, so no order, transfer, withdrawal or product
          subscription is possible from this integration.
        </span>
      </div>

      {error && <Panel><ErrorState message={error} onRetry={() => void load()} /></Panel>}

      {loading && !health && <Panel><Loading label="Contacting public market data" /></Panel>}

      {health && (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Connector status"
              value={<Badge tone={statusTone(health.status)}>{health.status}</Badge>}
              hint={health.reachable ? "public endpoint reachable" : "public endpoint unreachable"}
            />
            <Stat
              label="Last success"
              value={ago(health.last_success_at)}
              hint={health.last_success_at ? when(health.last_success_at) : "no successful call yet"}
            />
            <Stat
              label="Consecutive failures"
              value={health.consecutive_failures}
              tone={health.consecutive_failures > 0 ? "text-danger" : "text-slate-100"}
              hint={`${health.retries} retries · ${health.rate_limit_waits} rate-limit waits`}
            />
            <Stat
              label="Requests"
              value={health.requests}
              hint={`${health.errors} errors recorded`}
            />
          </div>

          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Panel title="Data source" subtitle="Attribution for every row this page shows">
              <dl className="space-y-2 text-xs">
                <div className="flex items-start justify-between gap-3">
                  <dt className="text-slate-500">REST base</dt>
                  <dd className="num break-all text-right text-slate-300">{health.rest_base}</dd>
                </div>
                <div className="flex items-start justify-between gap-3">
                  <dt className="text-slate-500">WebSocket base</dt>
                  <dd className="num break-all text-right text-slate-300">{health.ws_base}</dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-slate-500">Credentials required</dt>
                  <dd>
                    <Badge tone={health.credentials_required ? "warn" : "good"}>
                      {health.credentials_required ? "yes" : "no"}
                    </Badge>
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-slate-500">Read-only</dt>
                  <dd><Badge tone="good">{health.read_only ? "enforced" : "no"}</Badge></dd>
                </div>
              </dl>
            </Panel>

            <Panel title="Freshness" subtitle="Age of the newest stored candle per series">
              {!freshness || freshness.reports.length === 0 ? (
                <Empty
                  icon={<Database className="h-5 w-5" />}
                  title="No series stored yet"
                  body="Candle ingestion has not written any rows for these symbols. The scheduled candle job fills them; until then freshness cannot be evaluated."
                />
              ) : (
                <div className="space-y-1.5">
                  {freshness.reports.map((r) => (
                    <div
                      key={`${r.symbol}-${r.interval}`}
                      className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <span className="num text-xs text-slate-300">
                        {r.symbol} · {r.interval}
                      </span>
                      <span className="flex items-center gap-2">
                        <span className="text-2xs text-slate-500">
                          {r.age_seconds === null ? "no data" : `${Math.round(r.age_seconds / 60)}m old`}
                        </span>
                        <Badge tone={statusTone(r.status)}>{r.status}</Badge>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <Panel
            title="Live public prices"
            subtitle={`${prices?.source ?? "binance-public-rest"} · ${prices?.endpoint ?? "/api/v3/ticker/24hr"}`}
            className="mb-4"
          >
            {!prices || prices.prices.length === 0 ? (
              <Empty
                icon={<Wifi className="h-5 w-5" />}
                title="No prices returned"
                body="The public ticker endpoint returned no rows for the requested symbols."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 pr-3 font-medium">Symbol</th>
                      <th className="pb-2 pr-3 text-right font-medium">Last</th>
                      <th className="pb-2 pr-3 text-right font-medium">24h</th>
                      <th className="pb-2 pr-3 text-right font-medium">High</th>
                      <th className="pb-2 pr-3 text-right font-medium">Low</th>
                      <th className="pb-2 text-right font-medium">Volume</th>
                    </tr>
                  </thead>
                  <tbody>
                    {prices.prices.map((p) => (
                      <tr key={p.symbol} className="border-b border-ink-800/60 last:border-0">
                        <td className="py-2 pr-3 font-medium text-slate-200">{p.symbol}</td>
                        <td className="num py-2 pr-3 text-right text-slate-200">{money(p.price, 2)}</td>
                        <td className={`num py-2 pr-3 text-right ${tone(p.change_pct_24h)}`}>
                          {pct(p.change_pct_24h)}
                        </td>
                        <td className="num py-2 pr-3 text-right text-slate-400">{money(p.high_24h, 2)}</td>
                        <td className="num py-2 pr-3 text-right text-slate-400">{money(p.low_24h, 2)}</td>
                        <td className="num py-2 text-right text-slate-400">{qty(p.volume_24h)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel
              title="Stored candles"
              subtitle="From the local store, not a live call"
              actions={
                <div className="flex items-center gap-1.5">
                  <select
                    className="input h-7 py-0 text-2xs"
                    value={symbol}
                    onChange={(e) => setSymbol(e.target.value)}
                  >
                    {SYMBOLS.split(",").map((s) => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                  <select
                    className="input h-7 py-0 text-2xs"
                    value={interval}
                    onChange={(e) => setInterval(e.target.value)}
                  >
                    {INTERVALS.split(",").map((i) => (
                      <option key={i} value={i}>{i}</option>
                    ))}
                  </select>
                </div>
              }
            >
              {!candles || candles.count === 0 ? (
                <Empty
                  icon={<Activity className="h-5 w-5" />}
                  title="No candles stored"
                  body={candles?.incomplete_reason || "The candle ingestion job has not written this series yet."}
                />
              ) : (
                <div className="max-h-72 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead className="sticky top-0 bg-ink-900">
                      <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                        <th className="pb-2 pr-3 font-medium">Open time</th>
                        <th className="pb-2 pr-3 text-right font-medium">O</th>
                        <th className="pb-2 pr-3 text-right font-medium">H</th>
                        <th className="pb-2 pr-3 text-right font-medium">L</th>
                        <th className="pb-2 pr-3 text-right font-medium">C</th>
                        <th className="pb-2 text-right font-medium">Closed</th>
                      </tr>
                    </thead>
                    <tbody>
                      {candles.candles.slice(-40).reverse().map((c) => (
                        <tr key={c.open_time} className="border-b border-ink-800/60 last:border-0">
                          <td className="num py-1.5 pr-3 text-slate-400">{when(c.open_time)}</td>
                          <td className="num py-1.5 pr-3 text-right text-slate-300">{money(c.open, 2)}</td>
                          <td className="num py-1.5 pr-3 text-right text-slate-300">{money(c.high, 2)}</td>
                          <td className="num py-1.5 pr-3 text-right text-slate-300">{money(c.low, 2)}</td>
                          <td className="num py-1.5 pr-3 text-right text-slate-200">{money(c.close, 2)}</td>
                          <td className="py-1.5 text-right">
                            <Badge tone={c.is_closed ? "good" : "warn"}>{c.is_closed ? "yes" : "forming"}</Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>

            <Panel title="Coverage" subtitle="How deep each stored series is">
              {!coverage || coverage.series.length === 0 ? (
                <Empty
                  icon={<Database className="h-5 w-5" />}
                  title="No series yet"
                  body="Nothing has been ingested. Coverage appears once the candle job has run."
                />
              ) : (
                <div className="space-y-1.5">
                  {coverage.series.map((s) => (
                    <div
                      key={`${s.symbol}-${s.interval}`}
                      className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <span className="num text-xs text-slate-300">
                        {s.symbol} · {s.interval}
                      </span>
                      <span className="flex items-center gap-2 text-2xs text-slate-500">
                        <span>{s.candle_count} candles</span>
                        <span>last {when(s.last_open_time)}</span>
                        <Badge tone={statusTone(s.freshness.status)}>{s.freshness.status}</Badge>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>
        </>
      )}
    </Shell>
  );
}
