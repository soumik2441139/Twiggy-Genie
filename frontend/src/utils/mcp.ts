export type McpPayloadKind =
  | "url"
  | "gemini-web"
  | "gemini-cli"
  | "claude"
  | "chatgpt"
  | "token";

function isLocalHostname(url: string): boolean {
  try {
    const { hostname } = new URL(url);
    return (
      hostname === "localhost" ||
      hostname === "127.0.0.1" ||
      hostname === "::1" ||
      hostname === "[::1]"
    );
  } catch {
    return false;
  }
}

/**
 * Normalizes the commerce API base URL into a Streamable HTTP `/mcp` endpoint.
 * Ensures remote URLs always start with `https://` (required by Gemini DevMode,
 * Claude Web, and ChatGPT Web) while preserving `http://` for local development.
 */
export function buildMcpUrl(apiBaseUrl: string): string {
  const trimmed = apiBaseUrl.trim().replace(/\/+$/, "");
  if (!trimmed) {
    return "http://127.0.0.1:8000/mcp";
  }

  let normalized = trimmed;
  if (!/^https?:\/\//i.test(normalized)) {
    const isLocal = /^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?(\/|$)/i.test(
      normalized
    );
    normalized = `${isLocal ? "http" : "https"}://${normalized}`;
  } else if (
    normalized.toLowerCase().startsWith("http://") &&
    !isLocalHostname(normalized)
  ) {
    normalized = `https://${normalized.slice("http://".length)}`;
  }

  return normalized.endsWith("/mcp") ? normalized : `${normalized}/mcp`;
}

export function isHttpsMcpUrl(mcpUrl: string): boolean {
  return mcpUrl.startsWith("https://");
}

export function buildMcpPayload(
  kind: McpPayloadKind,
  mcpUrl: string,
  token?: string
): string {
  if (kind === "url" || kind === "gemini-web") {
    return mcpUrl;
  }
  if (!token) {
    throw new Error("A bearer token is required for this MCP client config.");
  }
  if (kind === "token") {
    return token;
  }
  if (kind === "claude") {
    return JSON.stringify(
      {
        mcpServers: {
          "twiggy-genie": {
            command: "npx",
            args: [
              "-y",
              "mcp-remote",
              mcpUrl,
              "--header",
              `Authorization: Bearer ${token}`,
            ],
          },
        },
      },
      null,
      2
    );
  }
  if (kind === "gemini-cli") {
    return JSON.stringify(
      {
        mcpServers: {
          "twiggy-genie": {
            httpUrl: mcpUrl,
            headers: {
              Authorization: `Bearer ${token}`,
            },
          },
        },
      },
      null,
      2
    );
  }
  return JSON.stringify(
    {
      name: "Twiggy Genie",
      url: mcpUrl,
      transport: "streamable-http",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    },
    null,
    2
  );
}
