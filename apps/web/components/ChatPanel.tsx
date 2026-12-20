"use client";

import { useEffect } from "react";
import { useChat } from "@/lib/useChat";
import { ChatView } from "./ChatView";
import { Composer } from "./Composer";
import { StatStrip } from "./StatStrip";

type Props = {
  userId: string;
  databaseId: string;
  onDataThrough?: (value: string | null) => void;
};

export function ChatPanel({ userId, databaseId, onDataThrough }: Props) {
  const chat = useChat(databaseId, userId);

  // Report the freshness value up to the header. This runs after render, so it
  // does not change the chat's own state.
  useEffect(() => {
    onDataThrough?.(chat.dataThrough);
  }, [chat.dataThrough, onDataThrough]);

  return (
    <>
      <StatStrip messages={chat.messages} />
      <ChatView messages={chat.messages} busy={chat.busy} onSend={chat.send} />
      <Composer mode={chat.mode} busy={chat.busy} onSend={chat.send} />
    </>
  );
}