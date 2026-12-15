"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, ask } from "./api";
import type { QueryResponse } from "./schema";

export type UserMessage = { id: string; role: "user"; text: string };
export type AssistantMessage = { id: string; role: "assistant"; response: QueryResponse };
export type SystemMessage = { id: string; role: "system"; text: string };
export type Message = UserMessage | AssistantMessage | SystemMessage;

export type ChatStatus = "idle" | "loading" | "error";
export type ChatMode = "question" | "clarification";

export function useChat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [status, setStatus] = useState<ChatStatus>("idle");
  const [mode, setMode] = useState<ChatMode>("question");
  const controller = useRef<AbortController | null>(null);

  // Cancel any in-flight request when the page unmounts.
  useEffect(() => () => controller.current?.abort(), []);

  const send = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || status === "loading") return;

      const ac = new AbortController();
      controller.current = ac;

      setMessages((m) => [...m, { id: crypto.randomUUID(), role: "user", text: trimmed }]);
      setStatus("loading");

      try {
        const response = await ask({ question: trimmed, sessionId }, ac.signal);
        setSessionId(response.session_id);
        setMode(response.clarification ? "clarification" : "question");
        setMessages((m) => [
          ...m,
          { id: crypto.randomUUID(), role: "assistant", response },
        ]);
        setStatus("idle");
      } catch (err) {
        if (ac.signal.aborted) return;
        const text = err instanceof ApiError ? err.message : "Something went wrong.";
        setMessages((m) => [...m, { id: crypto.randomUUID(), role: "system", text }]);
        setStatus("error");
      }
    },
    [sessionId, status],
  );

  const reset = useCallback(() => {
    controller.current?.abort();
    setMessages([]);
    setSessionId(null);
    setMode("question");
    setStatus("idle");
  }, []);

  return {
    messages,
    sessionId,
    status,
    mode,
    busy: status === "loading",
    send,
    reset,
  };
}