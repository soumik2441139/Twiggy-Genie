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

export interface LiveTranscriptUpdate {
  transcriptId: string;
  role: "user" | "assistant";
  text: string;
  isDelta: boolean;
}

export interface VoiceClientCallbacks {
  onStatus: (status: VoiceClientStatus) => void;
  onLiveTranscript: (update: LiveTranscriptUpdate) => void;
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
  let toolInFlight = false;
  let turnLockTimer: number | null = null;
  const handledCalls = new Set<string>();
  const pendingCalls: Array<{ callId: string; utterance: string }> = [];
  // Track assistant transcript IDs that started prematurely while the user was still
  // holding Hold-to-Speak so we suppress their audio and text completely.
  const suppressedAssistantTranscripts = new Set<string>();
  // Gemini Live sends `source` ("user" | "model") on `output.transcript.start`;
  // subsequent `.delta` and `.stop` events reference it via `transcript_id`.
  const transcriptRoles = new Map<string, "user" | "assistant">();

  const clearTurnLockTimer = () => {
    if (turnLockTimer !== null) {
      window.clearTimeout(turnLockTimer);
      turnLockTimer = null;
    }
  };

  // Failsafe so the Hold-to-Speak button can never stay locked if no speech was detected
  // or if a server-side completion event is missed.
  const scheduleUnlockFallback = (delayMs: number) => {
    clearTurnLockTimer();
    turnLockTimer = window.setTimeout(() => {
      turnLockTimer = null;
      if (!closed && !pttActive) {
        callbacks.onStatus("ready");
      }
    }, delayMs);
  };

  const ensureAudioPlayable = () => {
    audioElement.muted = false;
    if (audioElement.paused) {
      void audioElement.play().catch(() => {});
    }
  };

  const dispatchToolCall = async (callId: string, utterance: string) => {
    if (closed) return;
    toolInFlight = true;
    clearTurnLockTimer();
    try {
      if (!utterance) {
        if (!pttActive) {
          ensureAudioPlayable();
          callbacks.onStatus("speaking");
          scheduleUnlockFallback(8_000);
        }
        await session.send({
          event_type: "function_result",
          call_id: callId,
          name: "run_genie_turn",
          is_error: false,
          result: {
            spoken_reply: "I didn't catch that. Please hold to speak again.",
          },
        });
        return;
      }

      callbacks.onError("");
      if (!pttActive) {
        callbacks.onStatus("processing");
      }
      const safeCallSuffix = callId.replace(/[^a-zA-Z0-9_-]/g, "").slice(-40);
      const utteranceId = `utt_${safeCallSuffix || Date.now()}`;
      try {
        const spokenReply = await callbacks.onDelegateUtterance(
          utterance,
          utteranceId
        );
        if (closed) return;
        if (!pttActive) {
          ensureAudioPlayable();
          callbacks.onStatus("speaking");
          // Keep mic locked until assistant finishes (or 25s failsafe).
          scheduleUnlockFallback(25_000);
        }
        await session.send({
          event_type: "function_result",
          call_id: callId,
          name: "run_genie_turn",
          is_error: false,
          result: { spoken_reply: spokenReply },
        });
      } catch (err) {
        if (closed) return;
        const msg =
          err instanceof Error
            ? err.message
            : "Genie could not complete that voice request.";
        callbacks.onError(msg);
        if (!pttActive) {
          ensureAudioPlayable();
          callbacks.onStatus("speaking");
          scheduleUnlockFallback(12_000);
        }
        await session.send({
          event_type: "function_result",
          call_id: callId,
          name: "run_genie_turn",
          is_error: true,
          result: { spoken_reply: msg },
        });
      }
    } finally {
      toolInFlight = false;
    }
  };

  const setPushToTalkActive = (active: boolean) => {
    if (closed) return;
    if (active === pttActive) return;
    pttActive = active;
    if (active) {
      clearTurnLockTimer();
      // Strictly mute agent playback while user is holding the mic; never pause WebRTC.
      audioElement.muted = true;
    } else {
      // Once the user releases the button, stop suppressing assistant transcripts so
      // everything Genie speaks out loud also appears in the chat thread.
      suppressedAssistantTranscripts.clear();
      ensureAudioPlayable();
    }
    for (const track of mediaStream.getAudioTracks()) {
      track.enabled = active;
    }
    if (typeof transport.setAudioEnabled === "function") {
      transport.setAudioEnabled(active);
    }
    if (active) {
      callbacks.onStatus("recording");
    } else {
      // Lock mic as "processing" right after release until Genie finishes replying
      // (with a 6s failsafe if the user released without speaking).
      callbacks.onStatus("processing");
      scheduleUnlockFallback(6_000);
      if (pendingCalls.length > 0) {
        const batch = pendingCalls.splice(0, pendingCalls.length);
        // Acknowledge any superseded earlier tool calls from mid-speech pauses so
        // Gemini Live never stalls waiting for an unanswered call_id.
        for (let i = 0; i < batch.length - 1; i++) {
          void session
            .send({
              event_type: "function_result",
              call_id: batch[i].callId,
              name: "run_genie_turn",
              is_error: false,
              result: { spoken_reply: "" },
            })
            .catch(() => {});
        }
        const latest = batch[batch.length - 1];
        // Combine distinct speech fragments captured during the single hold.
        const combinedUtterance = batch
          .map((item) => item.utterance.trim())
          .filter(Boolean)
          .reduce<string[]>((acc, frag) => {
            if (acc.length === 0 || !frag.toLowerCase().includes(acc[acc.length - 1].toLowerCase())) {
              acc.push(frag);
            } else {
              acc[acc.length - 1] = frag;
            }
            return acc;
          }, [])
          .join(" ")
          .trim();
        void dispatchToolCall(latest.callId, combinedUtterance || latest.utterance);
      }
    }
  };

