/**
 * Lazy-loaded Gemini Live (v1beta) WebRTC Push-to-Talk client.
 *
 * Uses official @google/genai (>=3.12.0) InteractionWebRTCTransport with server-minted
 * ephemeral auth_token. Microphone starts muted and is enabled ONLY while push-to-talk
 * is intentionally active. All commerce operations are delegated to POST /api/genie/voice/turn;
 * voice can NEVER authorize checkout.
 */

import type { LiveInteractionCredentials } from "../types/contracts";

export type VoiceClientStatus =
  | "idle"
  | "connecting"
  | "ready"
  | "recording"
  | "processing"
  | "speaking"
  | "error";

export interface VoiceClientCallbacks {
  onStatus: (status: VoiceClientStatus) => void;
  onTranscript: (text: string) => void;
  onAgentTranscript: (text: string) => void;
  onError: (message: string) => void;
  onDelegateUtterance: (
    utterance: string,
    utteranceId: string
  ) => Promise<string>;
}

export interface ActiveVoiceClient {
  setPushToTalkActive: (active: boolean) => void;
  interruptPlayback: () => void;
  close: () => Promise<void>;
}

export async function connectGeminiLivePtt(
  credsPromise: Promise<LiveInteractionCredentials> | LiveInteractionCredentials,
  audioElement: HTMLAudioElement,
  callbacks: VoiceClientCallbacks
): Promise<ActiveVoiceClient> {
  callbacks.onStatus("connecting");

  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("Microphone capture is not supported in this browser.");
  }

  // Run server token minting, @google/genai bundle download, and microphone
  // capture in parallel to cut connection latency.
  const micPromise = navigator.mediaDevices
    .getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    })
    .catch(() => {
      throw new Error(
        "Microphone permission was denied. You can continue ordering by text."
      );
    });

  let mediaStream: MediaStream;
  let creds: LiveInteractionCredentials;
  let genaiMod: typeof import("@google/genai");
  try {
    [creds, genaiMod, mediaStream] = await Promise.all([
      Promise.resolve(credsPromise),
      import("@google/genai"),
      micPromise,
    ]);
  } catch (err) {
    // If mic resolved before another promise rejected, release mic tracks cleanly.
    void micPromise
      .then((s) => s.getTracks().forEach((t) => t.stop()))
      .catch(() => {});
    throw err;
  }

  // Start strictly muted — push-to-talk must be intentionally activated.
  for (const track of mediaStream.getAudioTracks()) {
    track.enabled = false;
  }

  const { GoogleGenAI, InteractionWebRTCTransport } = genaiMod;

  const clientAi = new GoogleGenAI({
    apiKey: creds.auth_token,
    apiVersion: "v1beta",
  });
  const transport = new InteractionWebRTCTransport({
    mediaStream,
    audioElement,
  });

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  let session: any = await (clientAi.interactions as any).connect(
    creds.interaction_id,
    { transport, api_version: "v1beta" },
    { timeout_ms: 30_000 }
  );

  let closed = false;
  let pttActive = false;
  const handledCalls = new Set<string>();

  const setPushToTalkActive = (active: boolean) => {
    if (closed) return;
    pttActive = active;
    for (const track of mediaStream.getAudioTracks()) {
      track.enabled = active;
    }
    if (typeof transport.setAudioEnabled === "function") {
      transport.setAudioEnabled(active);
    }
    callbacks.onStatus(active ? "recording" : "ready");
  };

  const interruptPlayback = () => {
    if (closed) return;
    audioElement.pause();
    callbacks.onStatus("ready");
  };

  const close = async () => {
    if (closed) return;
    closed = true;
    setPushToTalkActive(false);
    try {
      await session?.complete?.();
    } catch {
      // Ignore disconnect errors during teardown
    }
    for (const track of mediaStream.getTracks()) {
      track.stop();
    }
    callbacks.onStatus("idle");
  };

  callbacks.onStatus("ready");

  // Background event loop consuming verified Live Interactions DataChannel events.
  void (async () => {
    try {
      for await (const raw of session.receive()) {
        if (closed) break;
        const event = raw as Record<string, unknown>;
        const eventType = String(event.event_type ?? "");

        if (eventType === "interaction.requires_reconnection") {
          session.detach?.();
          session = await (clientAi.interactions as unknown as {
            connect: (
              id: string,
              opts: unknown,
              cfg: unknown
            ) => Promise<unknown>;
          }).connect(
            creds.interaction_id,
            { transport, api_version: "v1beta" },
            { timeout_ms: 30_000 }
          );
          continue;
        }

        if (eventType === "output.interrupted") {
          interruptPlayback();
          continue;
        }

        if (
          eventType === "output.transcript.stop" &&
          typeof event.text === "string" &&
          event.text.trim()
        ) {
          if (event.source === "user") {
            callbacks.onTranscript(event.text);
          } else {
            callbacks.onAgentTranscript(event.text);
          }
          continue;
        }

        if (
          eventType === "function_call" &&
          event.name === "run_genie_turn"
        ) {
          const callId = String(event.call_id ?? `fc_${Date.now()}`);
          if (handledCalls.has(callId)) continue;
          handledCalls.add(callId);

          const args = (event.arguments ?? {}) as Record<string, unknown>;
          const utterance = String(args.utterance ?? "").trim();
          if (!utterance) {
            await session.send({
              event_type: "function_result",
              call_id: callId,
              name: "run_genie_turn",
              is_error: false,
              result: { spoken_reply: "I didn't catch that. Please hold to speak again." },
            });
            continue;
          }

          callbacks.onTranscript(utterance);
          callbacks.onError("");
          callbacks.onStatus("processing");
          const safeCallSuffix = callId.replace(/[^a-zA-Z0-9_-]/g, "").slice(-40);
          const utteranceId = `utt_${safeCallSuffix || Date.now()}`;
          try {
            const spokenReply = await callbacks.onDelegateUtterance(
              utterance,
              utteranceId
            );
            callbacks.onAgentTranscript(spokenReply);
            callbacks.onStatus("speaking");
            await session.send({
              event_type: "function_result",
              call_id: callId,
              name: "run_genie_turn",
              is_error: false,
              result: { spoken_reply: spokenReply },
            });
          } catch (err) {
            const msg =
              err instanceof Error
                ? err.message
                : "Genie could not complete that voice request.";
            callbacks.onError(msg);
            await session.send({
              event_type: "function_result",
              call_id: callId,
              name: "run_genie_turn",
              is_error: true,
              result: { spoken_reply: msg },
            });
          } finally {
            if (!closed && !pttActive) {
              callbacks.onStatus("ready");
            }
          }
        }
      }
    } catch (err) {
      if (!closed) {
        callbacks.onError(
          err instanceof Error
            ? err.message
            : "Voice connection closed unexpectedly. Continue by text."
        );
        callbacks.onStatus("error");
      }
    }
  })();

  return { setPushToTalkActive, interruptPlayback, close };
}
