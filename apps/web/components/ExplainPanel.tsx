"use client";

import { AnimatePresence, motion } from "motion/react";
import { AlertTriangle, Check, ChevronDown, Copy, ShieldCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { Join } from "@/lib/schema";

type Props = {
  sql: string;
  tables: string[];
  assumptions: string[];
  joins: Join[];
  uncertainJoins: Join[];
};

export function ExplainPanel({ sql, tables, assumptions, joins, uncertainJoins }: Props) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  async function copySql() {
    await navigator.clipboard.writeText(sql);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  }

  return (
    <section className="overflow-hidden rounded-xl border border-white/10 bg-black/20">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left text-sm text-muted transition-colors hover:text-ink"
      >
        <span className="flex flex-wrap items-center gap-2">
          How this was computed
          <Badge>{tables.length} table{tables.length === 1 ? "" : "s"}</Badge>
          {uncertainJoins.length > 0 && (
            <Badge tone="amber">{uncertainJoins.length} uncertain join</Badge>
          )}
        </span>
        <motion.span animate={{ rotate: open ? 180 : 0 }} transition={{ duration: 0.25 }}>
          <ChevronDown size={16} />
        </motion.span>
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            key="body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.3, ease: "easeOut" }}
            className="overflow-hidden"
          >
            <div className="space-y-5 px-4 pb-4">
              <Block title="Tables read">
                {tables.length === 0 ? (
                  <Muted>No tables reported.</Muted>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {tables.map((t) => (
                      <span
                        key={t}
                        className="rounded-md border border-violet-400/30 bg-violet-500/10 px-2 py-0.5 font-mono text-xs text-violet-200"
                      >
                        {t}
                      </span>
                    ))}
                  </div>
                )}
              </Block>

              <Block title="Assumptions">
                {assumptions.length === 0 ? (
                  <Muted>No assumptions were needed.</Muted>
                ) : (
                  <ul className="list-disc space-y-1 pl-5 text-sm text-ink/90">
                    {assumptions.map((a) => (
                      <li key={a}>{a}</li>
                    ))}
                  </ul>
                )}
              </Block>

              <Block title="Joins">
                {joins.length === 0 ? (
                  <Muted>This query has no joins.</Muted>
                ) : (
                  <div className="space-y-2">
                    {joins.map((j) => (
                      <JoinRow key={`${j.left}=${j.right}`} join={j} />
                    ))}
                  </div>
                )}
                {joins.length > 0 && uncertainJoins.length === 0 && (
                  <p className="mt-2 text-xs text-emerald-300/80">
                    Every join is backed by a declared foreign key.
                  </p>
                )}
              </Block>

              <Block title="SQL">
                <div className="relative">
                  <pre className="overflow-x-auto rounded-lg bg-black/40 p-4 font-mono text-xs leading-relaxed text-cyan-100">
                    {sql}
                  </pre>
                  <button
                    type="button"
                    onClick={copySql}
                    className="absolute top-2 right-2 inline-flex items-center gap-1.5 rounded-md border border-white/10 bg-surface/90 px-2 py-1 text-xs text-muted transition hover:text-ink"
                  >
                    {copied ? <Check size={12} /> : <Copy size={12} />}
                    {copied ? "Copied" : "Copy"}
                  </button>
                </div>
              </Block>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h4 className="mb-2 text-xs font-medium tracking-wider text-muted uppercase">{title}</h4>
      {children}
    </div>
  );
}

function Muted({ children }: { children: ReactNode }) {
  return <p className="text-sm text-muted">{children}</p>;
}

function Badge({ children, tone = "violet" }: { children: ReactNode; tone?: "violet" | "amber" }) {
  const styles =
    tone === "amber"
      ? "bg-amber-400/15 text-amber-300"
      : "bg-white/5 text-muted";
  return <span className={`rounded-md px-1.5 py-0.5 text-xs ${styles}`}>{children}</span>;
}

function JoinRow({ join }: { join: Join }) {
  const uncertain = join.confidence === "uncertain";
  return (
    <div
      className={`flex items-start gap-3 rounded-lg border px-3 py-2 text-xs ${
        uncertain
          ? "border-amber-400/30 bg-amber-400/5"
          : "border-emerald-400/20 bg-emerald-400/5"
      }`}
    >
      {uncertain ? (
        <AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber-300" />
      ) : (
        <ShieldCheck size={14} className="mt-0.5 shrink-0 text-emerald-300" />
      )}
      <div className="min-w-0">
        <p className="font-mono text-ink">
          {join.left} = {join.right}
        </p>
        <p className="text-muted">{join.reason}</p>
      </div>
    </div>
  );
}