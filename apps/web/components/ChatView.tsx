"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef } from "react";
import type { Message } from "@/lib/useChat";
import { AssistantCard } from "./AssistantCard";
import { ClarifyCard } from "./ClarifyCard";
import { TypingDots } from "./TypingDots";


const STARTERS = [
  "How many orders were cancelled in 2025?",
  "What was revenue by month in 2025?",
  "How many customers have never placed an order?",
];

type Props = {
  messages: Message[];
  busy: boolean;
  onSend: (text: string) => void;
};

export function ChatView({ messages, busy, onSend }: Props) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, busy]);

  if (messages.length === 0) {
    return <EmptyState onPick={onSend} />;
  }

  const lastIndex = messages.length - 1;

  return (
    <div className="min-h-0 flex-1 space-y-6 overflow-y-auto pr-1 pb-4 [scrollbar-width:thin]">
      <AnimatePresence initial={false}>
        {messages.map((m, i) => (
          <motion.div
            key={m.id}
            initial={{ opacity: 0, y: 14, filter: "blur(6px)" }}
            animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
            transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
          >
            {m.role === "user" && <UserBubble text={m.text} />}
            {m.role === "system" && (
              <p className="text-center text-xs text-amber-300/80">{m.text}</p>
            )}
            {m.role === "assistant" &&
              (m.response.clarification ? (
                <ClarifyCard
                  question={m.response.clarification}
                  options={m.response.clarification_options}
                  active={i === lastIndex}
                  busy={busy}
                  onPick={onSend}
                />
              ) : (
                <AssistantCard response={m.response} />
              ))}
          </motion.div>
        ))}
      </AnimatePresence>

      {busy && <TypingDots />}
      <div ref={endRef} />
    </div>
  );
}

function UserBubble({ text }: { text: string }) {
  return (
    <div className="ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-md bg-gradient-to-br from-violet-600 to-fuchsia-600 px-4 py-2.5 text-sm text-white shadow-[0_0_30px_-8px_rgb(168_85_247/0.8)]">
      {text}
    </div>
  );
}

function EmptyState({ onPick }: { onPick: (text: string) => void }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-8 text-center">
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6 }}
        className="space-y-3"
      >
        <h2 className="shimmer-text text-3xl font-semibold tracking-tight sm:text-4xl">
          Ask your data anything
        </h2>
        <p className="text-muted">
          Every answer shows the SQL, the tables it read, and any join it could not prove.
        </p>
      </motion.div>
      <div className="grid w-full max-w-2xl gap-2 sm:grid-cols-3">
        {STARTERS.map((text, i) => (
          <motion.button
            key={text}
            type="button"
            onClick={() => onPick(text)}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.2 + i * 0.1 }}
            whileHover={{ y: -3 }}
            className="glass p-4 text-left text-sm text-ink/90 transition-colors hover:border-violet-400/50"
          >
            {text}
          </motion.button>
        ))}
      </div>
    </div>
  );
}