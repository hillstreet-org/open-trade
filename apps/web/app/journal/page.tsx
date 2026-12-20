"use client";

import { BookOpen, Save } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, pct, qty, tone, when } from "@/lib/format";
import type { Trade } from "@/lib/types";

export default function JournalPage() {
  const [trades, setTrades] = useState<Trade[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const [tags, setTags] = useState("");

  const load = useCallback(async () => {
    try {
      setTrades(await api.journal(100));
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

  const wins = trades.filter((t) => Number(t.realized_pnl) > 0).length;
  const totalPnl = trades.reduce((s, t) => s + Number(t.realized_pnl), 0);
  const totalFees = trades.reduce((s, t) => s + Number(t.fees), 0);

  async function save(id: string) {
    await api.updateJournal(id, {
      notes,
      tags: tags.split(",").map((t) => t.trim()).filter(Boolean),
    });
    setEditing(null);
    await load();
  }

  return (
    <Shell>
      <PageHeader
        title="Trade Journal"
        description="Every closed simulated round-trip, with the notes and tags you attach. The journal is the record of why a trade happened, not just what it cost."
      />

      {loading ? (
        <Panel>
          <Loading label="Loading journal" />
        </Panel>
      ) : error && !trades.length ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Closed trades" value={trades.length} hint="simulated round-trips" />
            <Stat
              label="Win rate"
              value={trades.length ? `${((wins / trades.length) * 100).toFixed(1)}%` : "—"}
              hint={`${wins} winners`}
            />
            <Stat label="Realized P&L" value={money(totalPnl, 2)} tone={tone(totalPnl)} hint="USDT, simulated" />
            <Stat label="Fees paid" value={money(totalFees, 4)} hint="USDT, simulated" />
          </div>

          <Panel title="Journal entries" subtitle="Click a row to add notes and tags">
            {trades.length === 0 ? (
              <Empty
                icon={<BookOpen className="h-6 w-6" />}
                title="No closed trades yet"
                body="A journal entry is created when a simulated position is fully closed. Open and close a position in Paper Trading to start the record."
              />
            ) : (
              <div className="space-y-2">
                {trades.map((t) => (
                  <div key={t.id} className="rounded-lg border border-ink-700/60 bg-ink-850/50">
                    <button
                      className="flex w-full items-center gap-3 px-3 py-2.5 text-left"
                      onClick={() => {
                        setEditing(editing === t.id ? null : t.id);
                        setNotes(t.notes);
                        setTags(t.tags.join(", "));
                      }}
                    >
                      <Badge tone={t.side === "buy" ? "good" : "bad"}>{t.side}</Badge>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-xs font-medium text-slate-200">
                          {t.symbol.replace("USDT", "/USDT")} · {qty(t.quantity)}
                        </span>
                        <span className="block text-2xs text-slate-600">
                          {money(t.entry_price, 2)} → {money(t.exit_price, 2)} · {when(t.closed_at)}
                        </span>
                      </span>
                      <span className="shrink-0 text-right">
                        <span className={`num block text-xs ${tone(t.realized_pnl)}`}>
                          {money(t.realized_pnl, 2)}
                        </span>
                        <span className="num block text-2xs text-slate-600">{pct(t.return_pct)}</span>
                      </span>
                    </button>

                    {editing === t.id && (
                      <div className="space-y-2 border-t border-ink-700/60 px-3 py-2.5">
                        <div>
                          <label className="label mb-1 block">Notes</label>
                          <textarea
                            className="input min-h-[70px] resize-y"
                            value={notes}
                            onChange={(e) => setNotes(e.target.value)}
                            placeholder="Why did you take this trade? What would you do differently?"
                          />
                        </div>
                        <div>
                          <label className="label mb-1 block">Tags (comma separated)</label>
                          <input
                            className="input"
                            value={tags}
                            onChange={(e) => setTags(e.target.value)}
                            placeholder="breakout, trend, mistake"
                          />
                        </div>
                        <div className="flex justify-end gap-2">
                          <button className="btn" onClick={() => setEditing(null)}>
                            Cancel
                          </button>
                          <button className="btn btn-primary" onClick={() => void save(t.id)}>
                            <Save className="h-3.5 w-3.5" /> Save
                          </button>
                        </div>
                      </div>
                    )}

                    {editing !== t.id && (t.notes || t.tags.length > 0) && (
                      <div className="border-t border-ink-700/60 px-3 py-2">
                        {t.notes && <p className="text-2xs leading-relaxed text-slate-400">{t.notes}</p>}
                        {t.tags.length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {t.tags.map((tag) => (
                              <span
                                key={tag}
                                className="rounded border border-ink-600 bg-ink-800 px-1.5 py-0.5 text-2xs text-slate-500"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Panel>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
