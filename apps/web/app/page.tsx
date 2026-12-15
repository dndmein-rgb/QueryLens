"use client";

import { motion } from "motion/react";
import { RotateCcw, Sparkles } from "lucide-react";
import { Aurora } from "@/components/Aurora";
import { ChatView } from "@/components/ChatView";
import { Composer } from "@/components/Composer";
import { StatStrip } from "@/components/StatStrip";
import { useChat } from "@/lib/useChat";

export default function Page() {
  const chat = useChat();

  return (
    <div className="relative min-h-dvh">
      <Aurora />
      <main className="mx-auto flex h-dvh max-w-4xl flex-col gap-4 px-4 py-6">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <motion.div
              whileHover={{ rotate: -8, scale: 1.05 }}
              className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-500 shadow-[0_0_24px_-4px_rgb(168_85_247)]"
            >
              <Sparkles size={18} />
            </motion.div>
            <div>
              <h1 className="shimmer-text text-lg font-semibold tracking-tight">QueryLens</h1>
              <p className="text-xs text-muted">Ask your data in plain English</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="rounded-full border border-cyan-400/30 bg-cyan-400/10 px-3 py-1 text-xs text-cyan-200">
              Sample DB
            </span>
            <button
              type="button"
              onClick={chat.reset}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 px-3 py-1 text-xs text-muted transition hover:border-violet-400/50 hover:text-ink"
            >
              <RotateCcw size={12} />
              New chat
            </button>
          </div>
        </header>

        <StatStrip messages={chat.messages} />

        <ChatView messages={chat.messages} busy={chat.busy} onSend={chat.send} />

        <Composer mode={chat.mode} busy={chat.busy} onSend={chat.send} />
      </main>
    </div>
  );
}