"use client";

import { CheckCircle2, KeyRound, Save, Trash2, Upload, UserRound } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Avatar } from "@/components/account-menu";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, ErrorState, Loading, Panel, SimulatedNote } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type { User } from "@/lib/types";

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
  }, []);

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

          <Panel title="Two-factor authentication" subtitle="Managed on the security page">
            <p className="text-xs leading-relaxed text-slate-500">
              TOTP enrollment, recovery codes and linked OAuth identities live on{" "}
              <a className="text-accent hover:underline" href="/settings/security">
                Security
              </a>
              . Password changes here do not disable 2FA — a correct password still needs your
              authenticator code to sign in.
            </p>
          </Panel>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
