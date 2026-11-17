"use client";

import { AlertTriangle, KeyRound, Mail } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { api, setTokens } from "@/lib/api";
import type { MFAChallenge, OAuthProvider, TokenResponse } from "@/lib/types";

const OAUTH_STATE_KEY = "open_trade_oauth_state";
const OAUTH_PROVIDER_KEY = "open_trade_oauth_provider";

/**
 * GitHub's mark, drawn inline.
 *
 * lucide-react 1.x dropped brand icons (including `Github`), so importing it
 * from the icon set breaks the build on upgrade. A local SVG keeps the button
 * identical and removes the dependency on a vendor's icon policy.
 */
function GithubMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
    </svg>
  );
}

function isChallenge(res: TokenResponse | MFAChallenge): res is MFAChallenge {
  return (res as MFAChallenge).mfa_required === true;
}

function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();

  const [mode, setMode] = useState<"login" | "register" | "redeem">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [capital, setCapital] = useState("500");
  const [inviteToken, setInviteToken] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [oauth, setOauth] = useState<OAuthProvider[]>([]);
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [enrollmentRequired, setEnrollmentRequired] = useState(false);

  // -- OAuth providers -----------------------------------------------------
  useEffect(() => {
    api
      .oauthProviders()
      .then(setOauth)
      .catch(() => setOauth([]));
  }, []);

  // -- OAuth callback ------------------------------------------------------
  const finishOAuth = useCallback(
    async (provider: "google" | "github", code: string, state: string) => {
      setBusy(true);
      setError(null);
      try {
        const res = await api.oauthCallback({ provider, code, state });
        if (isChallenge(res)) {
          setMfaToken(res.mfa_token);
          setEnrollmentRequired(res.enrollment_required);
          setInfo(res.detail);
        } else {
          setTokens(res.access_token, res.refresh_token);
          router.replace("/market");
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "OAuth sign-in failed");
      } finally {
        setBusy(false);
        window.sessionStorage.removeItem(OAUTH_STATE_KEY);
        window.sessionStorage.removeItem(OAUTH_PROVIDER_KEY);
      }
    },
    [router],
  );

  useEffect(() => {
    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state) return;
    const expected = window.sessionStorage.getItem(OAUTH_STATE_KEY);
    const provider = window.sessionStorage.getItem(OAUTH_PROVIDER_KEY) as
      | "google"
      | "github"
      | null;
    if (!provider) {
      setError("This sign-in link is missing its provider. Start again from the login page.");
      return;
    }
    if (expected && expected !== state) {
      // The state we minted does not match the one that came back: refuse.
      setError("The sign-in response did not match this browser session. Start again.");
      return;
    }
    void finishOAuth(provider, code, state);
  }, [params, finishOAuth]);

  async function startOAuth(provider: "google" | "github") {
    setBusy(true);
    setError(null);
    try {
      const res = await api.oauthAuthorize(provider);
      window.sessionStorage.setItem(OAUTH_STATE_KEY, res.state);
      window.sessionStorage.setItem(OAUTH_PROVIDER_KEY, provider);
      window.location.href = res.authorize_url;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start OAuth sign-in");
      setBusy(false);
    }
  }

  // -- password login ------------------------------------------------------
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      if (mode === "redeem") {
        const res = await api.redeemInvite({ token: inviteToken.trim(), password: newPassword });
        setInfo(res.message);
        setMode("login");
        setEmail(res.email);
        setPassword("");
        setInviteToken("");
        setNewPassword("");
        return;
      }
      if (mode === "register") {
        const res = await api.register({
          email,
          password,
          display_name: name,
          initial_capital_php: capital,
        });
        setTokens(res.access_token, res.refresh_token);
        router.replace("/market");
        return;
      }
      const res = await api.login({ email, password });
      if (isChallenge(res)) {
        setMfaToken(res.mfa_token);
        setEnrollmentRequired(res.enrollment_required);
        setInfo(res.detail);
        return;
      }
      setTokens(res.access_token, res.refresh_token);
      router.replace("/market");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  async function submitMfa(e: React.FormEvent) {
    e.preventDefault();
    if (!mfaToken) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.mfaVerify(mfaToken, mfaCode.trim());
      setTokens(res.access_token, res.refresh_token);
      router.replace(enrollmentRequired ? "/settings/profile" : "/market");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid code");
    } finally {
      setBusy(false);
    }
  }

  const configuredOAuth = oauth.filter((p) => p.configured);

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">Open Trade</h1>
          <p className="mt-1 text-xs text-slate-500">
            A simulated trading workspace. No real funds are ever involved.
          </p>
        </div>

        <div className="panel p-5">
          {mfaToken ? (
            <form onSubmit={submitMfa} className="space-y-3">
              <div className="flex items-center gap-2">
                <KeyRound className="h-4 w-4 text-accent" />
                <h2 className="text-sm font-semibold text-slate-100">
                  {enrollmentRequired ? "Enrollment required" : "Two-factor code"}
                </h2>
              </div>
              {info && <p className="text-2xs leading-relaxed text-slate-500">{info}</p>}
              <div>
                <label className="label mb-1 block">Authenticator or recovery code</label>
                <input
                  className="input num"
                  autoFocus
                  required
                  value={mfaCode}
                  onChange={(e) => setMfaCode(e.target.value)}
                  placeholder="123456"
                />
              </div>
              {error && (
                <p className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
                  {error}
                </p>
              )}
              <button className="btn btn-primary w-full" type="submit" disabled={busy}>
                {busy ? "Verifying…" : "Continue"}
              </button>
              <button
                className="w-full text-2xs text-slate-500 hover:text-slate-300"
                type="button"
                onClick={() => {
                  setMfaToken(null);
                  setMfaCode("");
                  setError(null);
                  setInfo(null);
                }}
              >
                Back to sign in
              </button>
            </form>
          ) : (
            <>
              <div className="mb-4 flex rounded-lg border border-ink-700 p-0.5">
                {(["login", "register", "redeem"] as const).map((m) => (
                  <button
                    key={m}
                    onClick={() => {
                      setMode(m);
                      setError(null);
                      setInfo(null);
                    }}
                    className={`flex-1 rounded-md px-2 py-1.5 text-2xs font-medium transition ${
                      mode === m ? "bg-ink-700 text-slate-100" : "text-slate-500 hover:text-slate-300"
                    }`}
                  >
                    {m === "login" ? "Sign in" : m === "register" ? "Create" : "Invite"}
                  </button>
                ))}
              </div>

              <form onSubmit={submit} className="space-y-3">
                {mode === "register" && (
                  <div>
                    <label className="label mb-1 block">Display name</label>
                    <input
                      className="input"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Trader"
                    />
                  </div>
                )}

                {mode === "redeem" ? (
                  <>
                    <div>
                      <label className="label mb-1 block">Invite token</label>
                      <input
                        className="input num"
                        required
                        value={inviteToken}
                        onChange={(e) => setInviteToken(e.target.value)}
                        placeholder="Paste the token from your administrator"
                      />
                    </div>
                    <div>
                      <label className="label mb-1 block">Choose a password</label>
                      <input
                        className="input"
                        type="password"
                        required
                        minLength={12}
                        value={newPassword}
                        onChange={(e) => setNewPassword(e.target.value)}
                        placeholder="At least 12 characters"
                      />
                      <p className="mt-1 text-2xs text-slate-600">
                        No password is ever set for you by an administrator — you choose it here.
                      </p>
                    </div>
                  </>
                ) : (
                  <>
                    <div>
                      <label className="label mb-1 block">Email</label>
                      <input
                        className="input"
                        type="email"
                        required
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@example.com"
                      />
                    </div>
                    <div>
                      <label className="label mb-1 block">Password</label>
                      <input
                        className="input"
                        type="password"
                        required
                        minLength={8}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="At least 8 characters"
                      />
                    </div>
                  </>
                )}

                {mode === "register" && (
                  <div>
                    <label className="label mb-1 block">Initial virtual capital (PHP)</label>
                    <input
                      className="input num"
                      type="number"
                      min="1"
                      step="1"
                      value={capital}
                      onChange={(e) => setCapital(e.target.value)}
                    />
                    <p className="mt-1 text-2xs text-slate-600">
                      Defaults to ₱500. Converted to USDT at a recorded FX rate.
                    </p>
                  </div>
                )}

                {error && (
                  <p className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
                    {error}
                  </p>
                )}
                {info && (
                  <p className="rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-xs text-accent">
                    {info}
                  </p>
                )}

                <button className="btn btn-primary w-full" disabled={busy} type="submit">
                  {busy
                    ? "Working…"
                    : mode === "login"
                      ? "Sign in"
                      : mode === "register"
                        ? "Create simulated account"
                        : "Set password"}
                </button>
              </form>

              {mode === "login" && configuredOAuth.length > 0 && (
                <>
                  <div className="my-4 flex items-center gap-2">
                    <span className="h-px flex-1 bg-ink-700" />
                    <span className="text-2xs uppercase tracking-wide text-slate-600">or</span>
                    <span className="h-px flex-1 bg-ink-700" />
                  </div>
                  <div className="space-y-2">
                    {configuredOAuth.map((p) => (
                      <button
                        key={p.provider}
                        className="btn w-full"
                        disabled={busy}
                        onClick={() => void startOAuth(p.provider)}
                      >
                        {p.provider === "github" ? (
                          <GithubMark className="h-3.5 w-3.5" />
                        ) : (
                          <Mail className="h-3.5 w-3.5" />
                        )}
                        Continue with {p.display_name}
                      </button>
                    ))}
                  </div>
                </>
              )}

              {mode === "login" && configuredOAuth.length === 0 && (
                <p className="mt-3 flex items-start gap-1.5 text-2xs leading-relaxed text-slate-600">
                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                  Google and GitHub sign-in are not configured on this deployment. Password sign-in
                  works as normal.
                </p>
              )}
            </>
          )}
        </div>

        <p className="mt-4 text-center text-2xs leading-relaxed text-slate-600">
          Every balance, order and fill in Open Trade is simulated. This is not a broker and
          cannot place real trades.
        </p>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center text-xs text-slate-500">
          Loading…
        </div>
      }
    >
      <LoginInner />
    </Suspense>
  );
}
