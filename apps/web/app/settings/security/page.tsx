"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  KeyRound,
  Link2,
  ShieldCheck,
  ShieldOff,
  Smartphone,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, ErrorState, Loading, Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type { MFAEnrollment, MFARecoveryCodes, MFAStatus, OAuthIdentity } from "@/lib/types";

export default function SecurityPage() {
  const [status, setStatus] = useState<MFAStatus | null>(null);
  const [identities, setIdentities] = useState<OAuthIdentity[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "good" | "bad"; text: string } | null>(null);

  const [enrollment, setEnrollment] = useState<MFAEnrollment | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [recovery, setRecovery] = useState<MFARecoveryCodes | null>(null);
  const [disableCode, setDisableCode] = useState("");
  const [showDisable, setShowDisable] = useState(false);

  const load = useCallback(async () => {
    try {
      const [s, ids] = await Promise.all([api.mfaStatus(), api.oauthIdentities()]);
      setStatus(s);
      setIdentities(ids);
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

  async function startEnroll() {
    setBusy("enroll");
    setNotice(null);
    try {
      const e = await api.mfaEnroll();
      setEnrollment(e);
      setRecovery(null);
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function confirmEnroll(e: React.FormEvent) {
    e.preventDefault();
    setBusy("confirm");
    try {
      const r = await api.mfaEnrollConfirm(confirmCode.trim());
      setRecovery(r);
      setEnrollment(null);
      setConfirmCode("");
      setNotice({ tone: "good", text: "Two-factor authentication is now on." });
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function regenerate() {
    const code = window.prompt("Enter a current authenticator code to re-issue recovery codes:");
    if (!code) return;
    setBusy("regen");
    try {
      const r = await api.mfaRegenerateRecoveryCodes(code.trim());
      setRecovery(r);
      setNotice({ tone: "good", text: "New recovery codes issued; the old set no longer works." });
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function disable(e: React.FormEvent) {
    e.preventDefault();
    setBusy("disable");
    try {
      await api.mfaDisable(disableCode.trim());
      setShowDisable(false);
      setDisableCode("");
      setNotice({ tone: "good", text: "Two-factor authentication is off." });
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  async function unlink(id: string) {
    setBusy(`unlink:${id}`);
    try {
      await api.unlinkIdentity(id);
      await load();
    } catch (err) {
      setNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(null);
    }
  }

  function copy(text: string) {
    void navigator.clipboard?.writeText(text);
    setNotice({ tone: "good", text: "Copied to clipboard." });
  }

  return (
    <Shell>
      <PageHeader
        title="Security"
        description="Two-factor authentication, recovery codes and linked sign-in providers. MFA is mandatory for the admin role."
      />

      {notice && (
        <div
          className={`mb-4 flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
            notice.tone === "good"
              ? "border-accent/30 bg-accent/10 text-accent"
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

      {loading ? (
        <Panel>
          <Loading label="Loading security settings" />
        </Panel>
      ) : error && !status ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel
            title="Two-factor authentication"
            subtitle="TOTP via any authenticator app"
            actions={
              status?.enrolled ? (
                <Badge tone="good">enabled</Badge>
              ) : status?.required ? (
                <Badge tone="bad">required</Badge>
              ) : (
                <Badge tone="warn">off</Badge>
              )
            }
          >
            {status && (
              <div className="space-y-3 text-xs">
                <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                  <span className="text-slate-600">Status</span>
                  <span className="text-slate-300">
                    {status.enrolled ? "Enrolled" : "Not enrolled"}
                  </span>
                </div>
                <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                  <span className="text-slate-600">Required for your role</span>
                  <span className="text-slate-300">
                    {status.required ? `Yes (${status.role})` : "No"}
                  </span>
                </div>
                <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                  <span className="text-slate-600">Enrolled at</span>
                  <span className="num text-slate-300">
                    {status.enrolled_at ? when(status.enrolled_at) : "—"}
                  </span>
                </div>
                <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                  <span className="text-slate-600">Recovery codes left</span>
                  <span className="num text-slate-300">{status.recovery_codes_remaining}</span>
                </div>

                {status.required && !status.enrolled && (
                  <p className="rounded-lg border border-warn/30 bg-warn/10 px-3 py-2 text-2xs leading-relaxed text-warn">
                    MFA is mandatory for the {status.role} role. You cannot sign in until an
                    authenticator app is enrolled.
                  </p>
                )}

                {!status.enrolled && !enrollment && (
                  <button className="btn btn-primary" onClick={() => void startEnroll()} disabled={busy === "enroll"}>
                    <Smartphone className="h-3.5 w-3.5" />
                    {busy === "enroll" ? "Preparing…" : "Set up authenticator"}
                  </button>
                )}

                {enrollment && (
                  <div className="space-y-3 rounded-lg border border-ink-700/60 bg-ink-900/40 p-3">
                    <p className="text-2xs leading-relaxed text-slate-500">
                      Add this account to your authenticator app, then enter the 6-digit code it
                      shows. The secret is displayed once and is stored encrypted.
                    </p>
                    <div>
                      <p className="label mb-1">Secret</p>
                      <div className="flex items-center gap-2">
                        <code className="num min-w-0 flex-1 break-all rounded bg-ink-950 px-2 py-1.5 text-2xs text-slate-300">
                          {enrollment.secret}
                        </code>
                        <button className="btn shrink-0" onClick={() => copy(enrollment.secret)}>
                          <Copy className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                    <div>
                      <p className="label mb-1">otpauth URI</p>
                      <code className="num block break-all rounded bg-ink-950 px-2 py-1.5 text-2xs text-slate-500">
                        {enrollment.provisioning_uri}
                      </code>
                    </div>
                    <form onSubmit={confirmEnroll} className="flex items-end gap-2">
                      <div className="min-w-0 flex-1">
                        <label className="label mb-1 block">6-digit code</label>
                        <input
                          className="input num"
                          inputMode="numeric"
                          maxLength={6}
                          required
                          value={confirmCode}
                          onChange={(e) => setConfirmCode(e.target.value)}
                          placeholder="123456"
                        />
                      </div>
                      <button className="btn btn-primary" type="submit" disabled={busy === "confirm"}>
                        {busy === "confirm" ? "Verifying…" : "Confirm"}
                      </button>
                    </form>
                  </div>
                )}

                {status.enrolled && (
                  <div className="flex flex-wrap gap-2">
                    <button className="btn" onClick={() => void regenerate()} disabled={busy === "regen"}>
                      <KeyRound className="h-3.5 w-3.5" /> New recovery codes
                    </button>
                    {!status.required && (
                      <button className="btn btn-danger" onClick={() => setShowDisable((v) => !v)}>
                        <ShieldOff className="h-3.5 w-3.5" /> Disable MFA
                      </button>
                    )}
                  </div>
                )}

                {showDisable && (
                  <form onSubmit={disable} className="flex items-end gap-2">
                    <div className="min-w-0 flex-1">
                      <label className="label mb-1 block">Confirm with a code</label>
                      <input
                        className="input num"
                        required
                        value={disableCode}
                        onChange={(e) => setDisableCode(e.target.value)}
                        placeholder="123456 or a recovery code"
                      />
                    </div>
                    <button className="btn btn-danger" type="submit" disabled={busy === "disable"}>
                      Disable
                    </button>
                  </form>
                )}
              </div>
            )}
          </Panel>

          <div className="space-y-4">
            {recovery && (
              <Panel title="Recovery codes" subtitle="Shown once — store them somewhere safe">
                <p className="mb-2 text-2xs leading-relaxed text-slate-500">{recovery.message}</p>
                <div className="grid grid-cols-2 gap-1.5">
                  {recovery.recovery_codes.map((code) => (
                    <code
                      key={code}
                      className="num rounded bg-ink-950 px-2 py-1 text-center text-2xs text-slate-300"
                    >
                      {code}
                    </code>
                  ))}
                </div>
                <button
                  className="btn mt-3"
                  onClick={() => copy(recovery.recovery_codes.join("\n"))}
                >
                  <Copy className="h-3.5 w-3.5" /> Copy all
                </button>
              </Panel>
            )}

            <Panel title="Linked sign-in providers" subtitle="OAuth identities attached to this account">
              {identities.length === 0 ? (
                <p className="text-xs leading-relaxed text-slate-500">
                  No OAuth provider is linked. You can sign in with Google or GitHub from the login
                  page once an administrator configures the provider.
                </p>
              ) : (
                <div className="space-y-2">
                  {identities.map((id) => (
                    <div
                      key={id.id}
                      className="flex items-center justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0"
                    >
                      <div className="min-w-0">
                        <p className="flex items-center gap-1.5 text-xs text-slate-300">
                          <Link2 className="h-3 w-3" /> {id.provider}
                        </p>
                        <p className="truncate text-2xs text-slate-600">
                          {id.provider_email ?? "no email shared"} · linked {when(id.linked_at)}
                        </p>
                      </div>
                      <button
                        className="btn shrink-0"
                        onClick={() => void unlink(id.id)}
                        disabled={busy === `unlink:${id.id}`}
                        title="Unlink this provider"
                      >
                        Unlink
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel title="How this is protected" subtitle="What the backend actually enforces">
              <ul className="space-y-1.5 text-2xs leading-relaxed text-slate-500">
                <li className="flex gap-1.5">
                  <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0 text-accent" />
                  TOTP secrets are encrypted at rest and referenced by name, never stored in plaintext.
                </li>
                <li className="flex gap-1.5">
                  <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0 text-accent" />
                  Recovery codes are stored as SHA-256 hashes and each works exactly once.
                </li>
                <li className="flex gap-1.5">
                  <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0 text-accent" />
                  A correct password alone never yields a session when MFA is enrolled.
                </li>
                <li className="flex gap-1.5">
                  <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0 text-accent" />
                  OAuth logins do not bypass MFA, and provider tokens are never persisted.
                </li>
              </ul>
            </Panel>
          </div>
        </div>
      )}
    </Shell>
  );
}
