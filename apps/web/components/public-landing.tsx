import { APP_SIGNUP_URL, APP_URL, GET_STARTED_URL, SIGN_IN_URL } from "@/lib/domains";

export function PublicLandingPage() {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-3xl flex-col justify-center px-4 py-12">
      <header>
        <p className="text-2xs uppercase tracking-widest text-slate-500">Open Trade</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight text-slate-100">
          Market research and paper trading workspace
        </h1>
        <p className="mt-3 text-sm leading-relaxed text-slate-400">
          Track markets, review risk, and practice strategies in a simulated
          workspace. Every balance, order, and fill is simulated. No real
          funds are involved and no order reaches a real exchange.
        </p>
      </header>

      <section aria-label="Get started" className="panel mt-8 p-5">
        <h2 className="text-sm font-semibold text-slate-100">Get started</h2>
        <p className="mt-2 text-xs leading-relaxed text-slate-500">
          Sign up or sign in on the app host. Authentication is handled by
          Clerk; Google sign-in appears on that Clerk page when enabled.
        </p>
        <div className="mt-4 flex flex-wrap gap-2">
          <a className="btn btn-primary" href={GET_STARTED_URL}>
            Get started
          </a>
          <a className="btn" href={APP_SIGNUP_URL}>
            Create account
          </a>
          <a className="btn" href={SIGN_IN_URL}>
            Continue with Google
          </a>
          <a className="btn" href={SIGN_IN_URL}>
            Sign in
          </a>
        </div>
        <p className="mt-3 text-2xs text-slate-600">
          App: <a className="underline" href={APP_URL}>{APP_URL}</a>
        </p>
      </section>

      <section aria-label="Features" className="mt-8 grid gap-3 sm:grid-cols-2">
        {[
          ["Market research", "Public market data and watchlists."],
          ["Paper trading", "Simulated orders against the simulation engine."],
          ["Risk controls", "Position, drawdown, and daily-loss gates."],
          ["Audit trail", "Append-only records for simulated activity."],
        ].map(([title, body]) => (
          <div className="panel p-4" key={title}>
            <h3 className="text-xs font-semibold text-slate-100">{title}</h3>
            <p className="mt-1 text-2xs leading-relaxed text-slate-500">{body}</p>
          </div>
        ))}
      </section>
    </main>
  );
}
