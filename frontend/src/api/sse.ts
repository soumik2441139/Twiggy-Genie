/**
 * Genuine incremental Server-Sent Events (SSE) parser over Fetch ReadableStream.
 * Supports POST bodies, custom Authorization / Last-Event-ID headers, CRLF/LF delimiters,
 * multi-line data fields, comment heartbeats, split UTF-8 chunks, and AbortController.
 */

export interface SseFrame {
  event: string;
  id: string | null;
  data: string;
}

export interface SseParser {
  push(chunk: string): SseFrame[];
  flush(): SseFrame[];
}

export function createSseParser(): SseParser {
  let buffer = "";
  let eventName = "message";
  let eventId: string | null = null;
  let dataLines: string[] = [];

  function dispatch(out: SseFrame[]): void {
    if (dataLines.length === 0) {
      eventName = "message";
      return;
    }
    out.push({
      event: eventName || "message",
      id: eventId,
      data: dataLines.join("\n"),
    });
    eventName = "message";
    dataLines = [];
  }

  function processLine(rawLine: string, out: SseFrame[]): void {
    const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine;
    if (line === "") {
      dispatch(out);
      return;
    }
    if (line.startsWith(":")) {
      // Comment or heartbeat frame
      return;
    }
    const colonIdx = line.indexOf(":");
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    let value = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }

    if (field === "event") {
      eventName = value;
    } else if (field === "data") {
      dataLines.push(value);
    } else if (field === "id") {
      if (!value.includes("\0")) {
        eventId = value;
      }
    }
  }

  return {
    push(chunk: string): SseFrame[] {
      const out: SseFrame[] = [];
      buffer += chunk;
      let newlineIdx = buffer.indexOf("\n");
      while (newlineIdx !== -1) {
        const line = buffer.slice(0, newlineIdx);
        buffer = buffer.slice(newlineIdx + 1);
        processLine(line, out);
        newlineIdx = buffer.indexOf("\n");
      }
      return out;
    },
    flush(): SseFrame[] {
      const out: SseFrame[] = [];
      if (buffer.length > 0) {
        processLine(buffer, out);
        buffer = "";
      }
      dispatch(out);
      return out;
    },
  };
}

export interface StreamSseOptions {
  url: string;
  method?: "GET" | "POST";
  headers?: Record<string, string>;
  body?: unknown;
  signal?: AbortSignal;
  onFrame: (frame: SseFrame) => void;
}

export class SseHttpError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail || `Stream request failed (${status})`);
    this.name = "SseHttpError";
    this.status = status;
    this.detail = detail;
  }
}

export async function consumeSseStream(options: StreamSseOptions): Promise<void> {
  const headers: Record<string, string> = {
    Accept: "text/event-stream",
    ...(options.headers ?? {}),
  };
  let body: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  const response = await fetch(options.url, {
    method: options.method ?? "GET",
    headers,
    body,
    signal: options.signal,
  });

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const parsed = (await response.json()) as {
        detail?: string;
        message?: string;
      };
      detail = parsed.message || parsed.detail || detail;
    } catch {
      // Fall back to status text without exposing raw internals
    }
    throw new SseHttpError(response.status, detail);
  }

  if (!response.body) {
    throw new SseHttpError(502, "Streaming response body was unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = createSseParser();

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        const trailing = decoder.decode();
        if (trailing) {
          for (const frame of parser.push(trailing)) {
            options.onFrame(frame);
          }
        }
        for (const frame of parser.flush()) {
          options.onFrame(frame);
        }
        break;
      }
      const text = decoder.decode(value, { stream: true });
      for (const frame of parser.push(text)) {
        options.onFrame(frame);
      }
    }
  } finally {
    reader.releaseLock();
  }
}
