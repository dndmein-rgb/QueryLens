import { QueryResponseSchema, type QueryResponse } from "./schema";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export type AskInput = {
  question: string;
  sessionId?: string | null;
  databaseId?: string;
};

type TokenGetter = () => string | null;
type TokenRefresher = () => Promise<string | null>;

let getToken: TokenGetter = () => null;
let refreshToken: TokenRefresher = async () => null;

/** Wire auth into the API client once AuthProvider mounts. */
export function configureApiAuth(get: TokenGetter, refresh: TokenRefresher) {
  getToken = get;
  refreshToken = refresh;
}

async function errorDetail(res: Response): Promise<string> {
  const body: unknown = await res.json().catch(() => null);
  if (typeof body === "object" && body !== null && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    return typeof d === "string" ? d : JSON.stringify(d);
  }
  return res.statusText;
}

async function authFetch(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers,
      credentials: "include",
    });
  } catch (err) {
    if (init.signal?.aborted) throw err;
    throw new ApiError(0, "Cannot reach the QueryLens API. Is it running?");
  }

  if (res.status === 401 && retry) {
    const next = await refreshToken();
    if (next) return authFetch(path, init, false);
  }
  return res;
}

export async function ask(input: AskInput, signal?: AbortSignal): Promise<QueryResponse> {
  const res = await authFetch("/query", {
    method: "POST",
    body: JSON.stringify({
      question: input.question,
      database_id: input.databaseId ?? "sample",
      session_id: input.sessionId ?? null,
    }),
    signal,
  });

  if (!res.ok) throw new ApiError(res.status, await errorDetail(res));

  const parsed = QueryResponseSchema.safeParse(await res.json());
  if (!parsed.success) {
    throw new ApiError(502, "The API response did not match the expected contract.");
  }
  return parsed.data;
}

export async function rerunSql(sql: string, databaseId = "sample"): Promise<QueryResponse> {
  const res = await authFetch("/rerun", {
    method: "POST",
    body: JSON.stringify({ sql, database_id: databaseId }),
  });
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res));

  const parsed = QueryResponseSchema.safeParse(await res.json());
  if (!parsed.success) throw new ApiError(502, "Unexpected response shape.");
  return parsed.data;
}

export async function exportCsv(sql: string, databaseId = "sample"): Promise<Blob> {
  const res = await authFetch("/export.csv", {
    method: "POST",
    body: JSON.stringify({ sql, database_id: databaseId }),
  });
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res));
  return res.blob();
}

export type DatabaseInfo = {
  id: string;
  display_name: string;
  host: string;
  port: number;
  dbname: string;
  username: string;
  sslmode: string;
  builtin: boolean;
};

export async function listDatabases(): Promise<DatabaseInfo[]> {
  const res = await authFetch("/databases");
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res));
  return res.json();
}

export type RegisterDatabaseInput = {
  id: string;
  display_name: string;
  host: string;
  port: number;
  dbname: string;
  username: string;
  password: string;
  sslmode?: string;
};

export async function registerDatabase(input: RegisterDatabaseInput): Promise<DatabaseInfo> {
  const res = await authFetch("/databases", {
    method: "POST",
    body: JSON.stringify({ sslmode: "prefer", ...input }),
  });
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res));
  return res.json();
}

export async function deleteDatabase(id: string): Promise<void> {
  const res = await authFetch(`/databases/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res));
}