import type { Problem } from "../types/contracts";

export const COMMERCE_API_URL = (
  import.meta.env.VITE_COMMERCE_API_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export const GENIE_API_URL = (
  import.meta.env.VITE_GENIE_API_URL || "http://127.0.0.1:8010"
).replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryable: boolean;

  constructor(status: number, code: string, message: string, retryable = false) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryable = retryable;
  }
}

export async function parseErrorResponse(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as Partial<Problem> & { detail?: unknown };
    let detailMsg: string | undefined;
    if (typeof body.detail === "string") {
      detailMsg = body.detail;
    } else if (Array.isArray(body.detail)) {
      detailMsg = body.detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : String(item)
        )
        .filter(Boolean)
        .join("; ");
    } else if (body.detail && typeof body.detail === "object") {
      detailMsg = JSON.stringify(body.detail);
    }
    return new ApiError(
      res.status,
      body.code || (res.status === 401 ? "UNAUTHORIZED" : "REQUEST_FAILED"),
      body.message || detailMsg || `Request failed (${res.status})`,
      Boolean(body.retryable)
    );
  } catch {
    return new ApiError(
      res.status,
      res.status === 401 ? "UNAUTHORIZED" : "REQUEST_FAILED",
      `Request failed (${res.status})`,
      res.status >= 500
    );
  }
}

export async function requestJson<T>(
  url: string,
  options: {
    method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    token?: string | null;
    body?: unknown;
    signal?: AbortSignal;
  } = {}
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (options.token) {
    headers.Authorization = `Bearer ${options.token}`;
  }
  let serialized: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    serialized = JSON.stringify(options.body);
  }

  const res = await fetch(url, {
    method: options.method ?? "GET",
    headers,
    body: serialized,
    signal: options.signal,
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}
