import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Mic,
  MicOff,
  PhoneOff,
  ShieldCheck,
  VolumeX,
} from "lucide-react";
import { genieApi } from "../api/genie";
import { useAuth } from "../state/auth";
import { useWorkspace } from "../state/workspace";
import type { ActiveVoiceClient, VoiceClientStatus } from "../voice/geminiLive";
import type { LiveInteractionCredentials } from "../types/contracts";

const PREWARM_TTL_MS = 20 * 60 * 1000; // 20 min (tokens last 30 min)

export function VoiceDock() {
  const { getAccessToken, refreshSession } = useAuth();
  const {
    kitchensOpen,
    voiceAvailable,
    submitVoiceUtterance,
    upsertVoiceTranscript,
    isStreaming,
  } = useWorkspace();

  const [status, setStatus] = useState<VoiceClientStatus>("idle");
  const [error, setError] = useState<string | null>(null);

  const clientRef = useRef<ActiveVoiceClient | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const pttHeldRef = useRef(false);
  const prewarmedRef = useRef<{
    promise: Promise<LiveInteractionCredentials>;
    createdAt: number;
  } | null>(null);

  const triggerPrewarm = () => {
    const token = getAccessToken();
    if (!token || !voiceAvailable) return;
    if (
      prewarmedRef.current &&
      Date.now() - prewarmedRef.current.createdAt < PREWARM_TTL_MS
    ) {
      return;
    }
    const p = genieApi.createVoiceSession(token).catch((err) => {
      prewarmedRef.current = null;
      throw err;
    });
    prewarmedRef.current = { promise: p, createdAt: Date.now() };
    void p.catch(() => {});
  };

  useEffect(() => {
    if (!voiceAvailable && clientRef.current) {
      void clientRef.current.close();
      clientRef.current = null;
      setStatus("idle");
    }
  }, [voiceAvailable]);

  useEffect(() => {
    // Warm-prefetch both the @google/genai bundle and the ephemeral voice session
    // token in the background after login so clicking Enable Voice connects in ~1s.
    if (!voiceAvailable) return;
    const timer = window.setTimeout(() => {
      void import("../voice/geminiLive").catch(() => {});
      void import("@google/genai").catch(() => {});
      triggerPrewarm();
    }, 1200);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voiceAvailable]);

  useEffect(() => {
    const onBlur = () => {
      clientRef.current?.setPushToTalkActive(false);
    };
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("blur", onBlur);
      void clientRef.current?.close();
      clientRef.current = null;
    };
  }, []);

  if (!voiceAvailable) {
    return (
      <div className="border-t border-[#DFC0B7]/65 bg-[#F7F3ED] px-3.5 py-1.5 text-[11px] text-[#58423B] sm:px-6">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5">
            <MicOff className="h-3.5 w-3.5" aria-hidden="true" />
            {!kitchensOpen
              ? "Voice ordering resumes at 10:00 AM IST (kitchens are closed 2:00 AM–10:00 AM IST)."
              : "Push-to-talk voice is currently disabled."}
          </span>
          <span className="hidden text-[10px] sm:inline">
            {!kitchensOpen
              ? "Order tracking & profile remain active."
              : "Text ordering is fully active."}
          </span>
        </div>
      </div>
    );
  }

  async function startSession() {
    setError(null);
    setStatus("connecting");
    try {
      const token = getAccessToken() ?? (await refreshSession());
      if (!token) {
        throw new Error("Please sign in again to start voice ordering.");
      }
      if (!audioRef.current) {
        throw new Error("Audio playback element is unavailable.");
      }
      const cached = prewarmedRef.current;
      let credsPromise: Promise<LiveInteractionCredentials>;
      if (cached && Date.now() - cached.createdAt < PREWARM_TTL_MS) {
        credsPromise = cached.promise;
        prewarmedRef.current = null;
      } else {
        credsPromise = genieApi.createVoiceSession(token);
      }
      const { connectGeminiLivePtt } = await import("../voice/geminiLive");
      const client = await connectGeminiLivePtt(
        credsPromise,
        audioRef.current,
        {
          onStatus: setStatus,
          onLiveTranscript: ({ transcriptId, role, text, isDelta }) => {
            upsertVoiceTranscript(transcriptId, role, text, isDelta);
          },
          onError: (msg) => setError(msg || null),
          onDelegateUtterance: async (utterance, utteranceId) => {
            const creds = await credsPromise;
            const reply = await submitVoiceUtterance(
              creds.voice_session_id,
              utterance,
              utteranceId
            );
            if (reply.pending_confirmation_id) {
              return `${reply.text} Please tap the Confirm button on your screen to place the order.`;
            }
            return reply.text || "Done.";
          },
        }
      );
      clientRef.current = client;
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to start voice session. You can continue by text."
      );
      setStatus("error");
    }
  }

  async function endSession() {
    await clientRef.current?.close();
    clientRef.current = null;
    setError(null);
    setStatus("idle");
    // Re-warm a fresh token quietly so the next voice session connects fast too.
    window.setTimeout(() => triggerPrewarm(), 1500);
  }

  const isConnected =
    status === "ready" ||
    status === "recording" ||
    status === "processing" ||
    status === "speaking";
  const micLocked = status === "processing" || status === "speaking";

  return (
    <div className="border-t border-[#DFC0B7]/65 bg-[#F7F3ED] px-3.5 py-2 sm:px-6">
      <audio ref={audioRef} autoPlay className="hidden" />
      <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          {!isConnected ? (
            <button
              type="button"
              disabled={status === "connecting" || isStreaming}
              onClick={() => void startSession()}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-white px-3.5 py-1.5 text-xs font-medium text-[#1C1C18] hover:bg-[#F1EDE7] disabled:opacity-50"
            >
              <Mic className="h-3.5 w-3.5 text-[#972B07]" aria-hidden="true" />
              {status === "connecting"
                ? "Connecting voice…"
                : "Enable Push-to-Talk Voice"}
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={micLocked}
                onPointerDown={(e) => {
                  if (micLocked) return;
                  pttHeldRef.current = true;
                  e.currentTarget.setPointerCapture?.(e.pointerId);
                  clientRef.current?.setPushToTalkActive(true);
                }}
                onPointerUp={() => {
                  if (pttHeldRef.current || status === "recording") {
                    pttHeldRef.current = false;
                    clientRef.current?.setPushToTalkActive(false);
                  }
                }}
                onPointerCancel={() => {
                  if (pttHeldRef.current || status === "recording") {
                    pttHeldRef.current = false;
                    clientRef.current?.setPushToTalkActive(false);
                  }
                }}
                onKeyDown={(e) => {
                  if (micLocked) return;
                  if (e.key === " " || e.key === "Enter") {
                    e.preventDefault();
                    const next = status !== "recording";
                    pttHeldRef.current = next;
                    clientRef.current?.setPushToTalkActive(next);
                  }
                }}
                aria-pressed={status === "recording"}
                className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold transition-colors select-none ${
                  status === "recording"
                    ? "bg-[#BA1A1A] text-white"
                    : micLocked
                      ? "cursor-not-allowed bg-[#972B07]/35 text-white/90"
                      : "bg-[#972B07] text-white hover:bg-[#B8431F]"
                }`}
              >
                <Mic className="h-3.5 w-3.5" aria-hidden="true" />
                {status === "recording"
                  ? "Recording… (Release to send)"
                  : status === "processing"
                    ? "Genie thinking…"
                    : status === "speaking"
                      ? "Genie speaking…"
                      : "Hold to Speak"}
              </button>

              {status === "speaking" && (
                <button
                  type="button"
                  onClick={() => clientRef.current?.interruptPlayback()}
                  className="inline-flex min-h-[38px] items-center gap-1 rounded-full border border-[#DFC0B7] bg-white px-3 py-1.5 text-xs text-[#58423B] hover:bg-[#F1EDE7]"
                >
                  <VolumeX className="h-3.5 w-3.5" aria-hidden="true" />
                  Stop audio
                </button>
              )}

              <button
                type="button"
                onClick={() => void endSession()}
                className="inline-flex min-h-[38px] items-center gap-1 rounded-full border border-[#DFC0B7] bg-white px-3 py-1.5 text-xs text-[#58423B] hover:text-[#BA1A1A]"
              >
                <PhoneOff className="h-3.5 w-3.5" aria-hidden="true" />
                End voice
              </button>
            </>
          )}
        </div>

        <span className="inline-flex items-center gap-1 text-[11px] text-[#58423B]">
          <ShieldCheck className="h-3.5 w-3.5 text-[#3A684C]" aria-hidden="true" />
          Checkout always requires clicking Confirm on screen
        </span>
      </div>

      {error && (
        <div
          role="alert"
          className="mx-auto mt-1.5 flex max-w-3xl items-center gap-1.5 text-[11px] text-[#93000A]"
        >
          <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}
    </div>
  );
}
