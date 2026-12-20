"use client";

import { Plug, PlugZap, Power, RefreshCw, Trash2, Wrench, ShieldCheck, ShieldOff, KeyRound, CheckCircle2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { McpAndTokens } from "@/components/mcp-and-tokens";
import { Badge, Empty, ErrorState, Loading, Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";
import type { Integration } from "@/lib/types";

type ToolContract = {
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  effect: string;
  connector: string;
  permission: string;
};

type ComposioApp = {
  id: string;
  app_slug: string;
  app_name: string;
  status: string;
  account_label: string | null;
};

/** Per-connector presentation. A catalog entry with no entry here still renders
 *  with a sensible default rather than a blank card. */
const PRESENTATION: Record<string, { category: string; auth: string; glyph: string }> = {
  open_connect: { category: "Trading workspace", auth: "OAuth 2.0", glyph: "OC" },
  composio: { category: "App connectors", auth: "OAuth 2.0", glyph: "CO" },
  binance_public: { category: "Market data", auth: "Public — no key", glyph: "BN" },
};

export default function IntegrationsPage() {
  const [catalog, setCatalog] = useState<{ provider: string; display_name: string; description: string }[]>([]);
  const [connected, setConnected] = useState<Integration[]>([]);
  const [tools, setTools] = useState<ToolContract[]>([]);
  const [denylist, setDenylist] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  // Composio: providers and OAuth are managed inside Composio; this page only
  // reads that state and imports the connected apps.
  const [composio, setComposio] = useState<{ connected: ComposioApp[]; error: string | null }>({
    connected: [],
    error: null,
  });

  const load = useCallback(async () => {
    try {
      const [c, i, t, d] = await Promise.all([
        api.integrationCatalog(),
        api.integrations(),
        api.toolContracts().catch(() => ({ tools: [] as ToolContract[] })),
        api.toolDenylist().catch(() => ({ denylist: [] as string[] })),
      ]);
      setCatalog(c);
      setConnected(i);
      setTools(t.tools ?? []);
      setDenylist(d.denylist ?? []);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadComposio = useCallback(async () => {
    try {
      const res = await api.composioConnected();
      setComposio({ connected: res.connected, error: null });
    } catch (err) {
      // A 409 means Composio is not configured on this server. That is a real
      // state worth showing, not an empty list that reads as "you have no apps".
      setComposio({ connected: [], error: err instanceof Error ? err.message : String(err) });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void loadComposio();
  }, [loadComposio]);

  async function connect(provider: string) {
    setBusy(provider);
    try {
      // OAuth connectors go through the three-step handshake; a public data
      // source connects immediately. The API decides which, so the page asks
      // for an authorize URL and only falls back to a direct connect when the
      // provider has no OAuth flow.
      try {
        const auth = await api.authorizeIntegration(provider);
        if (auth?.authorize_url) {
          window.location.href = auth.authorize_url;
          return;
        }
      } catch {
        // No OAuth flow for this provider — fall through to a direct connect.
      }
      await api.connectIntegration(provider);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function reconnectConnector(id: string) {
    setBusy(`reconnect:${id}`);
    try {
      const res = await api.reconnectIntegration(id);
      // An OAuth connector answers with a fresh authorize URL; send the user
      // there to re-run the handshake they drive themselves.
      if (res.authorize_url) {
        window.location.href = res.authorize_url;
        return;
      }
      setNotice(
        res.status === "connected"
          ? `${res.display_name} is connected again.`
          : `${res.display_name}: ${res.last_error ?? res.status}`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function syncComposio() {
    setBusy("composio:sync");
    try {
      const res = await api.composioSync();
      setNotice(
        `Synced ${res.total} app${res.total === 1 ? "" : "s"} from Composio (${res.created} new, ${res.updated} updated).`,
      );
      await Promise.all([load(), loadComposio()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Shell>
      <PageHeader
        title="Integrations"
        description="Connect the apps your agents work with. Credentials stay with the provider — Open Trade stores a connection reference, never a password — and every tool a connector exposes is declared with a JSON-Schema contract and checked against a hard live-trading denylist."
        actions={
          <button className="btn" onClick={() => void load()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        }
      />

      {loading ? (
        <Panel>
          <Loading label="Loading integrations" />
        </Panel>
      ) : error && !catalog.length ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          {error && (
            <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-2xs text-danger">
              {error}
            </div>
          )}

          {notice && (
            <div className="rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-2xs text-accent">
              {notice}
            </div>
          )}

          <Panel
            title="Composio app connectors"
            subtitle="Manage providers and sign in with OAuth inside Composio, then sync the connected apps into Open Trade"
          >
            {composio.error ? (
              <div className="rounded-lg border border-warn/30 bg-warn/10 px-3 py-2 text-2xs text-warn">
                {composio.error}
              </div>
            ) : composio.connected.length === 0 ? (
              <Empty
                icon={<Plug className="h-6 w-6" />}
                title="No apps connected in Composio"
                body="Connect an app in Composio, then press Sync to import it here."
              />
            ) : (
              <ul className="divide-y divide-ink-800/60">
                {composio.connected.map((a) => (
                  <li key={a.id} className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                    <div className="min-w-0">
                      <p className="truncate text-xs font-medium text-slate-200">{a.app_name}</p>
                      <p className="text-2xs text-slate-600">
                        {a.app_slug}
                        {a.account_label ? ` · ${a.account_label}` : ""}
                      </p>
                    </div>
                    <Badge tone={a.status === "connected" || a.status === "active" ? "good" : "neutral"}>
                      {a.status}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-3 flex items-center justify-between gap-2 border-t border-ink-800/60 pt-2.5">
              <span className="text-2xs text-slate-600">
                Open Trade stores only Composio&apos;s account id — never the OAuth token.
              </span>
              <button
                className="btn btn-primary shrink-0 px-2.5 py-1 text-2xs"
                disabled={busy === "composio:sync"}
                onClick={() => void syncComposio()}
              >
                <RefreshCw className={`h-3 w-3 ${busy === "composio:sync" ? "animate-spin" : ""}`} />
                {busy === "composio:sync" ? "Syncing…" : "Sync from Composio"}
              </button>
            </div>
          </Panel>

          <Panel title="Connectors" subtitle="Connect an app to make its tools available to your agents">
            {catalog.length === 0 ? (
              <Empty icon={<Plug className="h-6 w-6" />} title="No connectors available" body="The integration catalog is empty." />
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {catalog.map((c) => {
                  const existing = connected.find((i) => i.provider === c.provider);
                  const meta = PRESENTATION[c.provider] ?? {
                    category: "Connector",
                    auth: "OAuth 2.0",
                    glyph: c.provider.slice(0, 2).toUpperCase(),
                  };
                  const connectorTools = tools.filter((t) => t.connector === c.provider);
                  const isConnected = existing?.status === "connected";
                  return (
                    <div
                      key={c.provider}
                      className="flex flex-col rounded-xl border border-ink-700/60 bg-ink-850/40 p-3.5 transition hover:border-ink-600"
                    >
                      <div className="flex items-start gap-2.5">
                        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent/10 text-2xs font-semibold tracking-wide text-accent">
                          {meta.glyph}
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <p className="truncate text-xs font-semibold text-slate-100">{c.display_name}</p>
                            {isConnected && <CheckCircle2 className="h-3 w-3 shrink-0 text-good" />}
                          </div>
                          <p className="text-2xs text-slate-600">{meta.category}</p>
                        </div>
                        <Badge
                          tone={isConnected ? "good" : existing?.status === "error" ? "bad" : "neutral"}
                        >
                          {existing?.status ?? "available"}
                        </Badge>
                      </div>

                      <p className="mt-2 min-h-[2.5rem] text-2xs leading-relaxed text-slate-500">
                        {c.description}
                      </p>

                      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-2xs text-slate-600">
                        <span className="inline-flex items-center gap-1 rounded border border-ink-700/60 px-1.5 py-0.5">
                          <KeyRound className="h-2.5 w-2.5" /> {meta.auth}
                        </span>
                        <span className="inline-flex items-center gap-1 rounded border border-ink-700/60 px-1.5 py-0.5">
                          <Wrench className="h-2.5 w-2.5" /> {connectorTools.length} tool
                          {connectorTools.length === 1 ? "" : "s"}
                        </span>
                      </div>

                      <div className="mt-3 flex items-center justify-between gap-2 border-t border-ink-800/60 pt-2.5">
                        <span className="truncate text-2xs text-slate-600">
                          {existing ? `last sync ${ago(existing.last_sync_at)}` : "not connected"}
                        </span>
                        {existing ? (
                          <div className="flex shrink-0 gap-1.5">
                            <button
                              className="btn px-2 py-1 text-2xs"
                              disabled={busy === existing.id}
                              onClick={async () => {
                                setBusy(existing.id);
                                try {
                                  await api.syncIntegration(existing.id);
                                  await load();
                                } catch (err) {
                                  setError(err instanceof Error ? err.message : String(err));
                                } finally {
                                  setBusy(null);
                                }
                              }}
                            >
                              <RefreshCw className={`h-3 w-3 ${busy === existing.id ? "animate-spin" : ""}`} /> Sync
                            </button>
                            <button
                              className="btn px-2 py-1 text-2xs"
                              disabled={busy === `reconnect:${existing.id}`}
                              title="Re-run the handshake for an expired key or session"
                              onClick={() => void reconnectConnector(existing.id)}
                            >
                              <PlugZap
                                className={`h-3 w-3 ${busy === `reconnect:${existing.id}` ? "animate-pulse" : ""}`}
                              />
                              Reconnect
                            </button>
                            <button
                              className="btn px-2 py-1 text-2xs"
                              onClick={async () => {
                                await api.updateIntegration(existing.id, { enabled: !existing.enabled });
                                await load();
                              }}
                            >
                              <Power className="h-3 w-3" /> {existing.enabled ? "Disable" : "Enable"}
                            </button>
                            <button
                              className="btn btn-danger px-2 py-1 text-2xs"
                              onClick={async () => {
                                await api.disconnectIntegration(existing.id);
                                await load();
                              }}
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        ) : (
                          <button
                            className="btn btn-primary shrink-0 px-2.5 py-1 text-2xs"
                            disabled={busy === c.provider}
                            onClick={() => void connect(c.provider)}
                          >
                            {busy === c.provider ? "Connecting…" : "Connect"}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Panel>

          <Panel title="Connected" subtitle="Active connectors for this account">
            {connected.length === 0 ? (
              <Empty
                title="Nothing connected"
                body="Connect a provider above. Open Trade stores only a connection reference — never the provider's credentials."
              />
            ) : (
              <ul className="divide-y divide-ink-800/60">
                {connected.map((i) => (
                  <li key={i.id} className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                    <div className="min-w-0">
                      <p className="truncate text-xs font-medium text-slate-200">{i.display_name}</p>
                      <p className="text-2xs text-slate-600">
                        {i.provider} · scopes: {i.scopes.join(", ") || "none"}
                      </p>
                      {i.last_error && <p className="text-2xs text-danger">{i.last_error}</p>}
                    </div>
                    <Badge tone={i.enabled ? "good" : "neutral"}>{i.enabled ? "enabled" : "disabled"}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <Panel
            title="Tool contracts"
            subtitle="Every tool a connector exposes, with its JSON-Schema input and declared effect"
          >
            {tools.length === 0 ? (
              <Empty
                icon={<Wrench className="h-5 w-5" />}
                title="No tool contracts"
                body="The tool catalogue is empty or the API is unreachable."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 pr-3 font-medium">Tool</th>
                      <th className="pb-2 pr-3 font-medium">Connector</th>
                      <th className="pb-2 pr-3 font-medium">Effect</th>
                      <th className="pb-2 pr-3 font-medium">Permission</th>
                      <th className="pb-2 font-medium">Arguments</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tools.map((t) => {
                      const props = Object.keys(
                        (t.input_schema?.properties as Record<string, unknown>) ?? {},
                      );
                      return (
                        <tr key={t.name} className="border-b border-ink-800/60 last:border-0">
                          <td className="py-2 pr-3">
                            <p className="font-medium text-slate-200">{t.name}</p>
                            <p className="text-2xs text-slate-600">{t.description}</p>
                          </td>
                          <td className="py-2 pr-3 text-slate-400">{t.connector}</td>
                          <td className="py-2 pr-3">
                            <Badge tone={t.effect === "paper" ? "warn" : "info"}>{t.effect}</Badge>
                          </td>
                          <td className="py-2 pr-3 font-mono text-2xs text-slate-500">{t.permission}</td>
                          <td className="py-2 font-mono text-2xs text-slate-500">
                            {props.length ? props.join(", ") : "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <Panel
            title="Live-trading denylist"
            subtitle="Refused at contract registration and again at call validation"
          >
            <div className="mb-2 flex items-center gap-2">
              <ShieldCheck className="h-3.5 w-3.5 text-good" />
              <span className="text-2xs text-slate-400">
                Enforced. No flag, role or environment variable turns this off.
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {denylist.length === 0 ? (
                <span className="text-2xs text-slate-600">Denylist unavailable.</span>
              ) : (
                denylist.map((term) => (
                  <span
                    key={term}
                    className="inline-flex items-center gap-1 rounded border border-danger/25 bg-danger/5 px-1.5 py-0.5 font-mono text-2xs text-danger/90"
                  >
                    <ShieldOff className="h-2.5 w-2.5" /> {term}
                  </span>
                ))
              )}
            </div>
          </Panel>

          <McpAndTokens />
        </div>
      )}
    </Shell>
  );
}
