"use client";

import { Copy, KeyRound, Plus, Server, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Empty, Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type { CreatedToken, McpServer, McpTemplate, PersonalToken, TokenScope } from "@/lib/types-readonly";

/**
 * Custom MCP servers and personal tokens.
 *
 * Modelled on Binance's agent-native MCP server: an agent connects *in* to call
 * this platform, or our agent calls *out* to a server you host. The token is
 * shown once and only a hash is kept, so the UI must make that unmissable.
 */
export function McpAndTokens() {
  const [servers, setServers] = useState<McpServer[]>([]);
  const [templates, setTemplates] = useState<McpTemplate[]>([]);
  const [tokens, setTokens] = useState<PersonalToken[]>([]);
  const [scopes, setScopes] = useState<TokenScope[]>([]);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [accountRole, setAccountRole] = useState<string>("");
  const [adminGrants, setAdminGrants] = useState<string[]>([]);
  const [created, setCreated] = useState<CreatedToken | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  // new-server form
  const [slug, setSlug] = useState("");
  const [endpoint, setEndpoint] = useState("");
  const [direction, setDirection] = useState<"inbound" | "outbound">("inbound");

  // new-token form
  const [tokenName, setTokenName] = useState("");
  const [tokenKind, setTokenKind] = useState<"personal" | "developer" | "mcp">("personal");
  const [picked, setPicked] = useState<string[]>(["market:read"]);

  const load = useCallback(async () => {
    const [s, t, k, sc] = await Promise.allSettled([
      api.mcpServers(),
      api.mcpTemplates(),
      api.tokens(),
      api.tokenScopes(),
    ]);
    if (s.status === "fulfilled") setServers(s.value);
    if (t.status === "fulfilled") setTemplates(t.value);
    if (k.status === "fulfilled") setTokens(k.value);
    if (sc.status === "fulfilled") {
      setScopes(sc.value.scopes);
      setExcluded(sc.value.excluded);
      setAccountRole(sc.value.account_role ?? "");
      setAdminGrants(sc.value.admin_grants ?? []);
    }
    const failed = [s, t, k, sc].find((r) => r.status === "rejected");
    setError(
      failed && failed.status === "rejected"
        ? failed.reason instanceof Error
          ? failed.reason.message
          : String(failed.reason)
        : null,
    );
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function addServer(e: React.FormEvent) {
    e.preventDefault();
    setBusy("server");
    setError(null);
    try {
      await api.createMcp({
        slug: slug.trim().toLowerCase(),
        display_name: slug.trim(),
        direction,
        transport: "http",
        endpoint_url: endpoint.trim() || null,
        tools: [],
      });
      setSlug("");
      setEndpoint("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function useTemplate(t: McpTemplate) {
    setBusy(`tpl:${t.id}`);
    setError(null);
    try {
      await api.createMcp({
        slug: t.id.replace(/_/g, "-"),
        display_name: t.label,
        description: t.description,
        direction: t.direction,
        transport: "http",
        tools: t.tools,
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function removeServer(id: string) {
    setBusy(`del:${id}`);
    try {
      await api.deleteMcp(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function mintToken(e: React.FormEvent) {
    e.preventDefault();
    setBusy("token");
    setError(null);
    try {
      const result = await api.createToken({
        name: tokenName.trim(),
        kind: tokenKind,
        scopes: picked,
      });
      setCreated(result);
      setTokenName("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function revoke(id: string) {
    setBusy(`rev:${id}`);
    try {
      await api.revokeToken(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-4">
      {error && (
        <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
          {error}
        </div>
      )}

      <Panel
        title="Custom MCP servers"
        subtitle="Connect an agent in, or let our agent call a server you host"
      >
        <div className="mb-3 flex flex-wrap gap-1.5">
          {templates.map((t) => (
            <button
              key={t.id}
              className="btn px-2 py-1 text-2xs"
              disabled={busy === `tpl:${t.id}`}
              onClick={() => void useTemplate(t)}
              title={t.description}
            >
              <Plus className="h-3 w-3" /> {t.label}
            </button>
          ))}
        </div>

        <form onSubmit={addServer} className="mb-3 grid gap-2 sm:grid-cols-[1fr_1fr_auto_auto]">
          <input
            className="input"
            placeholder="slug (e.g. my-agent)"
            value={slug}
            onChange={(e) => setSlug(e.target.value)}
            required
          />
          <input
            className="input"
            placeholder="endpoint URL (outbound only)"
            value={endpoint}
            onChange={(e) => setEndpoint(e.target.value)}
          />
          <select
            className="input"
            value={direction}
            onChange={(e) => setDirection(e.target.value as "inbound" | "outbound")}
          >
            <option value="inbound">inbound</option>
            <option value="outbound">outbound</option>
          </select>
          <button className="btn btn-primary" type="submit" disabled={busy === "server"}>
            {busy === "server" ? "Adding…" : "Add"}
          </button>
        </form>

        {servers.length === 0 ? (
          <Empty
            icon={<Server className="h-6 w-6" />}
            title="No custom MCP servers"
            body="Add one above, or start from a template. Inbound lets an external agent call this platform; outbound lets our agent call yours."
          />
        ) : (
          <ul className="divide-y divide-ink-800/60">
            {servers.map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-3 py-2.5 first:pt-0">
                <div className="min-w-0">
                  <p className="flex items-center gap-1.5 truncate text-xs font-medium text-slate-200">
                    {s.display_name}
                    <Badge tone={s.direction === "inbound" ? "good" : "neutral"}>
                      {s.direction}
                    </Badge>
                    <Badge tone="neutral">{s.transport}</Badge>
                  </p>
                  <p className="truncate text-2xs text-slate-600">
                    {s.slug}
                    {s.endpoint_url ? ` · ${s.endpoint_url}` : ""} ·{" "}
                    {s.has_credential ? "credential referenced" : "no credential"}
                  </p>
                </div>
                <button
                  className="btn btn-danger shrink-0 px-2 py-1 text-2xs"
                  onClick={() => void removeServer(s.id)}
                  disabled={busy === `del:${s.id}`}
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel
        title="Personal & developer tokens"
        subtitle="Authenticate an agent against this API"
      >
        {created && (
          <div className="mb-3 rounded-lg border border-warn/40 bg-warn/10 p-3">
            <p className="text-2xs font-semibold uppercase tracking-wide text-warn">
              Copy this now — it is shown once
            </p>
            <div className="mt-1.5 flex items-center gap-2">
              <code className="num min-w-0 flex-1 break-all rounded bg-ink-950 px-2 py-1.5 text-2xs text-slate-200">
                {created.token}
              </code>
              <button
                className="btn shrink-0"
                onClick={() => void navigator.clipboard?.writeText(created.token)}
              >
                <Copy className="h-3.5 w-3.5" />
              </button>
            </div>
            <p className="mt-1.5 text-2xs leading-relaxed text-slate-500">{created.warning}</p>
          </div>
        )}

        <form onSubmit={mintToken} className="mb-3 space-y-2">
          <div className="grid gap-2 sm:grid-cols-[1fr_auto_auto]">
            <input
              className="input"
              placeholder="token name (e.g. my-chatgpt-plugin)"
              value={tokenName}
              onChange={(e) => setTokenName(e.target.value)}
              required
            />
            <select
              className="input"
              value={tokenKind}
              onChange={(e) => setTokenKind(e.target.value as typeof tokenKind)}
            >
              <option value="personal">personal</option>
              <option value="developer">developer</option>
              <option value="mcp">mcp</option>
            </select>
            <button className="btn btn-primary" type="submit" disabled={busy === "token"}>
              <KeyRound className="h-3.5 w-3.5" />
              {busy === "token" ? "Minting…" : "Generate"}
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {scopes.map((s) => {
              const on = picked.includes(s.id);
              return (
                <button
                  key={s.id}
                  type="button"
                  title={s.description}
                  onClick={() =>
                    setPicked((p) => (on ? p.filter((x) => x !== s.id) : [...p, s.id]))
                  }
                  className={`rounded-md border px-2 py-1 text-2xs transition ${
                    on
                      ? "border-accent/40 bg-accent/10 text-accent"
                      : "border-ink-700 text-slate-500 hover:text-slate-300"
                  }`}
                >
                  {s.full_access && "\u2605 "}
                  {s.label}
                </button>
              );
            })}
          </div>

          {adminGrants.length > 0 && (
            <p className="text-2xs leading-relaxed text-slate-600">
              <span className="text-slate-500">Full admin control</span> grants every permission of
              your <span className="text-slate-400">{accountRole}</span> role ({adminGrants.length}):{" "}
              {adminGrants.join(", ")}. It cannot exceed the role, and no permission here can place a
              live order or move funds.
            </p>
          )}
          {excluded.length > 0 && (
            <p className="text-2xs leading-relaxed text-slate-600">
              Never available to any token: {excluded.join(", ")}.
            </p>
          )}
        </form>

        {tokens.length === 0 ? (
          <Empty
            icon={<KeyRound className="h-6 w-6" />}
            title="No tokens yet"
            body="Generate one above. Only a hash is stored, so a lost token must be replaced, not recovered."
          />
        ) : (
          <ul className="divide-y divide-ink-800/60">
            {tokens.map((t) => (
              <li key={t.id} className="flex items-center justify-between gap-3 py-2.5 first:pt-0">
                <div className="min-w-0">
                  <p className="flex items-center gap-1.5 truncate text-xs font-medium text-slate-200">
                    {t.name}
                    <Badge tone={t.active ? "good" : "neutral"}>
                      {t.revoked ? "revoked" : t.active ? "active" : "expired"}
                    </Badge>
                    <Badge tone="neutral">{t.kind}</Badge>
                  </p>
                  <p className="truncate text-2xs text-slate-600">
                    {t.prefix}… · {t.scopes.join(", ")} · created {when(t.created_at)}
                  </p>
                </div>
                {!t.revoked && (
                  <button
                    className="btn btn-danger shrink-0 px-2 py-1 text-2xs"
                    onClick={() => void revoke(t.id)}
                    disabled={busy === `rev:${t.id}`}
                  >
                    Revoke
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
