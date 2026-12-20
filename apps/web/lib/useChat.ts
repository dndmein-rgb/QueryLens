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

type SavedChat = {
  messages: Message[];
  sessionId: string | null;
  mode: ChatMode;
  dataThrough: string | null;
};

const STORAGE_PREFIX = "ql_chat:";

function storageKey(userId: string): string {
  return `${STORAGE_PREFIX}${userId}`;
}

function loadChat(userId: string): SavedChat | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(storageKey(userId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as SavedChat;
    if (!Array.isArray(parsed.messages)) return null;
    return parsed;
  } catch {
    return null;
  }
}

function saveChat(userId: string, chat: SavedChat): void {
  try {
    window.localStorage.setItem(storageKey(userId), JSON.stringify(chat));
  } catch {
    // Storage is full or disabled. The chat still works without persistence.
  }
}

export function clearChat(userId: string | null | undefined): void {
  if (!userId) return;
  try {
    window.localStorage.removeItem(storageKey(userId));
  } catch {
    // Ignore storage errors.
  }
}

/**
 * Chat state for one database. The transcript is saved per user in
 * localStorage, so a refresh restores it. The server session id is stored
 * alongside it, so follow-up questions keep their context while the
 * server session is still alive (30 minutes idle).
 */
export function useChat(databaseId: string = "sample", userId: string | null = null) {
  // The lazy initializer runs once on the first render and reads storage
  // synchronously. No effect calls setState, so no cascading renders.
  const [initial] = useState(() => (userId ? loadChat(userId) : null));
  const [messages, setMessages] = useState<Message[]>(initial?.messages ?? []);
  const [sessionId, setSessionId] = useState<string | null>(initial?.sessionId ?? null);
  const [status, setStatus] = useState<ChatStatus>("idle");
  const [mode, setMode] = useState<ChatMode>(initial?.mode ?? "question");
  const [dataThrough, setDataThrough] = useState<string | null>(initial?.dataThrough ?? null);
  const controller = useRef<AbortController | null>(null);

  // Writing to localStorage is an external effect, so this does not call setState.
  useEffect(() => {
    if (!userId) return;
    saveChat(userId, { messages, sessionId, mode, dataThrough });
  }, [messages, sessionId, mode, dataThrough, userId]);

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
        const response = await ask({ question: trimmed, sessionId, databaseId }, ac.signal);
        setSessionId(response.session_id);
        setMode(response.clarification ? "clarification" : "question");
        setDataThrough(response.data_through ?? null);
        setMessages((m) => [...m, { id: crypto.randomUUID(), role: "assistant", response }]);
        setStatus("idle");
      } catch (err) {
        if (ac.signal.aborted) return;
        const message = err instanceof ApiError ? err.message : "Something went wrong.";
        setMessages((m) => [...m, { id: crypto.randomUUID(), role: "system", text: message }]);
        setStatus("error");
      }
    },
    [sessionId, status, databaseId],
  );

  const reset = useCallback(() => {
    controller.current?.abort();
    clearChat(userId);
    setMessages([]);
    setSessionId(null);
    setMode("question");
    setDataThrough(null);
    setStatus("idle");
  }, [userId]);

  return {
    messages,
    sessionId,
    status,
    mode,
    dataThrough,
    busy: status === "loading",
    send,
    reset,
  };
}