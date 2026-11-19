"use client";

import { Bot, Loader2, Send, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";

/**
 * The floating agent console.
 *
 * A circular button pinned to the right edge, like a support chat bubble, that
 * opens a panel where the user types plain English and the agent acts on the
 * app. It is not a mock: every intent below resolves to a real call against
 * this platform's own API, and the reply is built from the response.
 *
 * What it can do is deliberately bounded to what the API can do for a paper
 * account - read market data, read the portfolio, read risk, read health and
 * notifications, and run a simulated decision cycle. There is no intent that
 * places a live order or moves funds, because no such endpoint exists.
 */

type Role = "user" | "agent";

type Message = {
  id: string;
  role: Role;
  text: string;
  /** Set when the agent ran a tool, so the UI can show what it did. */
  tool?: string;
  error?: boolean;
};

type Intent =
  | { kind: "price"; symbol: string }
  | { kind: "candles"; symbol: string; interval: string }
  | { kind: "portfolio" }
  | { kind: "risk" }
  | { kind: "health" }
  | { kind: "notifications" }
  | { kind: "run_cycle" }
  | { kind: "help" }
  | { kind: "unknown" };

const SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT"];

/** Pull a symbol out of free text, defaulting to BTC. */
function findSymbol(text: string): string {
  const upper = text.toUpperCase();
  for (const s of SYMBOLS) {
    if (upper.includes(s)) return s;
    const base = s.replace("USDT", "");
    if (new RegExp(`\\b${base}\\b`).test(upper)) return `${base}USDT`;
  }
  return "BTCUSDT";
}

function findInterval(text: string): string {
  const m = text.match(/\b(1m|5m|15m|30m|1h|4h|1d|1w)\b/i);
  return m ? m[1].toLowerCase() : "1h";
}

/**
 * A small, explicit intent router.
 *
 * Deliberately rule-based rather than a model call: the panel must work with no
 * provider key configured, and a wrong guess here would be a wrong *action*.
 * Each rule maps to one API call whose result the user can verify.
 */
function parseIntent(raw: string): Intent {
  const t = raw.toLowerCase().trim();
  if (!t) return { kind: "unknown" };

  if (/\b(help|what can you do|commands?)\b/.test(t)) return { kind: "help" };
  if (/\b(candle|chart|history|ohlc|bars?)\b/.test(t))
    return { kind: "candles", symbol: findSymbol(raw), interval: findInterval(raw) };
  if (/\b(price|quote|ticker|how much|worth|trading at)\b/.test(t))
    return { kind: "price", symbol: findSymbol(raw) };
  if (/\b(portfolio|balance|equity|position|holdings|p&l|pnl|account)\b/.test(t))
    return { kind: "portfolio" };
  if (/\b(risk|exposure|drawdown|limit|kill)\b/.test(t)) return { kind: "risk" };
  if (/\b(health|status|up|alive|feed|scheduler)\b/.test(t)) return { kind: "health" };
  if (/\b(notification|alert|message|inbox)\b/.test(t)) return { kind: "notifications" };
  if (/\b(run|cycle|decide|analy[sz]e|scan|trade now|execute)\b/.test(t))
    return { kind: "run_cycle" };
  return { kind: "unknown" };
}

const HELP = [
  "I can act on this workspace for you. Try:",
  "• “What's the BTC price?”",
  "• “Show me 4h ETH candles”",
  "• “How is my portfolio doing?”",
  "• “What's my risk exposure?”",
  "• “Is the platform healthy?”",
  "• “Any notifications?”",
  "• “Run a paper trading cycle”",
].join("\n");

export function AgentConsole() {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    {
      id: "welcome",
      role: "agent",
      text:
        "Hi — I'm the Open Trade agent. Ask me about prices, your portfolio, risk or platform health, " +
        "or tell me to run a paper cycle. Everything I do runs against this workspace.",
    },
  ]);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, open]);

  const push = useCallback((m: Omit<Message, "id">) => {
    setMessages((prev) => [...prev, { ...m, id: `${Date.now()}-${Math.random()}` }]);
  }, []);

  const execute = useCallback(
    async (raw: string) => {
      const intent = parseIntent(raw);
      switch (intent.kind) {
        case "help":
          return { text: HELP, tool: "help" };

        case "price": {
          const overview = await api.marketOverview();
          const row = overview.tickers?.find((s) => s.symbol === intent.symbol);
          if (!row) {
            return {
              text: `I don't have a live quote for ${intent.symbol}. Tracked symbols: ${(
                overview.tickers ?? []
              )
                .map((s) => s.symbol)
                .join(", ")}.`,
              tool: "market.overview",
            };
          }
          return {
            text:
              `${intent.symbol} is at ${row.last_price} USDT` +
              (row.price_change_percent ? ` (${row.price_change_percent}% over 24h)` : "") +
              `. Source: public Binance spot data, simulated workspace.`,
            tool: "market.overview",
          };
        }

        case "candles": {
          const candles = await api.candles(intent.symbol, intent.interval, 5);
          if (!candles.length) {
            return { text: `No ${intent.interval} candles came back for ${intent.symbol}.`, tool: "market.candles" };
          }
          const lines = candles
            .slice(-5)
            .map(
              (c) =>
                `${new Date(c.open_time).toLocaleString()}  O ${c.open}  H ${c.high}  L ${c.low}  C ${c.close}`,
            );
          return {
            text: `Last ${lines.length} ${intent.interval} candles for ${intent.symbol}:\n${lines.join("\n")}`,
            tool: "market.candles",
          };
        }

        case "portfolio": {
          const p = await api.portfolio();
          const positions = p.positions.length
            ? p.positions
                .map((x) => `• ${x.symbol}: ${x.quantity} @ ${x.average_cost}`)
                .join("\n")
            : "• no open positions";
          return {
            text:
              `Equity ${p.equity} ${p.base_currency} (${p.equity_php} PHP)\n` +
              `Cash ${p.cash} · Realized ${p.realized_pnl} · Unrealized ${p.unrealized_pnl}\n` +
              `Total return ${p.total_return_pct}%\n${positions}`,
            tool: "portfolio.get",
          };
        }

        case "risk": {
          const r = await api.riskSummary();
          const checks = (r.checks ?? [])
            .map((c) => `• ${c.rule}: ${c.passed ? "ok" : "breach"} — ${c.message}`)
            .join("\n");
          return {
            text:
              `${r.checks?.length ?? 0} risk checks, ${r.open_events ?? 0} open event(s), ` +
              `${r.critical_events ?? 0} critical:\n${checks || "• none"}`,
            tool: "risk.summary",
          };
        }

        case "health": {
          const h = await api.health();
          const db = h.database as { ok?: boolean };
          const md = h.market_data as { level?: string; ws_connected?: boolean };
          const sch = h.scheduler as { enabled?: boolean };
          return {
            text:
              `Status ${h.status} · v${h.version} · ${h.environment}\n` +
              `Database ${db?.ok ? "ok" : "down"} · Market feed ${md?.level ?? "?"}` +
              `${md?.ws_connected ? " (websocket connected)" : ""}\n` +
              `Scheduler ${sch?.enabled ? "enabled" : "disabled"} · ` +
              `Agent queue ${h.agent_queue?.queued ?? 0} queued, ${h.agent_queue?.dead ?? 0} dead`,
            tool: "health.get",
          };
        }

        case "notifications": {
          const n = await api.notifications();
          if (!n.length) return { text: "No notifications right now.", tool: "notifications.list" };
          return {
            text: n
              .slice(0, 8)
              .map((x) => `• [${x.severity}] ${x.title}`)
              .join("\n"),
            tool: "notifications.list",
          };
        }

        case "run_cycle": {
          const r = await api.runAgent("Requested from the agent console");
          return {
            text:
              `Paper cycle ${r.status} — ${r.proposals?.length ?? 0} proposal(s), ` +
              `${r.decisions?.length ?? 0} decision(s). ${r.reasoning ?? ""}`.trim(),
            tool: "agent.run",
          };
        }

        default:
          return {
            text:
              "I didn't catch an action in that. I can look up prices, candles, your portfolio, " +
              "risk, health and notifications, or run a paper cycle. Type “help” for examples.",
            tool: "noop",
          };
      }
    },
    [],
  );

  async function send(e?: React.FormEvent) {
    e?.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    push({ role: "user", text });
    setBusy(true);
    try {
      const result = await execute(text);
      push({ role: "agent", text: result.text, tool: result.tool });
    } catch (err) {
      push({
        role: "agent",
        text: err instanceof Error ? err.message : String(err),
        error: true,
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {/* Floating launcher */}
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={open ? "Close the agent console" : "Open the agent console"}
        aria-expanded={open}
        className={cn(
          "fixed bottom-5 right-5 z-40 flex h-14 w-14 items-center justify-center rounded-full",
          "border border-accent/30 bg-accent text-ink-950 shadow-[0_10px_30px_-8px_rgba(74,222,128,0.55)]",
          "transition hover:scale-105 hover:bg-accent-dim active:scale-95",
          "focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:ring-offset-2 focus-visible:ring-offset-ink-950",
        )}
      >
        {open ? <X className="h-5 w-5" /> : <Bot className="h-6 w-6" />}
        {!open && (
          <span className="absolute -right-0.5 -top-0.5 flex h-3.5 w-3.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-60" />
            <span className="relative inline-flex h-3.5 w-3.5 rounded-full border-2 border-ink-950 bg-accent" />
          </span>
        )}
      </button>

      {/* Panel */}
      {open && (
        <div
          role="dialog"
          aria-label="Open Trade agent"
          className={cn(
            "fixed bottom-24 right-5 z-40 flex w-[min(24rem,calc(100vw-2.5rem))] flex-col",
            "overflow-hidden rounded-xl border border-ink-700/80 bg-ink-900/95 shadow-2xl backdrop-blur",
            "h-[min(32rem,calc(100vh-8rem))]",
          )}
        >
          <header className="flex items-center gap-2.5 border-b border-ink-700/70 px-3.5 py-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/15 text-accent">
              <Sparkles className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-slate-100">Open Trade agent</p>
              <p className="truncate text-2xs text-slate-500">
                Acts on this workspace · paper trading
              </p>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-md p-1 text-slate-500 transition hover:bg-ink-800 hover:text-slate-200"
              aria-label="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </header>

          <div ref={scrollRef} className="flex-1 space-y-2.5 overflow-y-auto px-3.5 py-3">
            {messages.map((m) => (
              <div
                key={m.id}
                className={cn("flex", m.role === "user" ? "justify-end" : "justify-start")}
              >
                <div
                  className={cn(
                    "max-w-[85%] whitespace-pre-wrap break-words rounded-lg px-2.5 py-2 text-2xs leading-relaxed",
                    m.role === "user"
                      ? "bg-accent/15 text-slate-100"
                      : m.error
                        ? "border border-danger/30 bg-danger/10 text-danger"
                        : "border border-ink-700/60 bg-ink-850/70 text-slate-300",
                  )}
                >
                  {m.text}
                  {m.tool && m.tool !== "noop" && m.tool !== "help" && (
                    <span className="mt-1.5 block font-mono text-[0.625rem] text-slate-600">
                      ran {m.tool}
                    </span>
                  )}
                </div>
              </div>
            ))}
            {busy && (
              <div className="flex items-center gap-1.5 text-2xs text-slate-500">
                <Loader2 className="h-3 w-3 animate-spin" /> working…
              </div>
            )}
          </div>

          <form onSubmit={send} className="flex items-center gap-1.5 border-t border-ink-700/70 p-2.5">
            <input
              ref={inputRef}
              className="input flex-1"
              placeholder="Ask or tell the agent…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={busy}
            />
            <button
              type="submit"
              className="btn btn-primary shrink-0 px-2.5 py-1.5"
              disabled={busy || !input.trim()}
              aria-label="Send"
            >
              <Send className="h-3.5 w-3.5" />
            </button>
          </form>
        </div>
      )}
    </>
  );
}
