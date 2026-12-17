"use client";

import { AlertCircle } from "lucide-react";
import type { QueryResponse } from "@/lib/schema";
import { AnalysisPanel } from "./AnalysisPanel";
import { ChartView } from "./ChartView";
import { ExplainPanel } from "./ExplainPanel";
import { ExportButton } from "./ExportButton";
import { ResultsTable } from "./ResultsTable";

export function AssistantCard({ response }: { response: QueryResponse }) {
  const { error, error_category: category, sql } = response;

  if (error) {
    return (
      <div className="glass space-y-4 border-rose-500/30 p-5">
        <div className="flex items-start gap-3">
          <AlertCircle size={18} className="mt-0.5 shrink-0 text-rose-300" />
          <div className="min-w-0 space-y-2">
            <span className="inline-block rounded-md bg-rose-500/15 px-2 py-0.5 font-mono text-xs text-rose-300">
              {category ?? "error"}
            </span>
            <p className="text-sm text-ink/90 break-words">{error}</p>
          </div>
        </div>
        {sql && (
          <ExplainPanel
            sql={sql}
            tables={response.tables}
            assumptions={response.assumptions}
            joins={response.joins}
            uncertainJoins={response.uncertain_joins}
          />
        )}
      </div>
    );
  }

  return (
    <div className="glass space-y-4 p-5">
      <div className="flex items-start justify-between gap-4">
        <p className="text-sm leading-relaxed text-ink/90">{response.explanation}</p>
        {response.attempts > 1 && (
          <span className="shrink-0 rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-1 text-[11px] text-emerald-300">
            Fixed after {response.attempts - 1}{" "}
            {response.attempts - 1 === 1 ? "retry" : "retries"}
          </span>
        )}
        {response.latency_ms > 0 && (
          <span className="shrink-0 rounded-full bg-white/5 px-2.5 py-1 font-mono text-[11px] text-muted">
            {Math.round(response.latency_ms)} ms · {response.tokens} tok
          </span>
        )}
      </div>

      {response.analysis && <AnalysisPanel analysis={response.analysis} />}

      {response.chart ? <ChartView chart={response.chart} /> : null}

      <ResultsTable
        columns={response.columns}
        rows={response.rows}
        truncated={response.truncated}
      />

      {sql && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <ExplainPanel
            sql={sql}
            tables={response.tables}
            assumptions={response.assumptions}
            joins={response.joins}
            uncertainJoins={response.uncertain_joins}
          />
          <ExportButton sql={sql} />
        </div>
      )}
    </div>
  );
}