"use client";

import { Download, Loader2 } from "lucide-react";
import { useState } from "react";
import { ApiError, exportCsv } from "@/lib/api";

export function ExportButton({ sql }: { sql: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function download() {
    setBusy(true);
    setError(null);
    try {
      const blob = await exportCsv(sql);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "export.csv";
      link.click();
      // Revoke after the click has started the download.
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Export failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex items-center gap-3">
      <button
        type="button"
        onClick={download}
        disabled={busy}
        className="inline-flex items-center gap-1.5 rounded-full border border-white/10 px-3 py-1 text-xs text-muted transition hover:border-cyan-400/50 hover:text-ink disabled:opacity-40"
      >
        {busy ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />}
        Export CSV
      </button>
      {error && <span className="text-xs text-rose-300">{error}</span>}
    </div>
  );
}