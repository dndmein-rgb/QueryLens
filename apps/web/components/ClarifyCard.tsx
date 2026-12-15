"use client";

import { motion } from "motion/react";
import { HelpCircle } from "lucide-react";

type Props = {
  question: string;
  options: string[];
  active: boolean;
  busy: boolean;
  onPick: (option: string) => void;
};

export function ClarifyCard({ question, options, active, busy, onPick }: Props) {
  const interactive = active && !busy;

  return (
    <div className="glass space-y-4 border-cyan-400/25 p-5">
      <div className="flex items-center gap-2 text-xs font-medium tracking-wider text-cyan-300 uppercase">
        <HelpCircle size={14} />
        One question first
      </div>
      <p className="text-base text-ink">{question}</p>

      <div className="grid gap-2 sm:grid-cols-2">
        {options.map((option, i) => (
          <motion.button
            key={option}
            type="button"
            disabled={!interactive}
            onClick={() => onPick(option)}
            whileHover={interactive ? { y: -2 } : undefined}
            whileTap={interactive ? { scale: 0.98 } : undefined}
            className="flex items-start gap-3 rounded-xl border border-cyan-400/20 bg-cyan-400/5 px-4 py-3 text-left text-sm text-ink transition-colors hover:border-cyan-300/60 hover:bg-cyan-400/10 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <span className="font-mono text-cyan-300">{i + 1}</span>
            <span>{option}</span>
          </motion.button>
        ))}
      </div>

      {!active && (
        <p className="text-xs text-muted">This question was superseded by a later message.</p>
      )}
    </div>
  );
}