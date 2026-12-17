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

async function errorDetail(res: Response): Promise<string> {
  const body: unknown = await res.json().catch(() => null);
  return typeof body === "object" && body !== null && "detail" in body
    ? String(body.detail)
    : res.statusText;
}

/**
 * Send one message to the API and return a validated response.
 *
 * Throws `ApiError` for transport failures and non-2xx responses. A rejected
 * or failed query is NOT thrown: it arrives as a 200 with `error_category` set,
 * and the UI renders it as an answer.
 */
export async function ask(input: AskInput, signal?: AbortSignal): Promise<QueryResponse> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/query`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: input.question,
        database_id: input.databaseId ?? "sample",
        session_id: input.sessionId ?? null,
      }),
      signal,
    });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new ApiError(0, "Cannot reach the QueryLens API. Is it running?");
  }

  if (!res.ok) {
    throw new ApiError(res.status, await errorDetail(res));
  }

  const parsed = QueryResponseSchema.safeParse(await res.json());
  if (!parsed.success) {
    // The server changed shape. Fail loudly instead of rendering undefined fields.
    throw new ApiError(502, "The API response did not match the expected contract.");
  }
  return parsed.data;
}

/**
 * Download the result of a validated SQL query as CSV.
 * The server applies the same validator and row limit as /query.
 */
export async function exportCsv(sql: string, databaseId = "sample"): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/export.csv`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sql, database_id: databaseId }),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the QueryLens API. Is it running?");
  }

  if (!res.ok) {
    throw new ApiError(res.status, await errorDetail(res));
  }
  return res.blob();
}