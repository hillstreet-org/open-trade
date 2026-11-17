"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  KeyRound,
  Link2,
  Save,
  ShieldCheck,
  ShieldOff,
  Smartphone,
  Trash2,
  Upload,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Avatar } from "@/components/account-menu";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, ErrorState, Loading, Panel, SimulatedNote } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type {
  MFAEnrollment,
  MFARecoveryCodes,
  MFAStatus,
  OAuthIdentity,
  SessionInfo,
  User,
} from "@/lib/types";

const MAX_AVATAR_BYTES = 300 * 1024;

export default function ProfilePage() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [avatar, setAvatar] = useState<string | null>(null);
  const [savingProfile, setSavingProfile] = useState(false);
  const [profileNotice, setProfileNotice] = useState<{ tone: "good" | "bad"; text: string } | null>(
    null,
  );
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordNotice, setPasswordNotice] = useState<{
    tone: "good" | "bad";
    text: string;
  } | null>(null);

  // --- security: 2FA, recovery codes, linked providers, sessions ---
  const [mfa, setMfa] = useState<MFAStatus | null>(null);
  const [identities, setIdentities] = useState<OAuthIdentity[]>([]);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [securityBusy, setSecurityBusy] = useState<string | null>(null);
  const [securityNotice, setSecurityNotice] = useState<{
    tone: "good" | "bad";
    text: string;
  } | null>(null);
  const [enrollment, setEnrollment] = useState<MFAEnrollment | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [recovery, setRecovery] = useState<MFARecoveryCodes | null>(null);
  const [disableCode, setDisableCode] = useState("");
  const [showDisable, setShowDisable] = useState(false);

  const loadSecurity = useCallback(async () => {
    // Each of these is independent: a failure in one must not blank the others.
    const [m, ids, sess] = await Promise.allSettled([
      api.mfaStatus(),
      api.oauthIdentities(),
      api.sessions(),
    ]);
    if (m.status === "fulfilled") setMfa(m.value);
    if (ids.status === "fulfilled") setIdentities(ids.value);
    if (sess.status === "fulfilled") setSessions(sess.value);
  }, []);

  const load = useCallback(async () => {
    try {
      const u = await api.profile();
      setUser(u);
      setDisplayName(u.display_name ?? "");
      setEmail(u.email);
      setAvatar(u.avatar_url ?? null);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
    await loadSecurity();
  }, [loadSecurity]);

  useEffect(() => {
    void load();
  }, [load]);

  function pickAvatar(file: File | undefined) {
    setProfileNotice(null);
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setProfileNotice({ tone: "bad", text: "Choose an image file (PNG, JPEG or WebP)." });
      return;
    }
    if (file.size > MAX_AVATAR_BYTES) {
      setProfileNotice({
        tone: "bad",
        text: `That image is ${Math.round(file.size / 1024)} KB. The limit is 300 KB.`,
      });
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setAvatar(typeof reader.result === "string" ? reader.result : null);
    reader.onerror = () => setProfileNotice({ tone: "bad", text: "Could not read that file." });
    reader.readAsDataURL(file);
  }

  async function saveProfile() {
    setSavingProfile(true);
    setProfileNotice(null);
    try {
      const body: { display_name?: string; email?: string; avatar_url?: string | null } = {};
      if (displayName.trim() !== (user?.display_name ?? "")) body.display_name = displayName.trim();
      if (email.trim().toLowerCase() !== (user?.email ?? "")) body.email = email.trim().toLowerCase();
      if ((avatar ?? null) !== (user?.avatar_url ?? null)) body.avatar_url = avatar;

      if (!Object.keys(body).length) {
        setProfileNotice({ tone: "good", text: "Nothing to save." });
        return;
      }
      const updated = await api.updateProfile(body);
      setUser(updated);
      setDisplayName(updated.display_name ?? "");
      setEmail(updated.email);
      setAvatar(updated.avatar_url ?? null);
      setProfileNotice({ tone: "good", text: "Profile saved." });
    } catch (err) {
      setProfileNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSavingProfile(false);
    }
  }

  async function changePassword() {
    setPasswordNotice(null);
    if (newPassword !== confirmPassword) {
      setPasswordNotice({ tone: "bad", text: "The new passwords do not match." });
      return;
    }
    if (newPassword.length < 12) {
      setPasswordNotice({ tone: "bad", text: "Use at least 12 characters." });
      return;
    }
    setSavingPassword(true);
    try {
      await api.changePassword({ current_password: currentPassword, new_password: newPassword });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordNotice({
        tone: "good",
        text: "Password changed. Every other session was signed out.",
      });
    } catch (err) {
      setPasswordNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSavingPassword(false);
    }
  }

  async function startEnroll() {
    setSecurityBusy("enroll");
    setSecurityNotice(null);
    try {
      setEnrollment(await api.mfaEnroll());
      setRecovery(null);
    } catch (err) {
      setSecurityNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSecurityBusy(null);
    }
  }

  async function confirmEnroll(e: React.FormEvent) {
    e.preventDefault();
    setSecurityBusy("confirm");
    try {
      setRecovery(await api.mfaEnrollConfirm(confirmCode.trim()));
      setEnrollment(null);
      setConfirmCode("");
      setSecurityNotice({ tone: "good", text: "Two-factor authentication is now on." });
      await loadSecurity();
    } catch (err) {
      setSecurityNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSecurityBusy(null);
    }
  }

  async function regenerate() {
    const code = window.prompt("Enter a current authenticator code to re-issue recovery codes:");
    if (!code) return;
    setSecurityBusy("regen");
    try {
      setRecovery(await api.mfaRegenerateRecoveryCodes(code.trim()));
      setSecurityNotice({
        tone: "good",
        text: "New recovery codes issued; the old set no longer works.",
      });
      await loadSecurity();
    } catch (err) {
      setSecurityNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSecurityBusy(null);
    }
  }

  async function disableMfa(e: React.FormEvent) {
    e.preventDefault();
    setSecurityBusy("disable");
    try {
      await api.mfaDisable(disableCode.trim());
      setShowDisable(false);
      setDisableCode("");
      setSecurityNotice({ tone: "good", text: "Two-factor authentication is off." });
      await loadSecurity();
    } catch (err) {
      setSecurityNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSecurityBusy(null);
    }
  }

  async function unlink(id: string) {
    setSecurityBusy(`unlink:${id}`);
    try {
      await api.unlinkIdentity(id);
      await loadSecurity();
    } catch (err) {
      setSecurityNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSecurityBusy(null);
    }
  }

  async function revokeSessions() {
    setSecurityBusy("sessions");
    try {
      const { revoked } = await api.revokeAllSessions();
      setSecurityNotice({
        tone: "good",
        text: `Signed out ${revoked} other session${revoked === 1 ? "" : "s"}.`,
      });
      await loadSecurity();
    } catch (err) {
      setSecurityNotice({ tone: "bad", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSecurityBusy(null);
    }
  }

  function copy(text: string) {
    void navigator.clipboard?.writeText(text);
    setSecurityNotice({ tone: "good", text: "Copied to clipboard." });
  }

  return (
    <Shell>
      <PageHeader
        title="Profile & password"
        description="Your own account details. Changes apply to this account only; nothing here touches trading data."
      />

      {loading ? (
        <Panel>
          <Loading label="Loading profile" />
        </Panel>
      ) : error && !user ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Profile" subtitle="Name, email and avatar">
              <div className="space-y-4">
                <div className="flex items-center gap-3">
                  <Avatar
                    user={{
                      display_name: displayName,
                      email,
                      avatar_url: avatar,
                    }}
                    size={56}
                  />
                  <div className="min-w-0">
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        className="btn"
                        onClick={() => fileRef.current?.click()}
                      >
                        <Upload className="h-3.5 w-3.5" />
                        Upload
                      </button>
                      {avatar && (
                        <button
                          type="button"
                          className="btn"
                          onClick={() => {
                            setAvatar(null);
                            setProfileNotice(null);
                          }}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Remove
                        </button>
                      )}
                    </div>
                    <p className="mt-1 text-2xs text-slate-600">
                      PNG, JPEG or WebP, up to 300 KB. Stored with your account.
                    </p>
                  </div>
                  <input
                    ref={fileRef}
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    className="hidden"
                    onChange={(e) => pickAvatar(e.target.files?.[0])}
                  />
                </div>

                <div>
                  <label className="label mb-1 block" htmlFor="display_name">
                    Display name
                  </label>
                  <input
                    id="display_name"
                    className="input"
                    value={displayName}
                    maxLength={120}
                    onChange={(e) => setDisplayName(e.target.value)}
                  />
                </div>

                <div>
                  <label className="label mb-1 block" htmlFor="email">
                    Email
                  </label>
                  <input
                    id="email"
                    className="input"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                  <p className="mt-1 text-2xs text-slate-600">
                    Changing your email clears its verified status until it is confirmed again.
                  </p>
                </div>

                {profileNotice && (
                  <p
                    className={
                      profileNotice.tone === "good"
                        ? "flex items-center gap-1.5 text-xs text-accent"
                        : "flex items-center gap-1.5 text-xs text-danger"
                    }
                  >
                    {profileNotice.tone === "good" && <CheckCircle2 className="h-3.5 w-3.5" />}
                    {profileNotice.text}
                  </p>
                )}

                <button
                  type="button"
                  className="btn-primary"
                  disabled={savingProfile}
                  onClick={() => void saveProfile()}
                >
                  <Save className="h-3.5 w-3.5" />
                  {savingProfile ? "Saving…" : "Save profile"}
                </button>
              </div>
            </Panel>

            <div className="space-y-4">
              <Panel title="Account" subtitle="Read-only details">
                <dl className="space-y-1.5 text-xs">
                  {[
                    ["Role", user?.role ?? "—"],
                    ["Status", user?.is_active ? "active" : "disabled"],
                    ["Member since", user?.created_at ? when(user.created_at) : "—"],
                  ].map(([k, v]) => (
                    <div
                      key={k}
                      className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0"
                    >
                      <dt className="text-slate-600">{k}</dt>
                      <dd className="num text-slate-300">{v}</dd>
                    </div>
                  ))}
                </dl>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {(user?.permissions ?? []).slice(0, 8).map((p) => (
                    <Badge key={p} tone="neutral">
                      {p}
                    </Badge>
                  ))}
                </div>
              </Panel>

              <Panel title="Password" subtitle="Changing it signs out every other device">
                <div className="space-y-3">
                  <div>
                    <label className="label mb-1 block" htmlFor="current_password">
                      Current password
                    </label>
                    <input
                      id="current_password"
                      className="input"
                      type="password"
                      autoComplete="current-password"
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="label mb-1 block" htmlFor="new_password">
                      New password
                    </label>
                    <input
                      id="new_password"
                      className="input"
                      type="password"
                      autoComplete="new-password"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                    />
                    <p className="mt-1 text-2xs text-slate-600">At least 12 characters.</p>
                  </div>
                  <div>
                    <label className="label mb-1 block" htmlFor="confirm_password">
                      Confirm new password
                    </label>
                    <input
                      id="confirm_password"
                      className="input"
                      type="password"
                      autoComplete="new-password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                    />
                  </div>

                  {passwordNotice && (
                    <p
                      className={
                        passwordNotice.tone === "good"
                          ? "flex items-center gap-1.5 text-xs text-accent"
                          : "flex items-center gap-1.5 text-xs text-danger"
                      }
                    >
                      {passwordNotice.tone === "good" && <CheckCircle2 className="h-3.5 w-3.5" />}
                      {passwordNotice.text}
                    </p>
                  )}

                  <button
                    type="button"
                    className="btn-primary"
                    disabled={
                      savingPassword || !currentPassword || !newPassword || !confirmPassword
                    }
                    onClick={() => void changePassword()}
                  >
                    <KeyRound className="h-3.5 w-3.5" />
                    {savingPassword ? "Changing…" : "Change password"}
                  </button>
                </div>
              </Panel>
            </div>
          </div>

          {securityNotice && (
            <div
              className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
                securityNotice.tone === "good"
                  ? "border-accent/30 bg-accent/10 text-accent"
                  : "border-danger/30 bg-danger/10 text-danger"
              }`}
            >
              {securityNotice.tone === "good" ? (
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              ) : (
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              )}
              <span className="leading-relaxed">{securityNotice.text}</span>
            </div>
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel
              title="Two-factor authentication"
              subtitle="TOTP via any authenticator app"
              actions={
                mfa?.enrolled ? (
                  <Badge tone="good">enabled</Badge>
                ) : mfa?.required ? (
                  <Badge tone="bad">required</Badge>
                ) : (
                  <Badge tone="warn">off</Badge>
                )
              }
            >
              {mfa && (
                <div className="space-y-3 text-xs">
                  <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                    <span className="text-slate-600">Status</span>
                    <span className="text-slate-300">
                      {mfa.enrolled ? "Enrolled" : "Not enrolled"}
                    </span>
                  </div>
                  <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                    <span className="text-slate-600">Required for your role</span>
                    <span className="text-slate-300">
                      {mfa.required ? `Yes (${mfa.role})` : "No"}
                    </span>
                  </div>
                  <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                    <span className="text-slate-600">Enrolled at</span>
                    <span className="num text-slate-300">
                      {mfa.enrolled_at ? when(mfa.enrolled_at) : "—"}
                    </span>
                  </div>
                  <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                    <span className="text-slate-600">Recovery codes left</span>
                    <span className="num text-slate-300">{mfa.recovery_codes_remaining}</span>
                  </div>

                  {mfa.required && !mfa.enrolled && (
                    <p className="rounded-lg border border-warn/30 bg-warn/10 px-3 py-2 text-2xs leading-relaxed text-warn">
                      MFA is mandatory for the {mfa.role} role. You cannot sign in until an
                      authenticator app is enrolled.
                    </p>
                  )}

                  {!mfa.enrolled && !enrollment && (
                    <button
                      className="btn btn-primary"
                      onClick={() => void startEnroll()}
                      disabled={securityBusy === "enroll"}
                    >
                      <Smartphone className="h-3.5 w-3.5" />
                      {securityBusy === "enroll" ? "Preparing…" : "Set up authenticator"}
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
                          <button
                            className="btn shrink-0"
                            onClick={() => copy(enrollment.secret)}
                          >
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
                        <button
                          className="btn btn-primary"
                          type="submit"
                          disabled={securityBusy === "confirm"}
                        >
                          {securityBusy === "confirm" ? "Verifying…" : "Confirm"}
                        </button>
                      </form>
                    </div>
                  )}

                  {mfa.enrolled && (
                    <div className="flex flex-wrap gap-2">
                      <button
                        className="btn"
                        onClick={() => void regenerate()}
                        disabled={securityBusy === "regen"}
                      >
                        <KeyRound className="h-3.5 w-3.5" /> New recovery codes
                      </button>
                      {!mfa.required && (
                        <button
                          className="btn btn-danger"
                          onClick={() => setShowDisable((v) => !v)}
                        >
                          <ShieldOff className="h-3.5 w-3.5" /> Disable MFA
                        </button>
                      )}
                    </div>
                  )}

                  {showDisable && (
                    <form onSubmit={disableMfa} className="flex items-end gap-2">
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
                      <button
                        className="btn btn-danger"
                        type="submit"
                        disabled={securityBusy === "disable"}
                      >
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

              <Panel
                title="Sessions"
                subtitle="Devices signed in to this account"
                actions={
                  sessions.length > 0 ? (
                    <button
                      className="btn"
                      onClick={() => void revokeSessions()}
                      disabled={securityBusy === "sessions"}
                    >
                      Sign out others
                    </button>
                  ) : undefined
                }
              >
                {sessions.length === 0 ? (
                  <p className="text-xs text-slate-500">No active sessions recorded.</p>
                ) : (
                  <ul className="space-y-1.5 text-2xs">
                    {sessions.slice(0, 6).map((s) => (
                      <li
                        key={s.id}
                        className="flex items-center justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0"
                      >
                        <span className="num text-slate-400">{s.id}</span>
                        <span className="text-slate-600">
                          started {when(s.created_at)} · expires {when(s.expires_at)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>

              <Panel
                title="Linked sign-in providers"
                subtitle="OAuth identities attached to this account"
              >
                {identities.length === 0 ? (
                  <p className="text-xs leading-relaxed text-slate-500">
                    No OAuth provider is linked. You can sign in with Google or GitHub from the
                    login page once an administrator configures the provider.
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
                            {id.provider_email ?? "no email shared"} · linked{" "}
                            {when(id.linked_at)}
                          </p>
                        </div>
                        <button
                          className="btn shrink-0"
                          onClick={() => void unlink(id.id)}
                          disabled={securityBusy === `unlink:${id.id}`}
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
                    TOTP secrets are encrypted at rest and referenced by name, never stored in
                    plaintext.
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

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
