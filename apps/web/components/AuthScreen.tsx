"use client";

import { useState } from "react";
import { motion } from "motion/react";
import { Sparkles, Lock, Mail } from "lucide-react";
import { useAuth } from "@/lib/auth";

export function AuthScreen() {
  const { login, register } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "login") await login(email.trim(), password);
      else await register(email.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative flex min-h-dvh items-center justify-center px-4">
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        className="w-full max-w-md rounded-2xl border border-white/10 bg-black/40 p-8 shadow-[0_0_60px_-20px_rgb(168_85_247)] backdrop-blur-xl"
      >
        <div className="mb-8 flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-500">
            <Sparkles size={18} />
          </div>
          <div>
            <h1 className="shimmer-text text-xl font-semibold">QueryLens</h1>
            <p className="text-xs text-muted">Sign in to query your data</p>
          </div>
        </div>

        <div className="mb-6 flex rounded-full border border-white/10 p-1 text-sm">
          {(["login", "register"] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => {
                setMode(m);
                setError(null);
              }}
              className={`flex-1 rounded-full py-1.5 capitalize transition ${
                mode === m ? "bg-violet-500/30 text-ink" : "text-muted hover:text-ink"
              }`}
            >
              {m === "login" ? "Sign in" : "Create account"}
            </button>
          ))}
        </div>

        <form onSubmit={onSubmit} className="space-y-4">
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted">Email</span>
            <div className="flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-3 py-2 focus-within:border-violet-400/50">
              <Mail size={14} className="text-muted" />
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full bg-transparent text-sm outline-none placeholder:text-muted/60"
                placeholder="you@company.com"
              />
            </div>
          </label>

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted">Password</span>
            <div className="flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-3 py-2 focus-within:border-violet-400/50">
              <Lock size={14} className="text-muted" />
              <input
                type="password"
                required
                minLength={12}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full bg-transparent text-sm outline-none placeholder:text-muted/60"
                placeholder="At least 12 characters"
              />
            </div>
          </label>

          {error && (
            <p className="rounded-lg border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-xl bg-gradient-to-r from-violet-500 to-fuchsia-500 py-2.5 text-sm font-medium text-white shadow-[0_0_24px_-6px_rgb(168_85_247)] transition hover:brightness-110 disabled:opacity-60"
          >
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>
      </motion.div>
    </div>
  );
}