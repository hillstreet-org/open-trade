"use client";

import {
  AlertTriangle,
  CheckCircle2,
  KeyRound,
  Plus,
  PlugZap,
  RefreshCw,
  ShieldOff,
  Trash2,
  XCircle,
  Zap,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";
import type { AIProvider, AIProviderCatalogEntry, AIProviderTestResult } from "@/lib/types";

const PROVIDER_LABEL: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  openrouter: "OpenRouter",
  openai_compatible: "Custom OpenAI-compatible",
};

export default function AIProvidersPage() {
  const [catalog, setCatalog] = useState<AIProviderCatalogEntry[]>([]);
  const [providers, setProviders] = useState<AIProvider[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "good" | "bad" | "warn"; text: string } | null>(null);
  const [tests, setTests] = useState<Record<string, AIProviderTestResult>>({});

  // add form
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState({
    provider: "openai" as AIProvider["provider"],
    display_name: "OpenAI",
    base_url: "",
    api_key: "",
    model_list: "",
    is_default: false,
  });

  // rotate form
  const [rotating, setRotating] = useState<string | null>(null);
  const [rotateKey, setRotateKey] = useState("");

  const load = useCallback(async () => {
    try {
      const [c, p] = await Promise.all([api.providerCatalog(), api.providers()]);
      setCatalog(c);
      setProviders(p);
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

  function pickProvider(provider: AIProvider["provider"]) {
    const entry = catalog.find((c) => c.provider === provider);
    setForm({
      ...form,
      provider,
      display_name: entry?.display_name ?? PROVIDER_LABEL[provider],
      base_url: provider === "openai_compatible" ? (entry?.base_url ?? "") : "",
      model_list: (entry?.default_models ?? []).join(", "),
    });
  }

  async function addProvider(e: React.FormEvent) {
    e.preventDefault();
    setBusy("add");
    setNotice(null);
    try {
      await api.createProvider({
        provider: form.provider,
        display_name: form.display_name,
        base_url: form.base_url || undefined,
        api_key: form.api_key,
        model_list: form.model_list
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        is_default: form.is_default,
      });
      setNotice({ tone: "good", text: "Provider added. The key is encrypted and shown masked only." });
      setForm({ ...form, api_key: "" });
      setShowAdd(false);
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function runTest(id: string) {
    setBusy(`test:${id}`);
    setNotice(null);
    try {
      const result = await api.testProvider(id);
      setTests((prev) => ({ ...prev, [id]: result }));
      setNotice({
        tone: result.ok ? "good" : "bad",
        text: result.ok
          ? `Connection OK — ${result.model_count} models in ${result.latency_ms} ms.`
          : `Connection failed: ${result.error ?? "unknown error"}`,
      });
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function reconnect(id: string) {
    setBusy(`reconnect:${id}`);
    setNotice(null);
    try {
      const result = await api.reconnectProvider(id);
      setNotice({
        tone: result.state === "connected" ? "good" : result.state === "needs_key" ? "bad" : "warn",
        text: result.detail,
      });
      // A rejected key is the one case where the user must act: open the
      // rotate form for them rather than leaving them to hunt for it.
      if (result.state === "needs_key") {
        setRotating(id);
        setRotateKey("");
      }
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function rotate(id: string) {
    if (!rotateKey.trim()) return;
    setBusy(`rotate:${id}`);
    try {
      await api.rotateProviderKey(id, rotateKey.trim());
      setRotateKey("");
      setRotating(null);
      setNotice({ tone: "good", text: "Key rotated. The previous key is no longer stored." });
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function revoke(id: string) {
    setBusy(`revoke:${id}`);
    try {
      await api.revokeProviderKey(id);
      setNotice({ tone: "good", text: "Key revoked and destroyed. The provider is disabled." });
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function remove(id: string) {
    setBusy(`delete:${id}`);
    try {
      await api.deleteProvider(id);
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function toggle(p: AIProvider, field: "enabled" | "is_default") {
    setBusy(`patch:${p.id}`);
    try {
      await api.updateProvider(p.id, { [field]: !p[field] });
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  return (
    <Shell>
      <PageHeader
        title="AI Provider Manager"
        description="Model providers used by the research agents. API keys are encrypted server-side, returned masked, and can be tested, rotated, revoked or reconnected when one expires."
        actions={
          <button className="btn btn-primary" onClick={() => setShowAdd((v) => !v)}>
            <Plus className="h-3.5 w-3.5" /> Add provider
          </button>
        }
      />

      {notice && (
        <div
          className={`mb-4 flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
            notice.tone === "good"
              ? "border-accent/30 bg-accent/10 text-accent"
              : notice.tone === "warn"
                ? "border-warn/30 bg-warn/10 text-warn"
                : "border-danger/30 bg-danger/10 text-danger"
          }`}
        >
          {notice.tone === "good" ? (
            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          ) : (
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          )}
          <span className="leading-relaxed">{notice.text}</span>
        </div>
      )}

      {showAdd && (
        <Panel title="Add a provider" subtitle="The key is encrypted before it is stored" className="mb-4">
          <form onSubmit={addProvider} className="grid gap-3 md:grid-cols-2">
            <div>
              <label className="label mb-1 block">Provider type</label>
              <select
                className="input"
                value={form.provider}
                onChange={(e) => pickProvider(e.target.value as AIProvider["provider"])}
              >
                {catalog.map((c) => (
                  <option key={c.provider} value={c.provider}>
                    {c.display_name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label mb-1 block">Display name</label>
              <input
                className="input"
                required
                value={form.display_name}
                onChange={(e) => setForm({ ...form, display_name: e.target.value })}
              />
            </div>
            <div className="md:col-span-2">
              <label className="label mb-1 block">
                Base URL{" "}
                <span className="normal-case text-slate-600">
                  {form.provider === "openai_compatible"
                    ? "(required for a custom endpoint)"
                    : "(optional — leave blank for the provider default)"}
                </span>
              </label>
              <input
                className="input num"
                placeholder={
                  catalog.find((c) => c.provider === form.provider)?.base_url ?? "https://…"
                }
                value={form.base_url}
                onChange={(e) => setForm({ ...form, base_url: e.target.value })}
              />
            </div>
            <div className="md:col-span-2">
              <label className="label mb-1 block">API key</label>
              <input
                className="input num"
                type="password"
                required
                minLength={8}
                autoComplete="off"
                placeholder="Paste the key — it is never shown again"
                value={form.api_key}
                onChange={(e) => setForm({ ...form, api_key: e.target.value })}
              />
              <p className="mt-1 text-2xs text-slate-600">
                Stored as ciphertext with a named secret reference. The API returns only a masked
                form such as <span className="num">sk-or-v1-…2196</span>.
              </p>
            </div>
            <div className="md:col-span-2">
              <label className="label mb-1 block">Models (comma separated)</label>
              <input
                className="input num"
                value={form.model_list}
                onChange={(e) => setForm({ ...form, model_list: e.target.value })}
              />
            </div>
            <div className="flex items-center gap-2 md:col-span-2">
              <input
                id="is_default"
                type="checkbox"
                checked={form.is_default}
                onChange={(e) => setForm({ ...form, is_default: e.target.checked })}
              />
              <label htmlFor="is_default" className="text-xs text-slate-400">
                Make this the default provider
              </label>
            </div>
            <div className="flex gap-2 md:col-span-2">
              <button className="btn btn-primary" type="submit" disabled={busy === "add"}>
                {busy === "add" ? "Saving…" : "Save provider"}
              </button>
              <button className="btn" type="button" onClick={() => setShowAdd(false)}>
                Cancel
              </button>
            </div>
          </form>
        </Panel>
      )}

      {loading ? (
        <Panel>
          <Loading label="Loading providers" />
        </Panel>
      ) : error && !providers.length ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : providers.length === 0 ? (
        <Panel>
          <Empty
            icon={<KeyRound className="h-6 w-6" />}
            title="No providers configured"
            body="Add OpenAI, Anthropic, OpenRouter or a custom OpenAI-compatible endpoint. Keys are encrypted server-side and never returned in plaintext."
            action={
              <button className="btn btn-primary" onClick={() => setShowAdd(true)}>
                <Plus className="h-3.5 w-3.5" /> Add the first provider
              </button>
            }
          />
        </Panel>
      ) : (
        <div className="space-y-3">
          {providers.map((p) => {
            const test = tests[p.id];
            const revoked = Boolean(p.revoked_at);
            return (
              <Panel key={p.id} bodyClassName="p-0">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-ink-800/60 px-4 py-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold text-slate-100">{p.display_name}</h3>
                      <Badge tone="neutral">{PROVIDER_LABEL[p.provider] ?? p.provider}</Badge>
                      {p.is_default && <Badge tone="info">default</Badge>}
                      {revoked ? (
                        <Badge tone="bad">revoked</Badge>
                      ) : p.enabled ? (
                        <Badge tone="good">enabled</Badge>
                      ) : (
                        <Badge tone="warn">disabled</Badge>
                      )}
                      {p.last_test_ok === true && <Badge tone="good">test ok</Badge>}
                      {p.last_test_ok === false && <Badge tone="bad">test failed</Badge>}
                    </div>
                    <p className="num mt-1 truncate text-2xs text-slate-600">{p.base_url}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      className="btn"
                      onClick={() => void runTest(p.id)}
                      disabled={busy === `test:${p.id}` || !p.has_key}
                      title={p.has_key ? "Call the provider's models endpoint" : "No key stored"}
                    >
                      <Zap className="h-3.5 w-3.5" />
                      {busy === `test:${p.id}` ? "Testing…" : "Test"}
                    </button>
                    <button
                      className="btn"
                      onClick={() => void reconnect(p.id)}
                      disabled={busy === `reconnect:${p.id}`}
                      title="Re-check the stored key and re-enable the provider if it is valid again"
                    >
                      <PlugZap className="h-3.5 w-3.5" />
                      {busy === `reconnect:${p.id}` ? "Reconnecting…" : "Reconnect"}
                    </button>
                    <button
                      className="btn"
                      onClick={() => {
                        setRotating(rotating === p.id ? null : p.id);
                        setRotateKey("");
                      }}
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Rotate
                    </button>
                    <button
                      className="btn btn-danger"
                      onClick={() => void revoke(p.id)}
                      disabled={!p.has_key || busy === `revoke:${p.id}`}
                    >
                      <ShieldOff className="h-3.5 w-3.5" /> Revoke
                    </button>
                    <button
                      className="btn"
                      onClick={() => void remove(p.id)}
                      disabled={busy === `delete:${p.id}`}
                      title="Delete this provider row"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <div className="grid gap-3 px-4 py-3 text-xs md:grid-cols-3">
                  <div>
                    <p className="label">API key</p>
                    <p className="num mt-1 text-slate-300">
                      {p.api_key_masked ?? <span className="text-slate-600">no key stored</span>}
                    </p>
                    {p.api_key_fingerprint && (
                      <p className="num mt-0.5 text-2xs text-slate-600">
                        fingerprint {p.api_key_fingerprint}
                      </p>
                    )}
                    {p.api_key_secret_ref && (
                      <p className="num mt-0.5 truncate text-2xs text-slate-600">
                        ref {p.api_key_secret_ref}
                      </p>
                    )}
                  </div>
                  <div>
                    <p className="label">Models</p>
                    <p className="mt-1 leading-relaxed text-slate-400">
                      {p.model_list.length ? p.model_list.join(", ") : "—"}
                    </p>
                  </div>
                  <div>
                    <p className="label">Last test</p>
                    <p className="mt-1 text-slate-400">
                      {p.last_tested_at ? ago(p.last_tested_at) : "never"}
                    </p>
                    {p.last_test_error && (
                      <p className="mt-0.5 text-2xs text-danger">{p.last_test_error}</p>
                    )}
                    {test && (
                      <p className="mt-0.5 text-2xs text-slate-600">
                        {test.ok
                          ? `${test.model_count} models · ${test.latency_ms} ms`
                          : `HTTP ${test.status_code ?? "—"}`}
                      </p>
                    )}
                  </div>
                </div>

                {rotating === p.id && (
                  <div className="flex flex-wrap items-end gap-2 border-t border-ink-800/60 px-4 py-3">
                    <div className="min-w-0 flex-1">
                      <label className="label mb-1 block">New API key</label>
                      <input
                        className="input num"
                        type="password"
                        autoComplete="off"
                        placeholder="Paste the replacement key"
                        value={rotateKey}
                        onChange={(e) => setRotateKey(e.target.value)}
                      />
                    </div>
                    <button
                      className="btn btn-primary"
                      onClick={() => void rotate(p.id)}
                      disabled={busy === `rotate:${p.id}` || rotateKey.trim().length < 8}
                    >
                      {busy === `rotate:${p.id}` ? "Rotating…" : "Rotate key"}
                    </button>
                  </div>
                )}

                <div className="flex flex-wrap gap-3 border-t border-ink-800/60 px-4 py-2 text-2xs">
                  <button
                    className="text-slate-500 hover:text-slate-300"
                    onClick={() => void toggle(p, "enabled")}
                    disabled={revoked}
                  >
                    {p.enabled ? "Disable" : "Enable"}
                  </button>
                  <button
                    className="text-slate-500 hover:text-slate-300"
                    onClick={() => void toggle(p, "is_default")}
                    disabled={revoked || p.is_default}
                  >
                    Set as default
                  </button>
                </div>
              </Panel>
            );
          })}
        </div>
      )}

      <div className="mt-4 flex items-start gap-2 rounded-lg border border-ink-700/60 bg-ink-900/40 px-3 py-2">
        {providers.some((p) => p.last_test_ok === false) ? (
          <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-danger" />
        ) : (
          <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-600" />
        )}
        <p className="text-2xs leading-relaxed text-slate-600">
          Keys are encrypted with the application secrets key and stored as ciphertext plus a named
          reference. No endpoint returns a plaintext key, and revoking destroys the stored
          ciphertext. Provider calls are made only when you press Test or Reconnect.
        </p>
      </div>
    </Shell>
  );
}