  const interruptPlayback = () => {
    if (closed) return;
    if (pttActive) {
      // User is actively holding the mic — keep muted and stay in "recording".
      audioElement.muted = true;
      return;
    }
    clearTurnLockTimer();
    // Mute rather than audioElement.pause() — pausing a live WebRTC MediaStream
    // silences all subsequent turns permanently.
    audioElement.muted = true;
    callbacks.onStatus("ready");
  };

  const close = async () => {
    if (closed) return;
    closed = true;
    clearTurnLockTimer();
    pttActive = false;
    for (const track of mediaStream.getAudioTracks()) {
      track.enabled = false;
    }
    if (typeof transport.setAudioEnabled === "function") {
      transport.setAudioEnabled(false);
    }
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

  // Outer loop ensures interaction.requires_reconnection cleanly switches
  // to the newly reconnected session.receive() iterator instead of stalling.
  void (async () => {
    try {
      while (!closed) {
        let reconnecting = false;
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
            reconnecting = true;
            break;
          }

          if (eventType === "interaction.status_update") {
            const liveStatus = String(event.status ?? "").toLowerCase();
            if (
              liveStatus === "idle" &&
              !pttActive &&
              !toolInFlight &&
              pendingCalls.length === 0
            ) {
              scheduleUnlockFallback(450);
            }
            continue;
          }

          if (eventType === "output.interrupted") {
            interruptPlayback();
            continue;
          }

          if (eventType === "output.transcript.start") {
            const tid = String(event.transcript_id ?? "");
            if (tid) {
              const rawSource = String(
                event.source ?? event.speaker ?? event.role ?? ""
              ).toLowerCase();
              const isUserSpeech =
                rawSource === "user" ||
                rawSource === "input" ||
                rawSource === "human" ||
                rawSource.includes("user");
              const startRole = isUserSpeech ? "user" : "assistant";
              transcriptRoles.set(tid, startRole);
              if (startRole === "assistant" && pttActive) {
                // Server VAD fired while user is still holding Hold-to-Speak:
                // keep audio muted and suppress this premature assistant turn.
                audioElement.muted = true;
                suppressedAssistantTranscripts.add(tid);
              }
            }
            continue;
          }

          if (
            eventType === "output.transcript.delta" ||
            eventType === "output.transcript.stop"
          ) {
            const tid = String(event.transcript_id ?? "");
            const rawSource = String(
              event.source ?? event.speaker ?? event.role ?? ""
            ).toLowerCase();
            let role: "user" | "assistant";
            if (rawSource) {
              const isUserSpeech =
                rawSource === "user" ||
                rawSource === "input" ||
                rawSource === "human" ||
                rawSource.includes("user");
              role = isUserSpeech ? "user" : "assistant";
              if (tid) transcriptRoles.set(tid, role);
            } else if (tid && transcriptRoles.has(tid)) {
              role = transcriptRoles.get(tid)!;
            } else {
              role = pttActive ? "user" : "assistant";
            }

            // HARD GUARD: While the user is holding Hold-to-Speak, NEVER let the
            // agent interrupt, unmute, or lock the mic button.
            if (role === "assistant" && (pttActive || (tid && suppressedAssistantTranscripts.has(tid)))) {
              if (pttActive) {
                audioElement.muted = true;
                if (tid) suppressedAssistantTranscripts.add(tid);
              }
              if (eventType === "output.transcript.stop" && tid) {
                suppressedAssistantTranscripts.delete(tid);
              }
              continue;
            }

            const rawText =
              typeof event.delta === "string"
                ? event.delta
                : typeof event.text === "string"
                  ? event.text
                  : "";
            if (role === "assistant" && eventType === "output.transcript.delta") {
              ensureAudioPlayable();
              callbacks.onStatus("speaking");
              scheduleUnlockFallback(20_000);
            }
            if (rawText) {
              const transcriptId =
                tid || `${role === "user" ? "u" : "m"}_${Date.now()}`;
              callbacks.onLiveTranscript({
                transcriptId,
                role,
                text: rawText,
                isDelta: eventType === "output.transcript.delta",
              });
            }
            if (
              role === "assistant" &&
              eventType === "output.transcript.stop" &&
              !pttActive &&
              !toolInFlight
            ) {
              // Brief 450ms tail lets the final WebRTC audio frame finish before re-enabling mic.
              scheduleUnlockFallback(450);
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
            if (pttActive) {
              // User is still holding Hold to Speak — wait until release before replying.
              pendingCalls.push({ callId, utterance });
              continue;
            }
            await dispatchToolCall(callId, utterance);
          }
        }
        if (!reconnecting) {
          break;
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
