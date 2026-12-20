"use client";

import { CheckCircle2, ShieldAlert, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type { RiskEvent, RiskSummary } from "@/lib/types";

export default function RiskPage() {
  const [summary, setSummary] = useState<RiskSummary | null>(null);
  const [events, setEvents] = useState<RiskEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [s, e] = await Promise.all([api.riskSummary(), api.riskEvents(50)]);
      setSummary(s);
      setEvents(e);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(id);
  }, [load]);

  const failing = summary?.checks.filter((c) => !c.passed) ?? [];

  return (
    <Shell>
      <PageHeader
        title="Risk Monitoring"
        description="Pre-trade and continuous risk checks. A breach blocks new simulated orders and raises an event you can acknowledge."
      />

      {loading ? (
        <Panel>
          <Loading label="Evaluating risk" />
        </Panel>
      ) : error && !summary ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat
              label="Overall"
              value={failing.length === 0 ? "Within limits" : `${failing.length} breach${failing.length > 1 ? "es" : ""}`}
              tone={failing.length === 0 ? "text-accent" : "text-danger"}
              hint={`${summary?.checks.length ?? 0} rules evaluated`}
            />
            <Stat label="Open events" value={summary?.open_events ?? 0} hint="unacknowledged" />
            <Stat
              label="Critical"
              value={summary?.critical_events ?? 0}
              tone={(summary?.critical_events ?? 0) > 0 ? "text-danger" : "text-slate-100"}
              hint="require attention"
            />
            <Stat label="Evaluated" value={when(summary?.as_of)} hint="continuous check" />
          </div>

          <Panel title="Rule checks" subtitle="Evaluated against the current simulated portfolio">
            {!summary?.checks.length ? (
              <Empty title="No checks ran" body="Risk rules are evaluated on every portfolio read and by the scheduler." />
            ) : (
              <ul className="divide-y divide-ink-800/60">
                {summary.checks.map((c) => (
                  <li key={c.rule} className="flex items-start gap-3 py-2.5 first:pt-0 last:pb-0">
                    {c.passed ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
                    ) : (
                      <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-xs font-medium text-slate-200">{c.rule.replace(/_/g, " ")}</p>
                        <Badge tone={c.severity === "critical" ? "bad" : c.severity === "warning" ? "warn" : "neutral"}>
                          {c.severity}
                        </Badge>
                      </div>
                      <p className="mt-0.5 text-2xs leading-relaxed text-slate-500">{c.message}</p>
                      {(c.observed || c.threshold) && (
                        <p className="mt-0.5 text-2xs text-slate-600">
                          observed {c.observed ?? "—"} · limit {c.threshold ?? "—"}
                        </p>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Configured limits" className="lg:col-span-1">
              <dl className="space-y-2 text-xs">
                {Object.entries(summary?.limits ?? {}).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0">
                    <dt className="text-slate-600">{k.replace(/_/g, " ")}</dt>
                    <dd className="num text-slate-300">{v}</dd>
                  </div>
                ))}
              </dl>
            </Panel>

            <Panel title="Risk events" subtitle="Raised when a rule breaches" className="lg:col-span-2">
              {events.length === 0 ? (
                <Empty
                  icon={<ShieldAlert className="h-6 w-6" />}
                  title="No risk events"
                  body="Nothing has breached a limit. Events appear here with the observed value and the threshold that was crossed."
                />
              ) : (
                <ul className="divide-y divide-ink-800/60">
                  {events.map((e) => (
                    <li key={e.id} className="flex items-start justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <Badge tone={e.severity === "critical" ? "bad" : "warn"}>{e.severity}</Badge>
                          <p className="truncate text-xs text-slate-300">{e.rule.replace(/_/g, " ")}</p>
                        </div>
                        <p className="mt-0.5 text-2xs text-slate-500">{e.message}</p>
                        <p className="text-2xs text-slate-600">{when(e.created_at)}</p>
                      </div>
                      {e.acknowledged ? (
                        <Badge tone="neutral">ack</Badge>
                      ) : (
                        <button
                          className="btn shrink-0 px-2 py-1 text-2xs"
                          onClick={async () => {
                            await api.acknowledgeRisk(e.id);
                            await load();
                          }}
                        >
                          Acknowledge
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
