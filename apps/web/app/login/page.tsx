"use client";

import { SignIn } from "@clerk/nextjs";
import { AlertTriangle, Mail } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { api, setTokens } from "@/lib/api";
import { APP_URL, SIGN_IN_URL } from "@/lib/domains";
import type { MFAChallenge, MFAEnrollment, OAuthProvider, OAuthProviderName, TokenResponse } from "@/lib/types";

import { OAUTH_PROVIDER_KEY, OAUTH_STATE_KEY } from "@/lib/oauth";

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

  // -- two-factor sign-in --------------------------------------------------
  // A login that needs a second factor answers with a challenge, not a session.
  // The page used to dead-end there ("this page no longer asks for a code"),
  // which locked out every MFA account. It now asks for the code and finishes
  // the sign-in, and walks a not-yet-enrolled account through enrollment.
  const [challenge, setChallenge] = useState<MFAChallenge | null>(null);
  const [code, setCode] = useState("");
  const [enrollment, setEnrollment] = useState<MFAEnrollment | null>(null);
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);

  function resetChallenge() {
    setChallenge(null);
    setCode("");
    setEnrollment(null);
    setRecoveryCodes(null);
  }

  /** Take a challenge from login/OAuth and decide what to ask the user for. */
  const beginChallenge = useCallback(async (res: MFAChallenge) => {
    setChallenge(res);
    setCode("");
    setRecoveryCodes(null);
    if (!res.enrollment_required) {
      setEnrollment(null);
      return;
    }
    // MFA is mandatory for this account and no authenticator is enrolled yet.
    // The challenge token is the only credential available, so enrollment has
    // to happen here — there is no session to reach the settings page with.
    try {
      setEnrollment(await api.mfaEnrollWithChallenge(res.mfa_token));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start two-factor enrollment");
    }
  }, []);

  async function submitCode(e: React.FormEvent) {
    e.preventDefault();
    if (!challenge) return;
    setBusy(true);
    setError(null);
    try {
      if (challenge.enrollment_required) {
        const done = await api.mfaEnrollConfirmWithChallenge(challenge.mfa_token, code.trim());
        setRecoveryCodes(done.recovery_codes);
        setEnrollment(null);
        setCode("");
        setInfo(
          "Two-factor authentication is on. Save the recovery codes below, then enter a fresh code to finish signing in.",
        );
        return;
      }
      const res = await api.mfaVerify(challenge.mfa_token, code.trim());
      setTokens(res.access_token, res.refresh_token);
      router.replace("/market");
    } catch (err) {
      setError(err instanceof Error ? err.message : "That code was not accepted");
    } finally {
      setBusy(false);
    }
  }

  // -- OAuth providers -----------------------------------------------------
  useEffect(() => {
    api
      .oauthProviders()
      .then(setOauth)
      .catch(() => setOauth([]));
  }, []);

  // -- OAuth callback ------------------------------------------------------
  const finishOAuth = useCallback(
    async (provider: OAuthProviderName, code: string, state: string) => {
      setBusy(true);
      setError(null);
      try {
        const res = await api.oauthCallback({ provider, code, state });
        if (isChallenge(res)) {
          await beginChallenge(res);
          return;
        }
        setTokens(res.access_token, res.refresh_token);
        router.replace("/market");
      } catch (err) {
        setError(err instanceof Error ? err.message : "OAuth sign-in failed");
      } finally {
        setBusy(false);
        window.sessionStorage.removeItem(OAUTH_STATE_KEY);
        window.sessionStorage.removeItem(OAUTH_PROVIDER_KEY);
      }
    },
    [router, beginChallenge],
  );

  useEffect(() => {
    // A provider that refuses the request sends the user back with ?error=...
    // (or ?error_description=...). Without this the page sat silent and the
    // sign-in looked broken with no reason given.
    const providerError = params.get("error");
    if (providerError) {
      const detail = params.get("error_description");
      setError(
        detail
          ? `Sign-in was refused by the provider: ${detail}`
          : `Sign-in was refused by the provider (${providerError}).`,
      );
      return;
    }

    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state) return;
    const expected = window.sessionStorage.getItem(OAUTH_STATE_KEY);
    const provider = window.sessionStorage.getItem(OAUTH_PROVIDER_KEY) as OAuthProviderName | null;
    if (!provider) {
      setError("This sign-in link is missing its provider. Start again from the login page.");
      return;
    }
    if (expected !== state) {
      // The state we minted does not match the one that came back: refuse.
      setError("The sign-in response did not match this browser session. Start again.");
      return;
    }
    void finishOAuth(provider, code, state);
  }, [params, finishOAuth]);

  async function startOAuth(provider: OAuthProviderName) {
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
        await beginChallenge(res);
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

  const configuredOAuth = oauth.filter((p) => p.configured);

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">Open Trade</h1>
          <p className="mt-1 text-xs text-slate-500">
            A paper-trading workspace. No real funds are ever involved.
          </p>
        </div>

        <div className="panel p-5">
          {challenge ? (
            /* -- second factor -------------------------------------------- */
            <form onSubmit={submitCode} className="space-y-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-100">
                  {challenge.enrollment_required
                    ? "Set up two-factor authentication"
                    : "Two-factor code"}
                </h2>
                <p className="mt-1 text-2xs leading-relaxed text-slate-500">
                  {challenge.detail}
                </p>
              </div>

              {enrollment && (
                <div className="space-y-2 rounded-lg border border-ink-700 bg-ink-900/40 p-3">
                  <p className="text-2xs text-slate-400">
                    Add this secret to your authenticator app, then enter the 6-digit code it
                    shows.
                  </p>
                  <code className="block break-all rounded bg-ink-950 px-2 py-1.5 font-mono text-2xs text-accent">
                    {enrollment.secret}
                  </code>
                  <p className="break-all text-2xs text-slate-600">
                    {enrollment.provisioning_uri}
                  </p>
                </div>
              )}

              {recoveryCodes && (
                <div className="space-y-2 rounded-lg border border-accent/30 bg-accent/10 p-3">
                  <p className="text-2xs text-accent">
                    Recovery codes — each works once. Store them somewhere safe; they will not be
                    shown again.
                  </p>
                  <div className="grid grid-cols-2 gap-1">
                    {recoveryCodes.map((c) => (
                      <code key={c} className="font-mono text-2xs text-slate-200">
                        {c}
                      </code>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <label className="label mb-1 block">
                  {challenge.enrollment_required ? "Code from your authenticator" : "Code"}
                </label>
                <input
                  className="input num"
                  required
                  autoFocus
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  placeholder="123456"
                />
              </div>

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
                  : challenge.enrollment_required && enrollment
                    ? "Turn on two-factor"
                    : "Verify and sign in"}
              </button>
              <button
                type="button"
                className="btn w-full"
                disabled={busy}
                onClick={() => {
                  resetChallenge();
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
                        ? "Create paper account"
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
                  Password sign-in is available.
                </p>
              )}
            </>
          )}
        </div>

        <p className="mt-4 text-center text-2xs leading-relaxed text-slate-600">
          Every balance, order and fill in Open Trade is virtual. This is not a broker and
          cannot place real trades.
        </p>
      </div>
    </div>
  );
}

export default function LoginPage() {
  // Clerk is the identity provider when configured; otherwise the legacy
  // email/password + MFA form below keeps working.
  if (process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY) {
    return (
      <div className="flex min-h-screen items-center justify-center px-4">
        <SignIn
          routing="hash"
          signUpUrl={SIGN_IN_URL}
          fallbackRedirectUrl={APP_URL}
          forceRedirectUrl={APP_URL}
          signUpForceRedirectUrl={APP_URL}
        />
      </div>
    );
  }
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
