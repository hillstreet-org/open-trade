"use client";

import {
  BookOpen,
  Brain,
  CheckCircle2,
  FlaskConical,
  Plug,
  Search,
  ShieldCheck,
  Sparkles,
  Wrench,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, when } from "@/lib/format";
import type {
  AgentLayerFinding,
  AgentLayerInvocation,
  AgentLayerKnowledge,
  AgentLayerMemory,
  AgentLayerProvider,
  AgentLayerRuntime,
  AgentLayerSearch,
  AgentLayerSkill,
  AgentLayerTool,
} from "@/lib/types";

type Tab = "overview" | "knowledge" | "memory" | "skills" | "tools" | "improve";

const TABS: { key: Tab; label: string; icon: typeof Brain }[] = [
  { key: "overview", label: "Overview", icon: Sparkles },
  { key: "knowledge", label: "Knowledge base", icon: BookOpen },
  { key: "memory", label: "Memory", icon: Brain },
  { key: "skills", label: "Skills", icon: FlaskConical },
  { key: "tools", label: "Tools & plugins", icon: Wrench },
  { key: "improve", label: "Self-improvement", icon: ShieldCheck },
];

function severityTone(severity: string): "bad" | "warn" | "info" | "neutral" {
  if (severity === "critical" || severity === "high") return "bad";
  if (severity === "medium") return "warn";
  if (severity === "low") return "info";
  return "neutral";
}

