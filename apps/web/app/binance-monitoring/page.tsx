"use client";

import { AlertTriangle, CheckCircle2, Eye, Plug, RefreshCw, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, when } from "@/lib/format";
import type { BinanceStatus, SyncErrorsResponse, SyncJobsResponse } from "@/lib/types-readonly";

type Tone = "good" | "warn" | "bad" | "neutral" | "info";

function jobTone(status: string): Tone {
  if (status === "succeeded") return "good";
  if (status === "running") return "info";
  if (status === "failed") return "bad";
  return "neutral";
}

export default function BinanceMonitoringPage() {
  const [status, setStatus] = useState<BinanceStatus | null>(null);
  const [jobs, setJobs] = useState<SyncJobsResponse | null>(null);
  const [errors, setErrors] = useState<SyncErrorsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [s, j, e] = await Promise.all([
        api.binanceStatus(),
        api.binanceSyncJobs(40),
        api.binanceErrors(50),
      ]);
      setStatus(s);
      setJobs(j);
      setErrors(e);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const lastSync = status ? Object.entries(status.last_sync_by_job) : [];

  return (
    <Shell>
      <PageHeader
        title="Binance Monitoring"
        description="Connection status, available data categories, last successful sync, data source and freshness for the read-only Binance integration."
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
          No exchange credential is configured. Account-scoped categories are unavailable by design and
          are labelled as such rather than faked.
        </span>
      </div>

      {error && <Panel><ErrorState message={error} onRetry={() => void load()} /></Panel>}
      {loading && !status && <Panel><Loading label="Reading integration status" /></Panel>}

      {status && (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Connection"
              value={
                <Badge tone={status.connected ? "good" : "warn"}>
                  {status.connected ? "connected" : "no successful sync"}
                </Badge>
              }
              hint={status.source}
            />
            <Stat
              label="Credential"
              value={
                <Badge tone={status.credential_configured ? "warn" : "good"}>
                  {status.credential_configured ? "configured" : "none held"}
                </Badge>
              }
              hint={status.credential_required ? "required" : "not required for public data"}
            />
            <Stat label="Candle rows" value={status.candle_rows} hint="stored locally" />
            <Stat
              label="Open errors"
              value={status.open_errors}
              tone={status.open_errors > 0 ? "text-danger" : "text-slate-100"}
              hint="unresolved sync errors"
            />
          </div>

          <Panel
            title="Available data categories"
            subtitle="What this integration can and cannot read"
            className="mb-4"
          >
            <div className="grid gap-2 sm:grid-cols-2">
              {status.categories.map((c) => (
                <div key={c.category} className="rounded-md border border-ink-700/60 px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-200">{c.category}</span>
                    {c.available ? (
                      <Badge tone="good">
                        <CheckCircle2 className="h-2.5 w-2.5" /> available
                      </Badge>
                    ) : (
                      <Badge tone="neutral">
                        <XCircle className="h-2.5 w-2.5" /> unavailable
                      </Badge>
                    )}
                  </div>
                  <p className="mt-1 text-2xs text-slate-500">
                    {c.source}
                    {c.endpoint ? ` · ${c.endpoint}` : ""}
                    {c.requires_credentials ? " · requires credentials" : " · public"}
                  </p>
                  {c.note && <p className="mt-1 text-2xs leading-relaxed text-slate-600">{c.note}</p>}
                </div>
              ))}
            </div>
          </Panel>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Last successful sync" subtitle="Per scheduled job">
              {lastSync.length === 0 ? (
                <Empty
                  icon={<Plug className="h-5 w-5" />}
                  title="No sync has run yet"
                  body="The scheduled ingestion jobs have not recorded a run. They start with the API process; a first run appears within one interval."
                />
              ) : (
                <div className="space-y-1.5">
                  {lastSync.map(([name, j]) => (
                    <div
                      key={name}
                      className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-xs text-slate-300">{name}</p>
                        <p className="text-2xs text-slate-600">
                          {j.finished_at ? ago(j.finished_at) : "not finished"} · {j.rows_written} rows
                        </p>
                      </div>
                      <Badge tone={jobTone(j.status)}>{j.status}</Badge>
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel title="Recent sync jobs" subtitle="Idempotent, locked, retried">
              {!jobs || jobs.jobs.length === 0 ? (
                <Empty
                  icon={<Plug className="h-5 w-5" />}
                  title="No job history"
                  body="Job runs are recorded as they execute. Nothing has been recorded yet."
                />
              ) : (
                <div className="max-h-72 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead className="sticky top-0 bg-ink-900">
                      <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                        <th className="pb-2 pr-3 font-medium">Job</th>
                        <th className="pb-2 pr-3 font-medium">Status</th>
                        <th className="pb-2 pr-3 text-right font-medium">Rows</th>
                        <th className="pb-2 text-right font-medium">When</th>
                      </tr>
                    </thead>
                    <tbody>
                      {jobs.jobs.map((j) => (
                        <tr key={j.id} className="border-b border-ink-800/60 last:border-0">
                          <td className="py-1.5 pr-3 text-slate-300">{j.job_name}</td>
                          <td className="py-1.5 pr-3">
                            <Badge tone={jobTone(j.status)}>{j.status}</Badge>
                          </td>
                          <td className="num py-1.5 pr-3 text-right text-slate-400">
                            {j.rows_written}
                            {j.rows_skipped > 0 && (
                              <span className="text-slate-600"> (+{j.rows_skipped} dup)</span>
                            )}
                          </td>
                          <td className="py-1.5 text-right text-slate-500">{when(j.started_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </div>

          <Panel title="Open errors" subtitle="Observable failure states" className="mt-4">
            {!errors || errors.errors.length === 0 ? (
              <Empty
                icon={<CheckCircle2 className="h-5 w-5" />}
                title="No open errors"
                body="Every recorded sync error has been resolved or none has occurred."
              />
            ) : (
              <div className="space-y-1.5">
                {errors.errors.map((e) => (
                  <div
                    key={e.id}
                    className="flex items-start justify-between gap-3 rounded-md border border-danger/20 bg-danger/5 px-2.5 py-1.5"
                  >
                    <div className="min-w-0">
                      <p className="flex items-center gap-1.5 text-xs text-slate-200">
                        <AlertTriangle className="h-3 w-3 shrink-0 text-danger" />
                        {e.job_name} · {e.category}
                      </p>
                      <p className="mt-0.5 break-words text-2xs leading-relaxed text-slate-500">
                        {e.message}
                      </p>
                    </div>
                    <div className="shrink-0 text-right">
                      <Badge tone={e.retryable ? "warn" : "bad"}>
                        {e.retryable ? "retryable" : "terminal"}
                      </Badge>
                      <p className="mt-1 text-2xs text-slate-600">{when(e.occurred_at)}</p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Panel>
        </>
      )}
    </Shell>
  );
}
