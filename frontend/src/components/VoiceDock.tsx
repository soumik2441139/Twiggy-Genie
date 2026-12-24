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

export function VoiceDock() {
  const { getAccessToken, refreshSession } = useAuth();
  const { voiceAvailable, submitVoiceUtterance, isStreaming } = useWorkspace();

  const [status, setStatus] = useState<VoiceClientStatus>("idle");
  const [transcript, setTranscript] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  const clientRef = useRef<ActiveVoiceClient | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    const onBlur = () => {
      // Stop microphone capture immediately if the user switches windows.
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
      <div className="border-t border-[#E7E2DB] bg-[#FAF8F5] px-3 py-1.5 text-[11px] text-[#57534E] sm:px-5">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5">
            <MicOff className="h-3.5 w-3.5" aria-hidden="true" />
            Push-to-talk voice is currently disabled (awaiting voice model approval).
          </span>
          <span className="hidden sm:inline text-[10px]">
            Text ordering is fully active.
          </span>
        </div>
      </div>
    );
  }

  async function startSession() {
    setError(null);
    setTranscript("");
    setStatus("connecting");
    try {
      const token = getAccessToken() ?? (await refreshSession());
      if (!token) {
        throw new Error("Please sign in again to start voice ordering.");
      }
      const creds = await genieApi.createVoiceSession(token);
      if (!audioRef.current) {
        throw new Error("Audio playback element is unavailable.");
      }
      const { connectGeminiLivePtt } = await import("../voice/geminiLive");
      const client = await connectGeminiLivePtt(creds, audioRef.current, {
        onStatus: setStatus,
        onTranscript: setTranscript,
        onError: setError,
        onDelegateUtterance: async (utterance, utteranceId) => {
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
      });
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
    setTranscript("");
    setError(null);
    setStatus("idle");
  }

  const isConnected =
    status === "ready" ||
    status === "recording" ||
    status === "processing" ||
    status === "speaking";

  return (
    <div className="border-t border-[#E7E2DB] bg-[#F3EFE9]/80 px-3 py-2 sm:px-5">
      <audio ref={audioRef} autoPlay className="hidden" />
      <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          {!isConnected ? (
            <button
              type="button"
              disabled={status === "connecting" || isStreaming}
              onClick={() => void startSession()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E2DB] bg-white px-3 py-1.5 text-xs font-medium text-[#1C1917] hover:bg-[#FAF8F5] disabled:opacity-50"
            >
              <Mic className="h-3.5 w-3.5 text-[#EA580C]" aria-hidden="true" />
              {status === "connecting"
                ? "Connecting voice…"
                : "Enable Push-to-Talk Voice"}
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={status === "processing"}
                onPointerDown={() =>
                  clientRef.current?.setPushToTalkActive(true)
                }
                onPointerUp={() =>
                  clientRef.current?.setPushToTalkActive(false)
                }
                onPointerCancel={() =>
                  clientRef.current?.setPushToTalkActive(false)
                }
                onKeyDown={(e) => {
                  if (e.key === " " || e.key === "Enter") {
                    e.preventDefault();
                    clientRef.current?.setPushToTalkActive(
                      status !== "recording"
                    );
                  }
                }}
                aria-pressed={status === "recording"}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                  status === "recording"
                    ? "bg-[#B91C1C] text-white"
                    : "bg-[#EA580C] text-white hover:bg-[#C2410C]"
                }`}
              >
                <Mic className="h-3.5 w-3.5" aria-hidden="true" />
                {status === "recording"
                  ? "Recording… (Release to send)"
                  : status === "processing"
                    ? "Genie thinking…"
                    : "Hold to Speak"}
              </button>

              {status === "speaking" && (
                <button
                  type="button"
                  onClick={() => clientRef.current?.interruptPlayback()}
                  className="inline-flex items-center gap-1 rounded-lg border border-[#E7E2DB] bg-white px-2.5 py-1.5 text-xs text-[#57534E] hover:bg-[#FAF8F5]"
                >
                  <VolumeX className="h-3.5 w-3.5" aria-hidden="true" />
                  Stop audio
                </button>
              )}

              <button
                type="button"
                onClick={() => void endSession()}
                className="inline-flex items-center gap-1 rounded-lg border border-[#E7E2DB] bg-white px-2.5 py-1.5 text-xs text-[#57534E] hover:text-[#B91C1C]"
              >
                <PhoneOff className="h-3.5 w-3.5" aria-hidden="true" />
                End voice
              </button>
            </>
          )}
        </div>

        <span className="inline-flex items-center gap-1 text-[11px] text-[#57534E]">
          <ShieldCheck className="h-3.5 w-3.5 text-[#15803D]" aria-hidden="true" />
          Checkout always requires clicking Confirm on screen
        </span>
      </div>

      {transcript && (
        <p className="mx-auto mt-1.5 max-w-3xl truncate text-[11px] text-[#57534E]">
          Heard: <span className="font-medium text-[#1C1917]">{transcript}</span>
        </p>
      )}

      {error && (
        <div
          role="alert"
          className="mx-auto mt-1.5 flex max-w-3xl items-center gap-1.5 text-[11px] text-[#B91C1C]"
        >
          <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}
    </div>
  );
}
