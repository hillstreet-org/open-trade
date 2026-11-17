"use client";

import { Plug, Power, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { McpAndTokens } from "@/components/mcp-and-tokens";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote } from "@/components/ui";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";
import type { Integration } from "@/lib/types";

export default function IntegrationsPage() {
  const [catalog, setCatalog] = useState<{ provider: string; display_name: string; description: string }[]>([]);
  const [connected, setConnected] = useState<Integration[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [c, i] = await Promise.all([api.integrationCatalog(), api.integrations()]);
      setCatalog(c);
      setConnected(i);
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

  async function connect(provider: string) {
    setBusy(provider);
    try {
      await api.connectIntegration(provider);
      await load();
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
        description="Connectors for market data, notifications and agent tooling. Credentials are held by the provider, never by Open Trade, and never enter a model context."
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
          <Panel title="Available connectors" subtitle="Register a connector to enable it for this account">
            {catalog.length === 0 ? (
              <Empty icon={<Plug className="h-6 w-6" />} title="No connectors available" body="The integration catalog is empty." />
            ) : (
              <div className="grid gap-3 sm:grid-cols-2">
                {catalog.map((c) => {
                  const existing = connected.find((i) => i.provider === c.provider);
                  return (
                    <div key={c.provider} className="rounded-lg border border-ink-700/60 bg-ink-850/50 p-3">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="text-xs font-medium text-slate-200">{c.display_name}</p>
                          <p className="mt-0.5 text-2xs leading-relaxed text-slate-500">{c.description}</p>
                        </div>
                        {existing && (
                          <Badge tone={existing.status === "connected" ? "good" : existing.status === "error" ? "bad" : "neutral"}>
                            {existing.status}
                          </Badge>
                        )}
                      </div>
                      <div className="mt-2.5 flex items-center justify-between">
                        <span className="text-2xs text-slate-600">
                          {existing ? `last sync ${ago(existing.last_sync_at)}` : "not connected"}
                        </span>
                        {existing ? (
                          <div className="flex gap-1.5">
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
                            className="btn btn-primary px-2 py-1 text-2xs"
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

          <McpAndTokens />

          <SimulatedNote>
            Connectors here are registered for the simulated workspace. No connector can place a real
            order or move real funds.
          </SimulatedNote>
        </div>
      )}
    </Shell>
  );
}
