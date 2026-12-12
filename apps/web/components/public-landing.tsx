import { APP_SIGNUP_URL, APP_URL, GET_STARTED_URL, SIGN_IN_URL } from "@/lib/domains";
import { buildSparklinePoints, getMarketPreview } from "@/lib/market-preview";

const FEATURES: Array<[string, string]> = [
  ["Market research", "Public market data, watchlists, and candlestick views for BTC, ETH, SOL and more."],
  ["Paper trading", "Simulated orders against the deterministic simulation engine — practice without risking funds."],
  ["Risk controls", "Position limits, daily-loss gates, drawdown checks, and a kill switch on every account."],
  ["Audit trail", "Append-only records of simulated activity you can verify line by line."],
];

const SECURITY: Array<[string, string]> = [
  ["Clerk authentication", "Sessions issued by Clerk and verified by the API against its JWKS (RS256, 3072-bit keys)."],
  ["No exchange keys stored", "Open Trade never asks for or stores Binance private keys, and cannot place real orders."],
  ["Public data only", "Market prices come from public endpoints. No signed requests, withdrawals, or transfers exist."],
  ["Guardrails first", "Kill switch, risk engine, and per-user limits gate every simulated order before execution."],
];

const CONNECT: Array<[string, string]> = [
  ["Clerk sign-in", "Email sign-up and sign-in on the app host, with verified sessions."],
  ["Google via Clerk", "Continue with Google through Clerk when the provider is enabled in the dashboard."],
  ["Personal tokens", "Read-only API tokens for your own tools and agents — scoped, expiring, revocable."],
  ["MCP agents", "Read-only agent access to market and portfolio data. Agent sessions cannot mutate state."],
];

const STEPS: Array<[string, string]> = [
  ["Create your account", "Sign up on the app host in under a minute."],
  ["Get virtual capital", "Start with a simulated balance recorded in the ledger."],
  ["Trade simulated markets", "Place paper orders, review risk, and study your audit trail."],
];

const TRUST = [
  "Paper-only engine",
  "No exchange orders",
  "JWKS-verified Clerk sessions",
  "Append-only audit trail",
];

