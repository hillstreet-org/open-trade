"use client";

import { Bot, CheckCircle2, Eye, Info, RefreshCw, Scale, ShieldCheck, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, tone, when } from "@/lib/format";
import type {
  AnalyticsAgentRun,
  AnalyticsAgentsResponse,
  IntegrationAudit,
  IntegrationCapabilities,
  ReconciliationHistory,
  ReconciliationReport,
} from "@/lib/types-readonly";

type Tone = "good" | "warn" | "bad" | "neutral" | "info";

function reconTone(status: string): Tone {
  if (status === "matched") return "good";
  if (status === "within_tolerance") return "info";
  if (status === "mismatched") return "bad";
  return "warn";
}

const COMPONENTS: { key: keyof ReconciliationReport; label: string }[] = [
  { key: "realized_gain", label: "Realized gains" },
  { key: "unrealized_change", label: "Unrealized changes" },
  { key: "interest", label: "Interest" },
  { key: "rewards", label: "Rewards" },
  { key: "trading_fees", label: "Trading fees" },
  { key: "borrowing_cost", label: "Borrowing costs" },
  { key: "deposits", label: "Deposits" },
  { key: "withdrawals", label: "Withdrawals" },
  { key: "transfers", label: "Transfers" },
];

export default function AuditReconciliationPage() {
  const [recon, setRecon] = useState<ReconciliationReport | null>(null);
  const [history, setHistory] = useState<ReconciliationHistory | null>(null);
  const [audit, setAudit] = useState<IntegrationAudit | null>(null);
  const [caps, setCaps] = useState<IntegrationCapabilities | null>(null);
  const [agents, setAgents] = useState<AnalyticsAgentsResponse | null>(null);
  const [agentRun, setAgentRun] = useState<AnalyticsAgentRun | null>(null);
  const [runningAgent, setRunningAgent] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [r, h, a, c, ag] = await Promise.all([
        api.reconciliation(30),
        api.reconciliationHistory(20),
        api.integrationAudit(100),
        api.integrationCapabilities(),
        api.analyticsAgents(),
      ]);
      setRecon(r);
      setHistory(h);
      setAudit(a);
      setCaps(c);
      setAgents(ag);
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

  const runAgent = useCallback(async (name: string) => {
    setRunningAgent(name);
    try {
      setAgentRun(await api.analyticsAgentRun(name));
    } catch (err) {
      setAgentRun({
        agent: name,
        status: "error",
        findings: [],
        summary: err instanceof Error ? err.message : String(err),
        read_only: true,
        ran_at: new Date().toISOString(),
      });
    } finally {
      setRunningAgent(null);
    }
  }, []);

  return (
    <Shell>
      <PageHeader
        title="Audit & Reconciliation"
        description="Reconciliation separates realized gains, unrealized changes, interest and rewards, trading fees, borrowing costs, deposits, withdrawals and transfers. The audit trail records every integration action."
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
          Analytics agents analyze, classify, notify and recommend. They cannot transact, and no
          credential is used by any of them.
        </span>
      </div>

      {error && <Panel><ErrorState message={error} onRetry={() => void load()} /></Panel>}
      {loading && !recon && <Panel><Loading label="Reconciling" /></Panel>}

      {recon && (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Reconciliation"
              value={<Badge tone={reconTone(recon.status)}>{recon.status}</Badge>}
              hint={`tolerance $${money(recon.tolerance, 2)}`}
            />
            <Stat
              label="Observed net change"
              value={recon.net_change === null ? "—" : `$${money(recon.net_change, 2)}`}
              tone={recon.net_change === null ? "text-slate-500" : tone(recon.net_change)}
              hint={recon.opening_value ? `from $${money(recon.opening_value, 2)}` : "no opening value"}
            />
            <Stat
              label="Residual"
              value={recon.residual === null ? "—" : `$${money(recon.residual, 2)}`}
              tone={recon.residual === null ? "text-slate-500" : tone(recon.residual)}
              hint="unexplained difference"
            />
            <Stat
              label="Completeness"
              value={
                <Badge tone={recon.metrics_incomplete ? "warn" : "good"}>
                  {recon.metrics_incomplete ? "incomplete" : "complete"}
                </Badge>
              }
              hint={recon.metrics_incomplete ? recon.incomplete_reason : "all components present"}
            />
          </div>

          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Panel title="Component breakdown" subtitle="What moved the period's net change">
              <div className="space-y-1.5">
                {COMPONENTS.map(({ key, label }) => {
                  const raw = recon[key] as string | null;
                  return (
                    <div
                      key={key}
                      className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <span className="text-xs text-slate-400">{label}</span>
                      {raw === null ? (
                        <span className="text-2xs text-slate-600">not available</span>
                      ) : (
                        <span className={`num text-xs ${tone(raw)}`}>${money(raw, 2)}</span>
                      )}
                    </div>
                  );
                })}
              </div>
            </Panel>

            <Panel title="Findings" subtitle="What the reconciliation flagged">
              {recon.findings.length === 0 ? (
                <Empty
                  icon={<CheckCircle2 className="h-5 w-5" />}
                  title="No findings"
                  body="The period reconciles with no flagged discrepancy."
                />
              ) : (
                <div className="space-y-1.5">
                  {recon.findings.map((f, i) => (
                    <div
                      key={`${f.code}-${i}`}
                      className="rounded-md border border-warn/20 bg-warn/5 px-2.5 py-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="num text-2xs text-slate-400">{f.code}</span>
                        <Badge tone={f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "neutral"}>
                          {f.severity}
                        </Badge>
                      </div>
                      <p className="mt-1 text-2xs leading-relaxed text-slate-400">{f.message}</p>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <Panel title="Reconciliation history" subtitle="Stored results" className="mb-4">
            {!history || history.results.length === 0 ? (
              <Empty
                icon={<Scale className="h-5 w-5" />}
                title="No stored reconciliations"
                body="The scheduled reconciliation job writes a result each run. None has been stored yet."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 pr-3 font-medium">Period end</th>
                      <th className="pb-2 pr-3 font-medium">Status</th>
                      <th className="pb-2 pr-3 text-right font-medium">Net change</th>
                      <th className="pb-2 pr-3 text-right font-medium">Residual</th>
                      <th className="pb-2 font-medium">Complete</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.results.map((r) => (
                      <tr key={r.id} className="border-b border-ink-800/60 last:border-0">
                        <td className="py-2 pr-3 text-slate-400">{when(r.period_end)}</td>
                        <td className="py-2 pr-3">
                          <Badge tone={reconTone(r.status)}>{r.status}</Badge>
                        </td>
                        <td className="num py-2 pr-3 text-right text-slate-300">
                          {r.net_change === null ? "—" : `$${money(r.net_change, 2)}`}
                        </td>
                        <td className="num py-2 pr-3 text-right text-slate-400">
                          {r.residual === null ? "—" : `$${money(r.residual, 2)}`}
                        </td>
                        <td className="py-2">
                          <Badge tone={r.metrics_incomplete ? "warn" : "good"}>
                            {r.metrics_incomplete ? "no" : "yes"}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Panel title="Integration capabilities" subtitle="An explicit statement of what is possible">
              {!caps ? (
                <Loading label="Loading capabilities" />
              ) : (
                <div className="space-y-1.5">
                  {[
                    ["Read public market data", caps.can_read_public_market_data],
                    ["Read account data", caps.can_read_account_data],
                    ["Place orders", caps.can_place_orders],
                    ["Transfer", caps.can_transfer],
                    ["Withdraw", caps.can_withdraw],
                    ["Subscribe to products", caps.can_subscribe_products],
                    ["Use leverage", caps.can_use_leverage],
                    ["Hold exchange credentials", caps.holds_exchange_credentials],
                  ].map(([label, allowed]) => (
                    <div
                      key={String(label)}
                      className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <span className="text-xs text-slate-400">{label}</span>
                      {allowed ? (
                        <Badge tone="warn"><CheckCircle2 className="h-2.5 w-2.5" /> yes</Badge>
                      ) : (
                        <Badge tone="good"><XCircle className="h-2.5 w-2.5" /> no</Badge>
                      )}
                    </div>
                  ))}
                  <div className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5">
                    <span className="text-xs text-slate-400">Write routes</span>
                    <span className="num text-xs text-slate-200">{caps.write_routes}</span>
                  </div>
                </div>
              )}
            </Panel>

            <Panel title="Analytics agents" subtitle="Non-transactional — analyze, classify, notify, recommend">
              {!agents ? (
                <Loading label="Loading agents" />
              ) : (
                <div className="space-y-1.5">
                  {agents.agents.map((a) => (
                    <div
                      key={a.name}
                      className="flex items-start justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <div className="min-w-0">
                        <p className="text-xs font-medium text-slate-200">{a.name}</p>
                        <p className="mt-0.5 text-2xs leading-relaxed text-slate-500">{a.description}</p>
                      </div>
                      <button
                        className="btn shrink-0 px-2 py-1 text-2xs"
                        onClick={() => void runAgent(a.name)}
                        disabled={runningAgent !== null}
                      >
                        {runningAgent === a.name ? "Running…" : "Run"}
                      </button>
                    </div>
                  ))}
                  <p className="pt-1 text-2xs leading-relaxed text-slate-600">{agents.note}</p>
                </div>
              )}
            </Panel>
          </div>

          {agentRun && (
            <Panel
              title={`Agent run · ${agentRun.agent}`}
              subtitle={`${agentRun.status} · ${when(agentRun.ran_at)}`}
              className="mb-4"
            >
              <p className="mb-2 text-xs leading-relaxed text-slate-300">{agentRun.summary}</p>
              {agentRun.findings.length === 0 ? (
                <p className="text-2xs text-slate-600">No findings.</p>
              ) : (
                <div className="space-y-1.5">
                  {agentRun.findings.map((f, i) => (
                    <div
                      key={`${f.code}-${i}`}
                      className="rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="num text-2xs text-slate-400">{f.code}</span>
                        <Badge tone={f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "neutral"}>
                          {f.severity}
                        </Badge>
                      </div>
                      <p className="mt-1 text-2xs leading-relaxed text-slate-400">{f.message}</p>
                      {f.recommendation && (
                        <p className="mt-1 text-2xs leading-relaxed text-info">{f.recommendation}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          )}

          <Panel title="Integration audit log" subtitle="Every recorded integration action">
            {!audit || audit.entries.length === 0 ? (
              <Empty
                icon={<ShieldCheck className="h-5 w-5" />}
                title="No audit entries"
                body="No integration action has been recorded yet."
              />
            ) : (
              <div className="max-h-80 overflow-y-auto">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-ink-900">
                    <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 pr-3 font-medium">When</th>
                      <th className="pb-2 pr-3 font-medium">Integration</th>
                      <th className="pb-2 pr-3 font-medium">Action</th>
                      <th className="pb-2 pr-3 font-medium">Outcome</th>
                      <th className="pb-2 pr-3 font-medium">Creds</th>
                      <th className="pb-2 text-right font-medium">Rows</th>
                    </tr>
                  </thead>
                  <tbody>
                    {audit.entries.map((e) => (
                      <tr key={e.id} className="border-b border-ink-800/60 last:border-0">
                        <td className="py-1.5 pr-3 text-slate-500">{when(e.created_at)}</td>
                        <td className="py-1.5 pr-3 text-slate-300">{e.integration}</td>
                        <td className="py-1.5 pr-3 text-slate-400">{e.requested_action}</td>
                        <td className="py-1.5 pr-3">
                          <Badge tone={e.outcome === "success" ? "good" : "warn"}>{e.outcome}</Badge>
                        </td>
                        <td className="py-1.5 pr-3">
                          <Badge tone={e.credentials_used ? "warn" : "good"}>
                            {e.credentials_used ? "used" : "none"}
                          </Badge>
                        </td>
                        <td className="num py-1.5 text-right text-slate-400">{e.rows_affected}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <div className="mt-4 flex items-start gap-2 rounded-lg border border-ink-700/60 px-3 py-2">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-500" />
            <p className="text-2xs leading-relaxed text-slate-500">
              Where history is incomplete, derived metrics are marked incomplete rather than filled
              with estimated values. A component shown as “not available” has no stored source data.
            </p>
          </div>
        </>
      )}
    </Shell>
  );
}
