"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, setTokens } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [capital, setCapital] = useState("500");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res =
        mode === "login"
          ? await api.login({ email, password })
          : await api.register({
              email,
              password,
              display_name: name,
              initial_capital_php: capital,
            });
      setTokens(res.access_token, res.refresh_token);
      router.replace("/market");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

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
          <div className="mb-4 flex rounded-lg border border-ink-700 p-0.5">
            {(["login", "register"] as const).map((m) => (
              <button
                key={m}
                onClick={() => setMode(m)}
                className={`flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  mode === m ? "bg-ink-700 text-slate-100" : "text-slate-500 hover:text-slate-300"
                }`}
              >
                {m === "login" ? "Sign in" : "Create account"}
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

            <button className="btn btn-primary w-full" disabled={busy} type="submit">
              {busy ? "Working…" : mode === "login" ? "Sign in" : "Create simulated account"}
            </button>
          </form>
        </div>

        <p className="mt-4 text-center text-2xs leading-relaxed text-slate-600">
          Every balance, order and fill in Open Trade is simulated. This is not a broker and
          cannot place real trades.
        </p>
      </div>
    </div>
  );
}