export async function PublicLandingPage() {
  const preview = await getMarketPreview();
  const points = buildSparklinePoints(preview.btcClose, 560, 120);
  const line = points.map((p) => `${p.x},${p.y}`).join(" ");
  const area =
    points.length > 1
      ? `${line} ${points[points.length - 1].x},120 0,120`
      : "";

  return (
    <div className="relative min-h-screen overflow-hidden">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(60rem_40rem_at_20%_-10%,rgba(74,222,128,0.12),transparent),radial-gradient(50rem_36rem_at_90%_10%,rgba(56,189,248,0.10),transparent)]"
      />
      <main className="relative mx-auto w-full max-w-6xl px-4 pb-16">
        <header className="flex items-center justify-between py-5">
          <p className="text-sm font-semibold tracking-tight text-slate-100">
            Open<span className="text-accent">Trade</span>
          </p>
          <nav aria-label="Primary" className="flex items-center gap-2 text-xs">
            <a className="hidden px-2 py-1 text-slate-400 hover:text-slate-100 sm:inline" href="#features">
              Features
            </a>
            <a className="hidden px-2 py-1 text-slate-400 hover:text-slate-100 sm:inline" href="#security">
              Security
            </a>
            <a className="hidden px-2 py-1 text-slate-400 hover:text-slate-100 sm:inline" href="#connect">
              Connect
            </a>
            <a className="btn px-3 py-1.5" href={SIGN_IN_URL}>
              Sign in
            </a>
            <a className="btn btn-primary px-3 py-1.5" href={GET_STARTED_URL}>
              Get started
            </a>
          </nav>
        </header>

        <section className="grid items-center gap-8 pt-10 lg:grid-cols-2 lg:pt-16">
          <div>
            <p className="inline-flex rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-2xs font-medium uppercase tracking-widest text-slate-400 backdrop-blur">
              Simulated trading workspace
            </p>
            <h1 className="mt-5 text-4xl font-semibold leading-tight tracking-tight text-slate-50 sm:text-5xl">
              Practice crypto trading with confidence
            </h1>
            <p className="mt-4 max-w-xl text-sm leading-relaxed text-slate-400 sm:text-base">
              Track markets, review risk, and practice strategies in a simulated
              workspace. Every balance, order, and fill is simulated. No real
              funds are involved and no order reaches a real exchange.
            </p>
            <div className="mt-6 flex flex-wrap gap-2">
              <a className="btn btn-primary px-4 py-2" href={GET_STARTED_URL}>
                Get started
              </a>
              <a className="btn px-4 py-2" href={APP_SIGNUP_URL}>
                Create account
              </a>
              <a className="btn px-4 py-2" href={SIGN_IN_URL}>
                Continue with Google
              </a>
              <a className="btn px-4 py-2" href={SIGN_IN_URL}>
                Sign in
              </a>
            </div>
            <p className="mt-3 text-2xs text-slate-600">
              App:{" "}
              <a className="underline hover:text-slate-300" href={APP_URL}>
                {APP_URL}
              </a>
            </p>
            <ul aria-label="Trust indicators" className="mt-6 flex flex-wrap gap-x-4 gap-y-2 text-2xs text-slate-500">
              {TRUST.map((item) => (
                <li key={item} className="flex items-center gap-1.5">
                  <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-accent" />
                  {item}
                </li>
              ))}
            </ul>
          </div>

          <div className="glass p-5">
            <div className="flex items-baseline justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-widest text-slate-400">
                Public market preview
              </h2>
              <span className="text-2xs text-slate-600">
                {preview.source === "binance-public" ? "Binance public data" : "Preview unavailable"}
              </span>
            </div>
            {points.length > 1 ? (
              <svg
                role="img"
                aria-label="BTC price trend, last 48 hourly closes"
                viewBox="0 0 560 120"
                className="mt-4 h-28 w-full"
                preserveAspectRatio="none"
              >
                <polygon points={area} fill="rgba(74,222,128,0.12)" />
                <polyline
                  points={line}
                  fill="none"
                  stroke="#4ade80"
                  strokeWidth="2"
                  strokeLinejoin="round"
                />
              </svg>
            ) : (
              <p className="mt-4 rounded-lg border border-white/10 bg-black/20 px-3 py-6 text-center text-xs text-slate-500">
                Live preview unavailable right now. Public data could not be loaded.
              </p>
            )}
            <ul className="mt-4 divide-y divide-white/5">
              {preview.symbols.map((s) => (
                <li key={s.symbol} className="flex items-baseline justify-between py-2.5">
                  <span className="text-sm font-medium text-slate-200">{s.symbol}</span>
                  <span className="flex items-baseline gap-3">
                    <span className="num text-sm text-slate-100">{s.price}</span>
                    <span className={s.positive ? "num text-xs text-accent" : "num text-xs text-danger"}>
                      {s.changePct}
                    </span>
                  </span>
                </li>
              ))}
              {preview.symbols.length === 0 && (
                <li className="py-2.5 text-xs text-slate-500">
                  Prices load from a public exchange feed when reachable.
                </li>
              )}
            </ul>
            <p className="mt-3 text-2xs leading-relaxed text-slate-600">
              Prices fetched from public endpoints when this page loads.
              Balances inside Open Trade are simulated.
            </p>
          </div>
        </section>

        <section id="features" aria-label="Features" className="pt-20">
          <h2 className="text-2xl font-semibold tracking-tight text-slate-50">Built for serious practice</h2>
          <p className="mt-2 max-w-2xl text-sm text-slate-400">
            Everything runs on the simulation engine: fills, fees, slippage, and
            risk checks behave like a real book — without touching real funds.
          </p>
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map(([title, body]) => (
              <article className="glass p-5" key={title}>
                <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">{body}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="security" aria-label="Security" className="pt-20">
          <h2 className="text-2xl font-semibold tracking-tight text-slate-50">Security by design</h2>
          <p className="mt-2 max-w-2xl text-sm text-slate-400">
            The safest exchange integration is the one that cannot move money.
            Open Trade has no live-trading path at all.
          </p>
          <div className="mt-6 grid gap-3 sm:grid-cols-2">
            {SECURITY.map(([title, body]) => (
              <article className="glass p-5" key={title}>
                <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">{body}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="connect" aria-label="Connect and wallet integrations" className="pt-20">
          <h2 className="text-2xl font-semibold tracking-tight text-slate-50">Connect your workflow</h2>
          <p className="mt-2 max-w-2xl text-sm text-slate-400">
            Sign in once with Clerk, then bring your own read-only tools and
            agents. Open Trade does not custody wallets and cannot move funds.
          </p>
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {CONNECT.map(([title, body]) => (
              <article className="glass p-5" key={title}>
                <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">{body}</p>
              </article>
            ))}
          </div>
        </section>

        <section aria-label="How it works" className="pt-20">
          <h2 className="text-2xl font-semibold tracking-tight text-slate-50">How it works</h2>
          <ol className="mt-6 grid gap-3 sm:grid-cols-3">
            {STEPS.map(([title, body], i) => (
              <li className="glass p-5" key={title}>
                <p className="num text-xs font-semibold text-accent">0{i + 1}</p>
                <h3 className="mt-2 text-sm font-semibold text-slate-100">{title}</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">{body}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="glass mt-20 p-8 text-center">
          <h2 className="text-xl font-semibold tracking-tight text-slate-50">Start practicing in minutes</h2>
          <p className="mx-auto mt-2 max-w-xl text-sm text-slate-400">
            Create a simulated account, load virtual capital, and place your
            first paper order from the app.
          </p>
          <div className="mt-5 flex flex-wrap justify-center gap-2">
            <a className="btn btn-primary px-4 py-2" href={GET_STARTED_URL}>
              Get started
            </a>
            <a className="btn px-4 py-2" href={APP_SIGNUP_URL}>
              Create account
            </a>
          </div>
        </section>

        <footer className="mt-10 border-t border-white/5 pt-6 text-center">
          <p className="text-2xs leading-relaxed text-slate-600">
            Open Trade is a simulated trading workspace. All balances, orders,
            and fills are simulated. No real funds are involved, no real
            exchange order is ever placed, and nothing here is financial advice.
          </p>
        </footer>
      </main>
    </div>
  );
}
