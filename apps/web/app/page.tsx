
"use client";

import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { LogOut, RotateCcw, Sparkles } from "lucide-react";
import { Aurora } from "@/components/Aurora";
import { AuthScreen } from "@/components/AuthScreen";
import { ChatPanel } from "@/components/ChatPanel";
import { DatabasePicker } from "@/components/DatabasePicker";
import { AuthProvider, useAuth } from "@/lib/auth";
import { configureApiAuth } from "@/lib/api";
import { clearChat } from "@/lib/useChat";

function AppShell() {
  const { user, ready, logout, accessToken, refreshAccess } = useAuth();

  const [databaseId, setDatabaseId] = useState("sample");
  const [chatKey, setChatKey] = useState(0);
  const [dataThrough, setDataThrough] = useState<string | null>(null);

  useEffect(() => {
    configureApiAuth(
      () => accessToken,
      () => refreshAccess(),
    );
  }, [accessToken, refreshAccess]);

  if (!ready) {
    return (
      <div className="relative grid min-h-dvh place-items-center">
        <Aurora />
        <p className="text-sm text-muted">Loading…</p>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="relative min-h-dvh">
        <Aurora />
        <AuthScreen />
      </div>
    );
  }

  const authenticatedUser = user;

  function handleDatabaseChange(nextDatabaseId: string) {
    if (nextDatabaseId === databaseId) return;

    clearChat(authenticatedUser.user_id, nextDatabaseId);

    setDatabaseId(nextDatabaseId);
    setDataThrough(null);
  }

  function handleNewChat() {
    clearChat(authenticatedUser.user_id, databaseId);
    setChatKey((current) => current + 1);
    setDataThrough(null);
  }

  function handleLogout() {
    clearChat(authenticatedUser.user_id, databaseId);
    void logout();
  }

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
              <h1 className="shimmer-text text-lg font-semibold tracking-tight">
                QueryLens
              </h1>

              <p className="text-xs text-muted">
                {authenticatedUser.email}
              </p>

              <p className="text-xs text-muted">
                Data through {dataThrough ?? "unknown"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <DatabasePicker
              value={databaseId}
              onChange={handleDatabaseChange}
            />

            <button
              type="button"
              onClick={handleNewChat}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 px-3 py-1 text-xs text-muted transition hover:border-violet-400/50 hover:text-ink"
            >
              <RotateCcw size={12} />
              New chat
            </button>

            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 px-3 py-1 text-xs text-muted transition hover:border-rose-400/40 hover:text-rose-200"
            >
              <LogOut size={12} />
              Sign out
            </button>
          </div>
        </header>

        <ChatPanel
          key={`${authenticatedUser.user_id}-${databaseId}-${chatKey}`}
          userId={authenticatedUser.user_id}
          databaseId={databaseId}
          onDataThrough={setDataThrough}
        />
      </main>
    </div>
  );
}

export default function Page() {
  return (
    <AuthProvider>
      <AppShell />
    </AuthProvider>
  );
}