export default function AgentLayerPage() {
  const [tab, setTab] = useState<Tab>("overview");
  const [runtime, setRuntime] = useState<AgentLayerRuntime | null>(null);
  const [providers, setProviders] = useState<AgentLayerProvider[]>([]);
  const [knowledge, setKnowledge] = useState<AgentLayerKnowledge[]>([]);
  const [memory, setMemory] = useState<AgentLayerMemory[]>([]);
  const [skills, setSkills] = useState<AgentLayerSkill[]>([]);
  const [tools, setTools] = useState<AgentLayerTool[]>([]);
  const [invocations, setInvocations] = useState<AgentLayerInvocation[]>([]);
  const [findings, setFindings] = useState<AgentLayerFinding[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState<AgentLayerSearch | null>(null);
  const [reviewNote, setReviewNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [rt, pv, kb, mem, sk, tl, inv, imp] = await Promise.all([
        api.agentLayerRuntime(),
        api.agentLayerProviders(),
        api.agentLayerKnowledge(),
        api.agentLayerMemory(50),
        api.agentLayerSkills(),
        api.agentLayerTools(),
        api.agentLayerInvocations(50),
        api.agentLayerImprovements(50),
      ]);
      setRuntime(rt);
      setProviders(pv);
      setKnowledge(kb);
      setMemory(mem);
      setSkills(sk);
      setTools(tl);
      setInvocations(inv);
      setFindings(imp);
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

  async function runSearch() {
    if (!query.trim()) return;
    setBusy(true);
    try {
      setSearch(await api.agentLayerSearch(query.trim(), 10));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function runReview() {
    setBusy(true);
    setReviewNote(null);
    try {
      const r = await api.agentLayerReview(50);
      setReviewNote(
        `Analyzed ${r.runs_analyzed} run(s) and recorded ${r.written} new finding(s).`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function syncOpenRouterFreeModels() {
    setBusy(true);
    try {
      const provider = await api.syncOpenRouterFreeModels();
      setReviewNote(`OpenRouter Free synced: ${provider.model_list.length} free model(s), ordered fallback + rate-limit rotation.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function testProvider(id: string) {
    setBusy(true);
    try {
      const r = await api.agentLayerTestProvider(id);
      setReviewNote(
        r.ok
          ? `Provider reachable — ${r.model_count} model(s) returned.`
          : `Provider test failed: ${r.error ?? "unknown error"}`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const refused = invocations.filter((i) => i.refused).length;
  const openFindings = findings.filter((f) => f.status === "proposed").length;

  return (
    <Shell>
      <PageHeader
        title="Agent Layer"
        description="Providers, knowledge, memory, skills, tools and the self-improvement analyzer. The agent may analyze, classify, notify and recommend — it cannot place, modify or cancel anything."
      />

      {loading ? (
        <Panel>
          <Loading label="Loading agent layer" />
        </Panel>
      ) : error && !runtime ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          {error && (
            <div className="rounded-xl border border-danger/30 bg-danger/5 px-4 py-2.5 text-xs text-danger">
              {error}
            </div>
          )}
          {reviewNote && (
            <div className="rounded-xl border border-accent/30 bg-accent/5 px-4 py-2.5 text-xs text-accent">
              {reviewNote}
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat
              label="Providers"
              value={providers.length}
              hint={`${providers.filter((p) => p.enabled).length} enabled`}
            />
            <Stat label="Knowledge docs" value={knowledge.length} hint="retrievable with citations" />
            <Stat label="Skills" value={skills.length} hint={`${tools.length} tools registered`} />
            <Stat
              label="Open findings"
              value={openFindings}
              tone={openFindings > 0 ? "text-warn" : "text-accent"}
              hint={`${refused} tool refusal(s)`}
            />
          </div>

          <div className="flex flex-wrap gap-1.5 border-b border-ink-800 pb-2">
            {TABS.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                onClick={() => setTab(key)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs transition ${
                  tab === key
                    ? "bg-accent/10 text-accent"
                    : "text-slate-400 hover:bg-ink-800 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>

          {tab === "overview" && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Panel title="Providers" subtitle="Keys are referenced by name and never returned">
                <div className="mb-3 flex justify-end">
                  <button
                    className="btn btn-primary text-2xs"
                    disabled={busy}
                    onClick={() => void syncOpenRouterFreeModels()}
                    type="button"
                  >
                    Sync all OpenRouter free models + auto-fallback
                  </button>
                </div>
                {providers.length === 0 ? (
                  <Empty
                    icon={<Plug className="h-6 w-6" />}
                    title="No providers configured"
                    body="Add a provider on the AI Providers page. The agent layer reads the same rows."
                  />
                ) : (
                  <ul className="divide-y divide-ink-800/60">
                    {providers.map((p) => (
                      <li key={p.id} className="flex items-start justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                        <div className="min-w-0">
                          <p className="truncate text-xs font-medium text-slate-200">
                            {p.display_name}
                            {p.is_default && <span className="ml-1.5 text-2xs text-accent">default</span>}
                          </p>
                          <p className="mt-0.5 truncate text-2xs text-slate-600">
                            {p.provider} · {p.api_key_hint ?? "no key"} · {p.model_list.length} model(s)
                          </p>
                          {p.last_tested_at && (
                            <p className="text-2xs text-slate-600">
                              tested {ago(p.last_tested_at)}
                              {p.last_test_error ? ` · ${p.last_test_error}` : ""}
                            </p>
                          )}
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          {p.last_test_ok === true && <CheckCircle2 className="h-3.5 w-3.5 text-accent" />}
                          {p.last_test_ok === false && <XCircle className="h-3.5 w-3.5 text-danger" />}
                          <button
                            className="btn text-2xs"
                            disabled={busy}
                            onClick={() => void testProvider(p.id)}
                          >
                            Test
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>

              <Panel title="Runtime" subtitle="What the agent actually has available right now">
                <dl className="space-y-2 text-xs">
                  {runtime &&
                    Object.entries(runtime)
                      .filter(([k]) => k !== "simulated")
                      .map(([key, value]) => (
                        <div key={key} className="flex items-start justify-between gap-3 border-b border-ink-800/60 pb-2 last:border-0">
                          <dt className="shrink-0 text-slate-500">{key}</dt>
                          <dd className="min-w-0 truncate text-right font-mono text-2xs text-slate-300">
                            {typeof value === "object" && value !== null
                              ? Object.entries(value as Record<string, unknown>)
                                  .map(([k, v]) => `${k}=${String(v)}`)
                                  .join(" · ")
                              : String(value)}
                          </dd>
                        </div>
                      ))}
                </dl>
              </Panel>

              <Panel
                title="Recent tool invocations"
                subtitle="Every call is audited; refusals are the denylist working"
                className="lg:col-span-2"
              >
                {invocations.length === 0 ? (
                  <Empty title="No invocations yet" body="Tool calls appear here as the agent runs." />
                ) : (
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-ink-700/60">
                        <th className="th">Tool</th>
                        <th className="th">Agent</th>
                        <th className="th">Result</th>
                        <th className="th">Duration</th>
                        <th className="th">When</th>
                      </tr>
                    </thead>
                    <tbody>
                      {invocations.slice(0, 15).map((i) => (
                        <tr key={i.id} className="border-b border-ink-800/60 last:border-0">
                          <td className="td font-mono text-2xs text-slate-300">{i.tool}</td>
                          <td className="td text-2xs text-slate-500">{i.agent ?? "—"}</td>
                          <td className="td">
                            {i.refused ? (
                              <Badge tone="warn">refused</Badge>
                            ) : i.ok ? (
                              <Badge tone="good">ok</Badge>
                            ) : (
                              <Badge tone="bad">failed</Badge>
                            )}
                          </td>
                          <td className="td num text-2xs">{i.duration_ms}ms</td>
                          <td className="td text-2xs text-slate-600">{when(i.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Panel>
            </div>
          )}

          {tab === "knowledge" && (
            <div className="space-y-4">
              <Panel title="Retrieve" subtitle="Deterministic BM25-style search with stable citations">
                <div className="flex gap-2">
                  <input
                    className="input"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && void runSearch()}
                    placeholder="e.g. how do we handle a stale market feed?"
                  />
                  <button className="btn btn-primary shrink-0" disabled={busy} onClick={() => void runSearch()}>
                    <Search className="h-3.5 w-3.5" /> Search
                  </button>
                </div>
                {search && (
                  <div className="mt-3 space-y-2">
                    {search.hits.length === 0 ? (
                      <p className="text-xs text-slate-500">No passages matched.</p>
                    ) : (
                      search.hits.map((h) => (
                        <div key={h.citation} className="rounded-lg border border-ink-700 px-3 py-2">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-xs font-medium text-slate-200">{h.title}</p>
                            <span className="font-mono text-2xs text-accent">{h.citation}</span>
                          </div>
                          <p className="mt-1 text-2xs leading-relaxed text-slate-500">{h.text}</p>
                          <p className="mt-1 text-2xs text-slate-600">
                            {h.kind} · score {h.score.toFixed(3)}
                          </p>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </Panel>

              <Panel title="Documents" subtitle={`${knowledge.length} in the knowledge base`}>
                {knowledge.length === 0 ? (
                  <Empty
                    icon={<BookOpen className="h-6 w-6" />}
                    title="Knowledge base is empty"
                    body="Add documents so the agent can ground its answers in your own policy and history."
                  />
                ) : (
                  <ul className="divide-y divide-ink-800/60">
                    {knowledge.map((k) => (
                      <li key={k.id} className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0">
                        <div className="min-w-0">
                          <p className="truncate text-xs text-slate-200">{k.title}</p>
                          <p className="font-mono text-2xs text-slate-600">
                            {k.slug} · v{k.version} · {k.body_chars} chars
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <Badge tone="neutral">{k.kind}</Badge>
                          {!k.enabled && <Badge tone="warn">disabled</Badge>}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            </div>
          )}

          {tab === "memory" && (
            <Panel title="Persistent memory" subtitle="Episodic, semantic and working memory across runs">
              {memory.length === 0 ? (
                <Empty
                  icon={<Brain className="h-6 w-6" />}
                  title="No memories yet"
                  body="Memories are written as the agent runs, so repeated lessons rise in recall."
                />
              ) : (
                <ul className="divide-y divide-ink-800/60">
                  {memory.map((m) => (
                    <li key={m.id} className="py-2.5 first:pt-0 last:pb-0">
                      <div className="flex items-start justify-between gap-3">
                        <p className="min-w-0 text-xs leading-relaxed text-slate-300">{m.text}</p>
                        <Badge tone="neutral">{m.kind}</Badge>
                      </div>
                      <p className="mt-1 text-2xs text-slate-600">
                        {m.agent} · importance {m.importance.toFixed(2)} · confidence{" "}
                        {m.confidence.toFixed(2)} · support {m.support} · {when(m.created_at)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          )}

          {tab === "skills" && (
            <Panel title="Skills registry" subtitle="Versioned by content, with deterministic trigger matching">
              {skills.length === 0 ? (
                <Empty title="No skills registered" body="Skills scope which tools an agent may use for a task." />
              ) : (
                <div className="grid gap-3 sm:grid-cols-2">
                  {skills.map((s) => (
                    <div key={s.slug} className="rounded-lg border border-ink-700 px-3 py-2.5">
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-xs font-medium text-slate-200">{s.name}</p>
                        <Badge tone={s.enabled ? "good" : "neutral"}>v{s.version}</Badge>
                      </div>
                      <p className="mt-1 text-2xs leading-relaxed text-slate-500">{s.description}</p>
                      <p className="mt-1.5 font-mono text-2xs text-slate-600">
                        triggers: {s.triggers.join(", ") || "—"}
                      </p>
                      <p className="font-mono text-2xs text-slate-600">
                        tools: {s.allowed_tools.join(", ") || "—"}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          )}

          {tab === "tools" && (
            <Panel
              title="Tools & plugins"
              subtitle="JSON-schema contracts with a hard live-trading denylist"
            >
              {tools.length === 0 ? (
                <Empty title="No tools registered" body="Tools are the only way an agent can act." />
              ) : (
                <table className="w-full">
                  <thead>
                    <tr className="border-b border-ink-700/60">
                      <th className="th">Tool</th>
                      <th className="th">Effect</th>
                      <th className="th">Scopes</th>
                      <th className="th">State</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tools.map((t) => (
                      <tr key={t.name} className="border-b border-ink-800/60 last:border-0">
                        <td className="td">
                          <p className="font-mono text-2xs text-slate-300">{t.name}</p>
                          <p className="text-2xs text-slate-600">{t.description}</p>
                        </td>
                        <td className="td">
                          <Badge tone={t.effect === "read" ? "info" : "warn"}>{t.effect}</Badge>
                        </td>
                        <td className="td font-mono text-2xs text-slate-500">
                          {t.required_scopes.join(", ") || "—"}
                        </td>
                        <td className="td">
                          <Badge tone={t.enabled ? "good" : "neutral"}>
                            {t.enabled ? "enabled" : "disabled"}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          )}

          {tab === "improve" && (
            <div className="space-y-4">
              <Panel
                title="Self-improvement analyzer"
                subtitle="Reviews past runs and records typed findings with a concrete proposal"
                actions={
                  <button className="btn btn-primary" disabled={busy} onClick={() => void runReview()}>
                    <ShieldCheck className="h-3.5 w-3.5" /> Run review
                  </button>
                }
              >
                <p className="text-2xs leading-relaxed text-slate-500">
                  The analyzer only ever writes findings with status <span className="font-mono">proposed</span>.
                  Accepting or applying a finding is a human action and is deliberately not exposed here.
                </p>
              </Panel>

              <Panel title="Findings" subtitle={`${findings.length} recorded`}>
                {findings.length === 0 ? (
                  <Empty
                    icon={<ShieldCheck className="h-6 w-6" />}
                    title="No findings yet"
                    body="Run a review to analyze recent runs for repeated failures, degradation and contract disagreements."
                  />
                ) : (
                  <ul className="divide-y divide-ink-800/60">
                    {findings.map((f) => (
                      <li key={f.id} className="py-2.5 first:pt-0 last:pb-0">
                        <div className="flex items-start justify-between gap-3">
                          <p className="min-w-0 text-xs font-medium text-slate-200">{f.title}</p>
                          <div className="flex shrink-0 items-center gap-1.5">
                            <Badge tone={severityTone(f.severity)}>{f.severity}</Badge>
                            <Badge tone="neutral">{f.status}</Badge>
                          </div>
                        </div>
                        <p className="mt-1 text-2xs leading-relaxed text-slate-500">{f.detail}</p>
                        <p className="mt-1 text-2xs leading-relaxed text-accent/80">
                          Proposal: {f.proposal}
                        </p>
                        <p className="mt-1 text-2xs text-slate-600">
                          {f.agent} · {f.kind} · {when(f.created_at)}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            </div>
          )}

          <SimulatedNote>
            Paper trading only. The agent layer can analyze, classify, notify and recommend. It has no
            live-order path, no exchange private key and no withdrawal or transfer capability.
          </SimulatedNote>
        </div>
      )}
    </Shell>
  );
}
