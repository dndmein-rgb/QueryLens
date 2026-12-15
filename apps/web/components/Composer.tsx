"use client";

import { motion } from "motion/react";
import { ArrowUp } from "lucide-react";
import { useState } from "react";
import type { ChatMode } from "@/lib/useChat";

const MAX_QUESTION_LENGTH = 500;

type Props = {
  mode: ChatMode;
  busy: boolean;
  onSend: (text: string) => void;
};

export function Composer({ mode, busy, onSend }: Props) {
  const [value, setValue] = useState("");
  const canSend = value.trim().length > 0 && !busy;

  function submit() {
    if (!canSend) return;
    onSend(value);
    setValue("");
  }

  return (
    <div className="space-y-2">
      {mode === "clarification" && (
        <p className="px-2 text-xs text-cyan-300">
          Answering a clarifying question. Pick an option above or type your own answer.
        </p>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className="glass glow-focus flex items-end gap-2 p-2 transition-shadow duration-300"
      >
        <textarea
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            // Enter sends, Shift+Enter adds a line. isComposing protects IME input.
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          rows={1}
          maxLength={MAX_QUESTION_LENGTH}
          placeholder={
            mode === "clarification" ? "Your answer…" : "Ask a question about your data…"
          }
          className="max-h-40 flex-1 resize-none bg-transparent px-3 py-2 text-sm text-ink placeholder:text-muted focus:outline-none"
        />
        <motion.button
          type="submit"
          disabled={!canSend}
          whileTap={{ scale: 0.9 }}
          aria-label="Send"
          className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-500 text-white shadow-[0_0_24px_-4px_rgb(168_85_247)] transition disabled:opacity-30 disabled:shadow-none"
        >
          <ArrowUp size={18} />
        </motion.button>
      </form>
    </div>
  );
}