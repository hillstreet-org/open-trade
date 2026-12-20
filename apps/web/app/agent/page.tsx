"use client";

import { Bot, Play, Power, ShieldOff } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, when } from "@/lib/format";
import type { AgentConfig, AgentEvent, AgentRun } from "@/lib/types";

export default function AgentPage() {
  const [config, setConfig] = useState<AgentConfig | null>(null);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [queue, setQueue] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [objective, setObjective] = useState("");

  const load = useCallback(async () => {
    try {
      const [c, r, e, q] = await Promise.all([
        api.agentConfig(),
        api.agentRuns(10),
        api.agentEvents(20),
        api.agentQueue(),
      ]);
      setConfig(c);
      setRuns(r);
      setEvents(e);
      setQueue(q);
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

  async function patch(body: Partial<AgentConfig>) {
    setBusy(true);
    try {
      setConfig(await api.updateAgentConfig(body));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function run() {
    setBusy(true);
    try {
      await api.runAgent(objective);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const latest = runs[0];

  return (
    <Shell>
      <PageHeader
        title="AI Agent Control Center"
        description="The agent proposes; the deterministic engine disposes. Every proposal passes typed guards and the risk engine before it can become a simulated fill."
        actions={
          <>
            <button className="btn" disabled={busy} onClick={() => void patch({ kill_switch: !config?.kill_switch })}>
              <ShieldOff className="h-3.5 w-3.5" />
              {config?.kill_switch ? "Release kill switch" : "Kill switch"}
            </button>
            <button className="btn btn-primary" disabled={busy || config?.kill_switch} onClick={() => void run()}>
              <Play className="h-3.5 w-3.5" /> Run cycle
            </button>
          </>
        }
      />

      {loading ? (
        <Panel>
          <Loading label="Loading agent state" />
        </Panel>
      ) : error && !config ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          {config?.kill_switch && (
            <div className="rounded-xl border border-danger/30 bg-danger/5 px-4 py-2.5 text-xs text-danger">
              Kill switch engaged. The agent will not generate or execute any proposal until it is
              released.
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat
              label="Agent state"
              value={config?.enabled ? "Enabled" : "Disabled"}
              tone={config?.enabled ? "text-accent" : "text-slate-400"}
              hint={`autonomy: ${config?.autonomy_level ?? "—"}`}
            />
            <Stat
              label="Per-position cap"
              value={`${Number(config?.max_position_pct ?? 0).toFixed(0)}%`}
              hint="of simulated equity"
            />
            <Stat
              label="Queue"
              value={queue.queued ?? 0}
              hint={`${queue.processing ?? 0} processing · ${queue.dead ?? 0} dead`}
            />
            <Stat label="Last run" value={ago(config?.last_run_at)} hint={config?.last_run_at ? when(config.last_run_at) : "never"} />
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Autonomy" subtitle="How much the agent may do without you" className="lg:col-span-1">
              <div className="space-y-2">
                {([
                  { key: "suggest", label: "Suggest", body: "Proposals are recorded for review. Nothing executes." },
                  { key: "auto", label: "Auto", body: "Proposals that pass every guard execute immediately." },
                  { key: "paused", label: "Paused", body: "The agent does nothing." },
                ] as const).map((opt) => (
                  <button
                    key={opt.key}
                    disabled={busy}
                    onClick={() => void patch({ autonomy_level: opt.key })}
                    className={`w-full rounded-lg border px-3 py-2 text-left transition ${
                      config?.autonomy_level === opt.key
                        ? "border-accent/40 bg-accent/10"
                        : "border-ink-700 hover:border-ink-600"
                    }`}
                  >
                    <p className="text-xs font-medium text-slate-200">{opt.label}</p>
                    <p className="mt-0.5 text-2xs leading-relaxed text-slate-500">{opt.body}</p>
                  </button>
                ))}

                <label className="mt-3 flex items-center justify-between rounded-lg border border-ink-700 px-3 py-2">
                  <span className="text-xs text-slate-300">Require approval</span>
                  <input
                    type="checkbox"
                    checked={config?.require_approval ?? true}
                    disabled={busy}
                    onChange={(e) => void patch({ require_approval: e.target.checked })}
                    className="h-4 w-4 accent-emerald-400"
                  />
                </label>

                <div className="mt-3">
                  <label className="label mb-1 block">Objective (optional)</label>
                  <input
                    className="input"
                    value={objective}
                    onChange={(e) => setObjective(e.target.value)}
                    placeholder="e.g. reduce exposure ahead of a volatile week"
                  />
                </div>

                <p className="text-2xs leading-relaxed text-slate-600">
                  The reasoner is deterministic and reproducible: the same market history always
                  produces the same proposal. It is not an LLM call, so nothing here can hallucinate
                  a fill.
                </p>
              </div>
            </Panel>

            <Panel
              title="Latest decision cycle"
              subtitle={latest ? `${latest.model} · ${latest.trigger} · ${when(latest.created_at)}` : undefined}
              className="lg:col-span-2"
            >
              {!latest ? (
                <Empty
                  icon={<Bot className="h-6 w-6" />}
                  title="No agent runs yet"
                  body="Run a cycle to see the agent evaluate BTC, ETH and SOL and produce typed proposals."
                  action={
                    <button className="btn btn-primary" onClick={() => void run()} disabled={busy}>
                      <Play className="h-3.5 w-3.5" /> Run first cycle
                    </button>
                  }
                />
              ) : (
                <div className="space-y-3">
                  <p className="rounded-lg bg-ink-850 px-3 py-2 text-xs leading-relaxed text-slate-400">
                    {latest.reasoning}
                  </p>
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-ink-700/60">
                        <th className="th">Market</th>
                        <th className="th">Action</th>
                        <th className="th">Confidence</th>
                        <th className="th">Outcome</th>
                      </tr>
                    </thead>
                    <tbody>
                      {latest.decisions.map((d, i) => (
                        <tr key={i} className="border-b border-ink-800/60 last:border-0">
                          <td className="td font-medium text-slate-200">{d.proposal.symbol}</td>
                          <td className="td">
                            <Badge
                              tone={
                                d.proposal.action === "buy"
                                  ? "good"
                                  : d.proposal.action === "sell"
                                    ? "bad"
                                    : "neutral"
                              }
                            >
                              {d.proposal.action}
                            </Badge>
                          </td>
                          <td className="td num">{Number(d.proposal.confidence).toFixed(2)}</td>
                          <td className="td text-2xs text-slate-500">
                            {d.executed ? (
                              <span className="text-accent">executed (simulated)</span>
                            ) : d.accepted ? (
                              d.reason
                            ) : (
                              <span className="text-warn">rejected: {d.reason}</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Run history" subtitle="Every cycle is recorded with its proposals and decisions">
              {runs.length === 0 ? (
                <Empty title="No runs recorded" body="Each cycle is stored so you can audit what the agent decided and why." />
              ) : (
                <ul className="divide-y divide-ink-800/60">
                  {runs.map((r) => (
                    <li key={r.id} className="flex items-start justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                      <div className="min-w-0">
                        <p className="truncate text-xs text-slate-300">{r.reasoning}</p>
                        <p className="mt-0.5 text-2xs text-slate-600">
                          {r.trigger} · {r.model} · {when(r.created_at)}
                        </p>
                      </div>
                      <Badge tone={r.status === "completed" ? "good" : r.status === "blocked" ? "warn" : "neutral"}>
                        {r.status}
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>

            <Panel title="Event queue" subtitle="Durable, at-least-once, with exponential backoff on failure">
              {events.length === 0 ? (
                <Empty
                  title="Queue is empty"
                  body="Scheduled agent cycles are enqueued here. Failed events retry with backoff and move to dead after their attempt limit."
                />
              ) : (
                <ul className="divide-y divide-ink-800/60">
                  {events.map((e) => (
                    <li key={e.id} className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0">
                      <div className="min-w-0">
                        <p className="truncate text-xs text-slate-300">{e.event_type}</p>
                        <p className="text-2xs text-slate-600">
                          attempt {e.attempts}/{e.max_attempts} · {when(e.created_at)}
                        </p>
                      </div>
                      <Badge
                        tone={
                          e.status === "done" ? "good" : e.status === "dead" ? "bad" : e.status === "processing" ? "info" : "neutral"
                        }
                      >
                        {e.status}
                      </Badge>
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
