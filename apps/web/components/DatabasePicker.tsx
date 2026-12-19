"use client";

import { useState } from "react";
import { Database, Plus, Trash2, X } from "lucide-react";
import {
  deleteDatabase,
  listDatabases,
  registerDatabase,
  type DatabaseInfo,
} from "@/lib/api";

type Props = {
  value: string;
  onChange: (id: string) => void;
};

const EMPTY_FORM = {
  id: "",
  display_name: "",
  host: "localhost",
  port: 5432,
  dbname: "",
  username: "",
  password: "",
  sslmode: "require",
};

export function DatabasePicker({ value, onChange }: Props) {
  const [items, setItems] = useState<DatabaseInfo[]>([]);
  const [open, setOpen] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);

  async function reload() {
    setLoading(true);
    setError(null);
    try {
      const list = await listDatabases();
      setItems(list);
      if (!list.some((d) => d.id === value) && list[0]) onChange(list[0].id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load databases");
    } finally {
      setLoading(false);
    }
  }

  async function openMenu() {
    setOpen(true);
    await reload();
  }

  async function onCreate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      // Trim identifiers and host. The password is sent as typed, since
      // a password may legitimately contain spaces.
      const created = await registerDatabase({
        ...form,
        id: form.id.trim(),
        display_name: form.display_name.trim(),
        host: form.host.trim(),
        dbname: form.dbname.trim(),
        username: form.username.trim(),
      });
      setShowForm(false);
      setForm(EMPTY_FORM);
      await reload();
      onChange(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not register database");
    }
  }

  async function onDelete(id: string) {
    setError(null);
    try {
      await deleteDatabase(id);
      const list = await listDatabases();
      setItems(list);
      if (value === id) onChange(list[0]?.id ?? "sample");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete database");
    }
  }

  const current = items.find((d) => d.id === value);

  const fields = [
    ["id", "Id (slug)", "neon"],
    ["display_name", "Display name", "Neon"],
    ["host", "Host", "ep-xxx.region.aws.neon.tech"],
    ["port", "Port", "5432"],
    ["dbname", "Database name", "neondb"],
    ["username", "Username", "neondb_owner"],
    ["password", "Password", "••••••••"],
    ["sslmode", "SSL mode (require for Neon)", "require"],
  ] as const;

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => void openMenu()}
        className="inline-flex items-center gap-1.5 rounded-full border border-cyan-400/30 bg-cyan-400/10 px-3 py-1 text-xs text-cyan-200 transition hover:border-cyan-300/60"
      >
        <Database size={12} />
        {current?.display_name ?? value}
      </button>

      {open && (
        <div className="absolute right-0 z-30 mt-2 w-72 rounded-xl border border-white/10 bg-zinc-950/95 p-2 shadow-xl backdrop-blur-xl">
          <div className="mb-1 flex items-center justify-between px-2 py-1">
            <span className="text-xs text-muted">{loading ? "Loading…" : "Databases"}</span>
            <button type="button" onClick={() => setOpen(false)} className="text-muted hover:text-ink">
              <X size={14} />
            </button>
          </div>

          <ul className="max-h-48 space-y-0.5 overflow-auto">
            {items.map((db) => (
              <li key={db.id} className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    onChange(db.id);
                    setOpen(false);
                  }}
                  className={`flex-1 rounded-lg px-2 py-1.5 text-left text-xs transition ${
                    db.id === value
                      ? "bg-violet-500/20 text-ink"
                      : "text-muted hover:bg-white/5 hover:text-ink"
                  }`}
                >
                  <div className="font-medium">{db.display_name}</div>
                  <div className="text-[10px] opacity-70">
                    {db.builtin ? "Built-in" : `${db.host}:${db.port}/${db.dbname}`}
                  </div>
                </button>
                {!db.builtin && (
                  <button
                    type="button"
                    onClick={() => void onDelete(db.id)}
                    className="rounded p-1 text-muted hover:text-rose-300"
                    title="Remove"
                  >
                    <Trash2 size={12} />
                  </button>
                )}
              </li>
            ))}
          </ul>

          <button
            type="button"
            onClick={() => setShowForm(true)}
            className="mt-2 flex w-full items-center justify-center gap-1 rounded-lg border border-dashed border-white/15 px-2 py-1.5 text-xs text-muted hover:border-violet-400/40 hover:text-ink"
          >
            <Plus size={12} />
            Register database
          </button>

          {error && <p className="mt-2 px-1 text-[11px] text-rose-300">{error}</p>}
        </div>
      )}

      {showForm && (
        <div className="fixed inset-0 z-40 grid place-items-center bg-black/60 p-4 backdrop-blur-sm">
          <form
            onSubmit={(e) => void onCreate(e)}
            className="w-full max-w-md space-y-3 rounded-2xl border border-white/10 bg-zinc-950 p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-medium">Register a database</h2>
              <button type="button" onClick={() => setShowForm(false)} className="text-muted hover:text-ink">
                <X size={16} />
              </button>
            </div>

            {fields.map(([key, label, ph]) => (
              <label key={key} className="block space-y-1 text-xs">
                <span className="text-muted">{label}</span>
                <input
                  required={key !== "sslmode"}
                  type={key === "password" ? "password" : key === "port" ? "number" : "text"}
                  value={String(form[key])}
                  placeholder={ph}
                  onChange={(e) =>
                    setForm((f) => ({
                      ...f,
                      [key]: key === "port" ? Number(e.target.value) : e.target.value,
                    }))
                  }
                  className="w-full rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-sm outline-none focus:border-violet-400/50"
                />
              </label>
            ))}

            {error && <p className="text-xs text-rose-300">{error}</p>}

            <button
              type="submit"
              className="w-full rounded-xl bg-gradient-to-r from-violet-500 to-fuchsia-500 py-2 text-sm font-medium"
            >
              Save connection
            </button>
          </form>
        </div>
      )}
    </div>
  );
}