"use client";

import { useState } from "react";
import { AlertCircle, RefreshCw } from "lucide-react";
import { ApiError, rerunSql } from "@/lib/api";
import type { QueryResponse } from "@/lib/schema";
import { AnalysisPanel } from "./AnalysisPanel";
import { ChartView } from "./ChartView";
import { ExplainPanel } from "./ExplainPanel";
import { ExportButton } from "./ExportButton";
import { ResultsTable } from "./ResultsTable";

export function AssistantCard({ response: initial }: { response: QueryResponse }) {
  const [response, setResponse] = useState<QueryResponse>(initial);
  const [rerunning, setRerunning] = useState(false);
  const [rerunError, setRerunError] = useState<string | null>(null);
  const { error, error_category: category, sql } = response;

  async function rerun() {
    if (!sql) return;
    setRerunning(true);
    setRerunError(null);
    try {
      const fresh = await rerunSql(sql);
      setResponse({ ...response, columns: fresh.columns, rows: fresh.rows, truncated: fresh.truncated });
    } catch (err) {
      setRerunError(err instanceof ApiError ? err.message : "Re-run failed.");
    } finally {
      setRerunning(false);
    }
  }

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

        {response.attempt_log.length > 0 && (
          <div className="space-y-1">
            <p className="text-xs font-medium tracking-wider text-muted uppercase">
              What was tried
            </p>
            <ol className="space-y-1 text-xs text-muted">
              {response.attempt_log.map((a) => (
                <li key={a.number}>
                  Attempt {a.number}: {a.error_category ?? "ok"}
                  {a.rule ? ` (${a.rule})` : ""}
                </li>
              ))}
            </ol>
          </div>
        )}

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

      {rerunError && <p className="text-xs text-rose-300">{rerunError}</p>}

      {sql && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <ExplainPanel
            sql={sql}
            tables={response.tables}
            assumptions={response.assumptions}
            joins={response.joins}
            uncertainJoins={response.uncertain_joins}
          />
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={rerun}
              disabled={rerunning}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 px-3 py-1 text-xs text-muted transition hover:border-violet-400/50 hover:text-ink disabled:opacity-40"
            >
              <RefreshCw size={12} className={rerunning ? "animate-spin" : ""} />
              Re-run SQL
            </button>
            <ExportButton sql={sql} />
          </div>
        </div>
      )}
    </div>
  );
}