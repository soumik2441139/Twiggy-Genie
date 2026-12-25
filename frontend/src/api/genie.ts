import type {
  AgentReply,
  ChatTurnRequest,
  GenieContextResponse,
  LiveInteractionCredentials,
  VoiceTurnRequest,
} from "../types/contracts";
import { GENIE_API_URL, requestJson } from "./client";
import { consumeSseStream, type SseFrame } from "./sse";

export const genieApi = {
  getContext(token: string, signal?: AbortSignal): Promise<GenieContextResponse> {
    return requestJson<GenieContextResponse>(`${GENIE_API_URL}/api/genie/context`, {
      token,
      signal,
    });
  },

  resetSession(token: string): Promise<{ status: string }> {
    return requestJson<{ status: string }>(`${GENIE_API_URL}/api/genie/session/reset`, {
      method: "POST",
      token,
    });
  },

  createVoiceSession(token: string): Promise<LiveInteractionCredentials> {
    return requestJson<LiveInteractionCredentials>(
      `${GENIE_API_URL}/api/genie/voice/session`,
      { method: "POST", token }
    );
  },

  sendVoiceTurn(token: string, body: VoiceTurnRequest): Promise<AgentReply> {
    return requestJson<AgentReply>(`${GENIE_API_URL}/api/genie/voice/turn`, {
      method: "POST",
      token,
      body,
    });
  },

  streamChat(options: {
    token: string;
    body: ChatTurnRequest;
    signal?: AbortSignal;
    onFrame: (frame: SseFrame) => void;
  }): Promise<void> {
    return consumeSseStream({
      url: `${GENIE_API_URL}/api/genie/chat/stream`,
      method: "POST",
      headers: { Authorization: `Bearer ${options.token}` },
      body: options.body,
      signal: options.signal,
      onFrame: options.onFrame,
    });
  },

  streamOrderEvents(options: {
    token: string;
    orderId: string;
    after?: number;
    lastEventId?: string | null;
    signal?: AbortSignal;
    onFrame: (frame: SseFrame) => void;
  }): Promise<void> {
    const after = Math.max(0, options.after ?? 0);
    const headers: Record<string, string> = {
      Authorization: `Bearer ${options.token}`,
    };
    if (options.lastEventId) {
      headers["Last-Event-ID"] = options.lastEventId;
    }
    return consumeSseStream({
      url: `${GENIE_API_URL}/api/genie/orders/${options.orderId}/stream?after=${after}`,
      method: "GET",
      headers,
      signal: options.signal,
      onFrame: options.onFrame,
    });
  },
};
