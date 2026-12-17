"use client";

import { AlertTriangle, ShieldCheck } from "lucide-react";
import type { Analysis, CellValue } from "@/lib/schema";
import { formatCell } from "@/lib/format";

const SOURCE_NOTE: Record<Analysis["summary_source"], string> = {
  model: "Summary written by the model and checked against the computed figures.",
  deterministic: "Built directly from the computed figures.",
  fallback_unverified:
    "Computed summary used. The model's wording quoted figures that were not computed.",
  fallback_provider: "Computed summary used. The language model was unavailable.",
  fallback_empty: "Computed summary used. There is no revenue to describe in these periods.",
};

export function AnalysisPanel({ analysis }: { analysis: Analysis }) {
  const { kind, grounded, summary_source, totals, anomalies } = analysis;

  const tiles: [string, CellValue][] =
    kind === "compare" && totals
      ? [
          [`Revenue, ${String(totals.period ?? "")}`, totals.current_total ?? null],
          [`Revenue, ${String(totals.previous_period ?? "")}`, totals.previous_total ?? null],
          ["Change", totals.total_change ?? null],
          ["Percent change", totals.pct_change ?? null],
        ]
      : [];

  return (
    <div className="space-y-3">
      {tiles.length > 0 && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {tiles.map(([label, value]) => (
            <div key={label} className="rounded-lg border border-white/10 bg-black/20 px-3 py-2">
              <p className="text-[11px] tracking-wider text-muted uppercase">{label}</p>
              <p className="font-mono text-sm text-ink">
                {value === null ? "n/a" : formatCell(value)}
                {label === "Percent change" && value !== null ? "%" : ""}
              </p>
            </div>
          ))}
        </div>
      )}

      {kind === "anomaly" && anomalies.length > 0 && (
        <ul className="space-y-2">
          {anomalies.map((a, i) => (
            <li
              key={`${String(a.label)}-${i}`}
              className="flex items-start gap-3 rounded-lg border border-amber-400/30 bg-amber-400/5 px-3 py-2 text-xs"
            >
              <AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber-300" />
              <div className="min-w-0">
                <p className="font-mono text-ink">
                  {String(a.label)}: {formatCell(a.revenue_vs_last_year_pct ?? null)}% of last year
                </p>
                <p className="text-muted">
                  Typical {formatCell(a.typical_pct ?? null)}%, robust z{" "}
                  {formatCell(a.robust_z ?? null)}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}

      {kind === "anomaly" && anomalies.length === 0 && (
        <p className="text-xs text-emerald-300/80">No month stood out in this scan.</p>
      )}

      <p className="flex items-center gap-1.5 text-xs text-muted">
        {grounded ? (
          <ShieldCheck size={12} className="text-emerald-300" />
        ) : (
          <AlertTriangle size={12} className="text-amber-300" />
        )}
        {SOURCE_NOTE[summary_source]}
      </p>
    </div>
  );
}