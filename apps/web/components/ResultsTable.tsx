"use client";

import { motion } from "motion/react";
import type { CellValue } from "@/lib/schema";
import { formatCell, isNumericLike } from "@/lib/format";

const MAX_RENDERED_ROWS = 200;

type Props = {
  columns: string[];
  rows: CellValue[][];
  truncated: boolean;
};

export function ResultsTable({ columns, rows, truncated }: Props) {
  if (rows.length === 0) {
    return (
      <div className="rounded-xl border border-white/10 bg-black/20 px-4 py-6 text-center text-sm text-muted">
        The query returned no rows.
      </div>
    );
  }

  const visible = rows.slice(0, MAX_RENDERED_ROWS);

  return (
    <div className="overflow-hidden rounded-xl border border-white/10 bg-black/20">
      <div className="max-h-80 overflow-auto [scrollbar-width:thin]">
        <table className="w-full border-collapse font-mono text-sm">
          <thead className="sticky top-0 z-10 bg-surface/95 backdrop-blur">
            <tr>
              {columns.map((col) => (
                <th
                  key={col}
                  scope="col"
                  className="px-4 py-2.5 text-left text-xs font-medium tracking-wider text-violet-300/80 uppercase"
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, r) => (
              <motion.tr
                key={r}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ delay: Math.min(r * 0.012, 0.35), duration: 0.25 }}
                className="border-t border-white/5 transition-colors hover:bg-violet-500/10"
              >
                {row.map((cell, c) => (
                  <td
                    key={c}
                    className={`px-4 py-2 whitespace-nowrap ${
                      isNumericLike(cell) ? "text-right text-cyan-200 tabular-nums" : "text-ink"
                    }`}
                  >
                    {formatCell(cell)}
                  </td>
                ))}
              </motion.tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex justify-between border-t border-white/5 px-4 py-2 text-xs text-muted">
        <span>
          {rows.length} row{rows.length === 1 ? "" : "s"}
          {rows.length > MAX_RENDERED_ROWS && ` (showing ${MAX_RENDERED_ROWS})`}
        </span>
        {truncated && <span className="text-amber-300">Truncated at the row limit</span>}
      </div>
    </div>
  );
}