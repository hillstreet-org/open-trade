"use client";

import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  KeyRound,
  RefreshCw,
  RotateCcw,
  Sparkles,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";

type ChainEntry = {
  position: number;
  provider_id: string;
  provider: string;
  display_name: string;
  base_url: string;
  models: string[];
  is_default: boolean;
  last_test_ok: boolean;
  last_test_error: string | null;
  last_tested_at: string | null;
  in_cooldown: boolean;
  cooldown_remaining_seconds: number;
};

type Attempt = {
  provider: string;
  model: string | null;
  ok: boolean;
  status_code: number | null;
  error: string | null;
  latency_ms: number;
};

type TestResult = {
  ok: boolean;
  provider: string | null;
  model: string | null;
  text: string | null;
  error: string | null;
  attempts: Attempt[];
};

export default function AiProvidersPage() {
  const [chain, setChain] = useState<ChainEntry[]>([]);
  const [maxAttempts, setMaxAttempts] = useState(6);
  const [cooldown, setCooldown] = useState(120);
  const [result, setResult] = useState<TestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [testing, setTesting] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api.aiChain();
      setChain(data.chain);
      setMaxAttempts(data.max_attempts);
      setCooldown(data.cooldown_seconds);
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

  async function runTest() {
    setTesting(true);
    try {
      setResult(await api.testAiChain());
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setTesting(false);
    }
  }

  async function resetCooldowns() {
    await api.resetAiChain();
    await load();
  }

  return (
    <Shell>
      <PageHeader
        title="AI Providers"
        description="The fallback chain the agents use. When a provider or model fails, the next one in the chain is tried automatically, so a single outage does not stop the agent layer."
        actions={
          <div className="flex items-center gap-2">
            <button className="btn" onClick={() => void load()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
            <button className="btn" onClick={() => void resetCooldowns()}>
              <RotateCcw className="h-3.5 w-3.5" /> Clear cooldowns
            </button>
            <button className="btn btn-primary" onClick={() => void runTest()} disabled={testing}>
              <Sparkles className={`h-3.5 w-3.5 ${testing ? "animate-pulse" : ""}`} /> Test chain
            </button>
          </div>
        }
      />

      {loading ? (
        <Panel>
          <Loading label="Loading provider chain" />
        </Panel>
      ) : error && !chain.length ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-ink-700/60 bg-ink-850/40 px-3 py-2.5">
              <p className="label">Providers in chain</p>
              <p className="num mt-1 text-lg text-slate-100">{chain.length}</p>
            </div>
            <div className="rounded-lg border border-ink-700/60 bg-ink-850/40 px-3 py-2.5">
              <p className="label">Max attempts per call</p>
              <p className="num mt-1 text-lg text-slate-100">{maxAttempts}</p>
            </div>
            <div className="rounded-lg border border-ink-700/60 bg-ink-850/40 px-3 py-2.5">
              <p className="label">Failure cooldown</p>
              <p className="num mt-1 text-lg text-slate-100">{cooldown}s</p>
            </div>
          </div>

          <Panel
            title="Fallback chain"
            subtitle="Tried in this order: default provider, then providers whose last test passed, then the rest"
          >
            {chain.length === 0 ? (
              <Empty
                icon={<KeyRound className="h-5 w-5" />}
                title="No providers configured"
                body="Add an AI provider with a stored key. Until then the agent layer uses its deterministic narrator, which still produces a run record."
              />
            ) : (
              <ol className="space-y-2">
                {chain.map((entry, index) => (
                  <li key={entry.provider_id}>
                    <div className="flex items-start gap-3 rounded-lg border border-ink-700/60 bg-ink-850/40 p-3">
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-accent/10 text-2xs font-semibold text-accent">
                        {entry.position}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="text-xs font-semibold text-slate-100">
                            {entry.display_name}
                          </p>
                          <span className="font-mono text-2xs text-slate-600">
                            {entry.provider}
                          </span>
                          {entry.is_default && <Badge tone="info">default</Badge>}
                          {entry.in_cooldown ? (
                            <Badge tone="warn">
                              <Clock className="mr-1 h-2.5 w-2.5" />
                              cooldown {Math.ceil(entry.cooldown_remaining_seconds)}s
                            </Badge>
                          ) : entry.last_test_ok ? (
                            <Badge tone="good">
                              <CheckCircle2 className="mr-1 h-2.5 w-2.5" />
                              healthy
                            </Badge>
                          ) : (
                            <Badge tone="neutral">untested</Badge>
                          )}
                        </div>
                        <p className="mt-1 truncate font-mono text-2xs text-slate-600">
                          {entry.base_url}
                        </p>
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {entry.models.map((m) => (
                            <span
                              key={m}
                              className="rounded border border-ink-700/60 px-1.5 py-0.5 font-mono text-2xs text-slate-500"
                            >
                              {m}
                            </span>
                          ))}
                        </div>
                        {entry.last_test_error && (
                          <p className="mt-1 text-2xs text-danger/80">{entry.last_test_error}</p>
                        )}
                        <p className="mt-1 text-2xs text-slate-600">
                          last tested {ago(entry.last_tested_at)}
                        </p>
                      </div>
                      {index < chain.length - 1 && (
                        <ArrowRight className="mt-1 h-3.5 w-3.5 shrink-0 text-slate-700" />
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Panel>

          {result && (
            <Panel
              title="Last chain test"
              subtitle="Every provider and model tried, in order, with the outcome"
            >
              <div
                className={`mb-3 flex items-center gap-2 rounded-lg border px-3 py-2 ${
                  result.ok
                    ? "border-good/30 bg-good/10"
                    : "border-danger/30 bg-danger/10"
                }`}
              >
                {result.ok ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-good" />
                ) : (
                  <AlertTriangle className="h-3.5 w-3.5 text-danger" />
                )}
                <span className="text-2xs text-slate-300">
                  {result.ok
                    ? `Answered by ${result.provider} (${result.model})`
                    : result.error ?? "The whole chain failed"}
                </span>
              </div>
              {result.text && (
                <p className="mb-3 rounded-lg bg-ink-850 px-3 py-2 font-mono text-2xs text-slate-400">
                  {result.text}
                </p>
              )}
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 pr-3 font-medium">#</th>
                      <th className="pb-2 pr-3 font-medium">Provider</th>
                      <th className="pb-2 pr-3 font-medium">Model</th>
                      <th className="pb-2 pr-3 font-medium">Result</th>
                      <th className="pb-2 pr-3 text-right font-medium">Latency</th>
                      <th className="pb-2 font-medium">Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.attempts.map((a, i) => (
                      <tr key={`${a.provider}-${a.model}-${i}`} className="border-b border-ink-800/60 last:border-0">
                        <td className="py-2 pr-3 num text-slate-600">{i + 1}</td>
                        <td className="py-2 pr-3 text-slate-300">{a.provider}</td>
                        <td className="py-2 pr-3 font-mono text-2xs text-slate-500">
                          {a.model ?? "—"}
                        </td>
                        <td className="py-2 pr-3">
                          {a.ok ? (
                            <span className="inline-flex items-center gap-1 text-good">
                              <CheckCircle2 className="h-3 w-3" /> ok
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-danger">
                              <XCircle className="h-3 w-3" /> failed
                            </span>
                          )}
                        </td>
                        <td className="py-2 pr-3 num text-right text-slate-500">
                          {a.latency_ms}ms
                        </td>
                        <td className="py-2 text-2xs text-slate-600">
                          {a.error ?? (a.status_code ? `HTTP ${a.status_code}` : "—")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          )}
        </div>
      )}
    </Shell>
  );
}
