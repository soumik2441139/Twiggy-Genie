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
  const [agentTranscript, setAgentTranscript] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  const clientRef = useRef<ActiveVoiceClient | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    // Warm-prefetch the voice bundle in the background once the workspace is idle
    // so clicking "Enable Push-to-Talk Voice" has zero JS download delay.
    if (!voiceAvailable) return;
    const timer = window.setTimeout(() => {
      void import("../voice/geminiLive").catch(() => {});
      void import("@google/genai").catch(() => {});
    }, 1500);
    return () => window.clearTimeout(timer);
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
            Push-to-talk voice is currently disabled.
          </span>
          <span className="hidden text-[10px] sm:inline">
            Text ordering is fully active.
          </span>
        </div>
      </div>
    );
  }

  async function startSession() {
    setError(null);
    setTranscript("");
    setAgentTranscript("");
    setStatus("connecting");
    try {
      const token = getAccessToken() ?? (await refreshSession());
      if (!token) {
        throw new Error("Please sign in again to start voice ordering.");
      }
      if (!audioRef.current) {
        throw new Error("Audio playback element is unavailable.");
      }
      const credsPromise = genieApi.createVoiceSession(token);
      const { connectGeminiLivePtt } = await import("../voice/geminiLive");
      const client = await connectGeminiLivePtt(
        credsPromise,
        audioRef.current,
        {
          onStatus: setStatus,
          onTranscript: setTranscript,
          onAgentTranscript: setAgentTranscript,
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
    setTranscript("");
    setAgentTranscript("");
    setError(null);
    setStatus("idle");
  }

  const isConnected =
    status === "ready" ||
    status === "recording" ||
    status === "processing" ||
    status === "speaking";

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
                className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold transition-colors ${
                  status === "recording"
                    ? "bg-[#BA1A1A] text-white"
                    : "bg-[#972B07] text-white hover:bg-[#B8431F]"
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

      {transcript && (
        <p className="mx-auto mt-1.5 max-w-3xl text-[11px] text-[#58423B]">
          Heard: <span className="font-medium text-[#1C1C18]">{transcript}</span>
        </p>
      )}

      {agentTranscript && (
        <p className="mx-auto mt-1 max-w-3xl text-[11px] text-[#58423B]">
          Genie:{" "}
          <span className="font-medium text-[#1C1C18]">{agentTranscript}</span>
        </p>
      )}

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
