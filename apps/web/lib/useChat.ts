
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, ask } from "./api";
import type { QueryResponse } from "./schema";

export type UserMessage = {
  id: string;
  role: "user";
  text: string;
};

export type AssistantMessage = {
  id: string;
  role: "assistant";
  response: QueryResponse;
};

export type SystemMessage = {
  id: string;
  role: "system";
  text: string;
};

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

function storageKey(userId: string, databaseId: string): string {
  return `${STORAGE_PREFIX}${encodeURIComponent(userId)}:${encodeURIComponent(databaseId)}`;
}

function loadChat(userId: string, databaseId: string): SavedChat | null {
  if (typeof window === "undefined") return null;

  try {
    const raw = window.localStorage.getItem(storageKey(userId, databaseId));
    if (!raw) return null;

    const parsed: unknown = JSON.parse(raw);

    if (
      typeof parsed !== "object" ||
      parsed === null ||
      !("messages" in parsed) ||
      !Array.isArray(parsed.messages)
    ) {
      return null;
    }

    const chat = parsed as SavedChat;

    return {
      messages: chat.messages,
      sessionId: typeof chat.sessionId === "string" ? chat.sessionId : null,
      mode: chat.mode === "clarification" ? "clarification" : "question",
      dataThrough:
        typeof chat.dataThrough === "string" ? chat.dataThrough : null,
    };
  } catch {
    return null;
  }
}

function saveChat(
  userId: string,
  databaseId: string,
  chat: SavedChat,
): void {
  try {
    window.localStorage.setItem(
      storageKey(userId, databaseId),
      JSON.stringify(chat),
    );
  } catch {
    // Storage is full or disabled.
  }
}

export function clearChat(
  userId: string | null | undefined,
  databaseId: string,
): void {
  if (!userId) return;

  try {
    window.localStorage.removeItem(storageKey(userId, databaseId));
  } catch {
    // Ignore storage errors.
  }
}

export function useChat(
  databaseId: string = "sample",
  userId: string | null = null,
) {
  const [initial] = useState(() =>
    userId ? loadChat(userId, databaseId) : null,
  );

  const [messages, setMessages] = useState<Message[]>(
    initial?.messages ?? [],
  );

  const [sessionId, setSessionId] = useState<string | null>(
    initial?.sessionId ?? null,
  );

  const [status, setStatus] = useState<ChatStatus>("idle");

  const [mode, setMode] = useState<ChatMode>(
    initial?.mode ?? "question",
  );

  const [dataThrough, setDataThrough] = useState<string | null>(
    initial?.dataThrough ?? null,
  );

  const controller = useRef<AbortController | null>(null);
  const requestId = useRef(0);

  // Persist the current user's chat for the selected database.
  useEffect(() => {
    if (!userId) return;

    saveChat(userId, databaseId, {
      messages,
      sessionId,
      mode,
      dataThrough,
    });
  }, [messages, sessionId, mode, dataThrough, userId, databaseId]);

  // Abort pending requests when this ChatPanel instance unmounts.
  useEffect(() => {
    return () => {
      controller.current?.abort();
      requestId.current += 1;
    };
  }, []);

  const send = useCallback(
    async (text: string) => {
      const trimmed = text.trim();

      if (!trimmed || status === "loading") return;

      const ac = new AbortController();
      const currentRequestId = ++requestId.current;

      controller.current = ac;

      setMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "user",
          text: trimmed,
        },
      ]);

      setStatus("loading");

      try {
        const response = await ask(
          {
            question: trimmed,
            sessionId,
            databaseId,
          },
          ac.signal,
        );

        if (
          ac.signal.aborted ||
          currentRequestId !== requestId.current
        ) {
          return;
        }

        setSessionId(response.session_id);
        setMode(response.clarification ? "clarification" : "question");
        setDataThrough(response.data_through ?? null);

        setMessages((current) => [
          ...current,
          {
            id: crypto.randomUUID(),
            role: "assistant",
            response,
          },
        ]);

        setStatus("idle");
      } catch (err) {
        if (
          ac.signal.aborted ||
          currentRequestId !== requestId.current
        ) {
          return;
        }

        const message =
          err instanceof ApiError
            ? err.message
            : "Something went wrong.";

        setMessages((current) => [
          ...current,
          {
            id: crypto.randomUUID(),
            role: "system",
            text: message,
          },
        ]);

        setStatus("error");
      } finally {
        if (currentRequestId === requestId.current) {
          controller.current = null;
        }
      }
    },
    [sessionId, status, databaseId],
  );

  const reset = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    requestId.current += 1;

    clearChat(userId, databaseId);

    setMessages([]);
    setSessionId(null);
    setMode("question");
    setDataThrough(null);
    setStatus("idle");
  }, [userId, databaseId]);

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
