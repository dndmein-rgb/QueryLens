"use client";

import { motion } from "motion/react";
import { Coins, MessageSquare, Timer, type LucideIcon } from "lucide-react";
import type { AssistantMessage, Message } from "@/lib/useChat";

export function StatStrip({ messages }: { messages: Message[] }) {
  const answers = messages.filter(
    (m): m is AssistantMessage => m.role === "assistant" && !m.response.clarification,
  );
  const questions = messages.filter((m) => m.role === "user").length;
  const tokens = answers.reduce((sum, m) => sum + m.response.tokens, 0);
  const avgLatency =
    answers.length === 0
      ? 0
      : answers.reduce((sum, m) => sum + m.response.latency_ms, 0) / answers.length;

  const stats: { label: string; value: string; icon: LucideIcon }[] = [
    { label: "Questions", value: String(questions), icon: MessageSquare },
    { label: "Avg latency", value: `${Math.round(avgLatency)} ms`, icon: Timer },
    { label: "Tokens used", value: tokens.toLocaleString(), icon: Coins },
  ];

  return (
    <div className="grid grid-cols-3 gap-3">
      {stats.map((s, i) => (
        <motion.div
          key={s.label}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: i * 0.08, duration: 0.4 }}
          whileHover={{ y: -2 }}
          className="glass flex items-center gap-3 px-4 py-3"
        >
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-violet-500/15 text-violet-300">
            <s.icon size={16} />
          </div>
          <div className="min-w-0">
            <p className="text-[11px] tracking-wider text-muted uppercase">{s.label}</p>
            <p className="font-mono text-lg font-semibold text-ink">{s.value}</p>
          </div>
        </motion.div>
      ))}
    </div>
  );
}