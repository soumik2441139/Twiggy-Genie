import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  AlertCircle,
  Loader2,
  Send,
  Sparkles,
  Square,
  Star,
} from "lucide-react";
import { useAuth } from "../state/auth";
import { useWorkspace } from "../state/workspace";
import { formatInr } from "../types/contracts";
import { CheckoutCard } from "./CheckoutCard";
import { OrderTrackerCard } from "./OrderTrackerCard";
import { ToolActivity } from "./ToolActivity";
import { VoiceDock } from "./VoiceDock";

const STARTER_PROMPTS = [
  "Find something spicy under ₹300 that arrives in 30 minutes",
  "Kuch tasty veg dinner suggest karo under ₹400",
  "Show top rated restaurants open right now",
];

export function ChatPane() {
  const { profile } = useAuth();
  const {
    messages,
    orders,
    contextualOptions,
    isStreaming,
    isBootstrapping,
    connectionBanner,
    sendMessage,
    stopStreaming,
  } = useWorkspace();

  const [draft, setDraft] = useState("");
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, isStreaming]);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!draft.trim() || isStreaming) return;
    const text = draft;
    setDraft("");
    void sendMessage(text);
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (draft.trim() && !isStreaming) {
        const text = draft;
        setDraft("");
        void sendMessage(text);
      }
    }
  }

  const eligiblePicks = contextualOptions?.eligible_options.slice(0, 3) ?? [];

  return (
    <section
      aria-label="Genie conversation"
      className="flex min-h-0 flex-1 flex-col bg-[#FAF8F5]"
    >
      {connectionBanner && (
        <div
          role="alert"
          className="mx-3 mt-3 flex items-center gap-2 rounded-xl border border-[#B45309]/30 bg-amber-50 px-3.5 py-2 text-xs text-[#B45309] sm:mx-5"
        >
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{connectionBanner}</span>
        </div>
      )}

      <div className="flex-1 overflow-y-auto px-3 py-4 sm:px-5">
        {isBootstrapping && messages.length === 0 ? (
          <div className="flex h-full items-center justify-center text-xs text-[#57534E]">
            <Loader2 className="mr-2 h-4 w-4 animate-spin text-[#EA580C]" />
            Loading your profile, cart, and city context…
          </div>
        ) : messages.length === 0 ? (
          <div className="mx-auto max-w-2xl space-y-6 py-6 sm:py-10">
            <div className="space-y-2 text-center">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E7E2DB] bg-white px-3 py-1 text-xs font-medium text-[#57534E]">
                <Sparkles className="h-3.5 w-3.5 text-[#EA580C]" aria-hidden="true" />
                Genie · Powered by Amazon Bedrock &amp; Twiggy MCP
              </span>
              <h1 className="text-2xl font-semibold tracking-tight text-[#1C1917]">
                What are you craving in {profile?.city ?? "your city"}?
              </h1>
              <p className="text-sm text-[#57534E]">
                Ask in English, Hindi, or Hinglish. Your dietary preference (
                <span className="capitalize font-medium">{profile?.diet}</span>)
                and allergen rules are enforced on every tool call.
              </p>
            </div>

            <div className="flex flex-wrap justify-center gap-2">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={isStreaming}
                  onClick={() => void sendMessage(prompt)}
                  className="rounded-xl border border-[#E7E2DB] bg-white px-3.5 py-2 text-left text-xs font-medium text-[#1C1917] transition-colors hover:border-[#EA580C]/40 hover:bg-orange-50/40"
                >
                  {prompt}
                </button>
              ))}
            </div>

            {eligiblePicks.length > 0 && (
              <div className="space-y-2">
                <p className="text-xs font-medium text-[#57534E]">
                  Open &amp; eligible near you right now (from MCP catalogue):
                </p>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                  {eligiblePicks.map((opt) => (
                    <button
                      key={opt.dish_id}
                      type="button"
                      disabled={isStreaming}
                      onClick={() =>
                        void sendMessage(
                          `Tell me about ${opt.dish_name} (dish_id ${opt.dish_id}) from ${opt.restaurant_name} and add 1 to my cart if it fits my budget.`
                        )
                      }
                      className="rounded-xl border border-[#E7E2DB] bg-white p-3 text-left transition-colors hover:border-[#EA580C]/50"
                    >
                      <p className="truncate text-xs font-semibold text-[#1C1917]">
                        {opt.dish_name}
                      </p>
                      <p className="mt-0.5 truncate text-[11px] text-[#57534E]">
                        {opt.restaurant_name} · {opt.cuisine}
                      </p>
                      <div className="mt-2 flex items-center justify-between text-[11px]">
                        <span className="font-mono font-semibold text-[#1C1917]">
                          {formatInr(opt.price_minor)}
                        </span>
                        <span className="inline-flex items-center gap-1 text-[#57534E]">
                          {opt.rating != null && (
                            <>
                              <Star
                                className="h-3 w-3 text-[#EA580C]"
                                aria-hidden="true"
                              />
                              {opt.rating}
                            </>
                          )}
                          {opt.eta_minutes != null && ` · ${opt.eta_minutes}m`}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-4">
            {messages.map((msg) => {
              if (msg.role === "system") {
                return (
                  <div
                    key={msg.id}
                    className="flex justify-center"
                    role="status"
                  >
                    <span className="rounded-full border border-[#E7E2DB] bg-white px-3 py-1 text-[11px] font-medium text-[#57534E]">
                      {msg.text}
                    </span>
                  </div>
                );
              }

              const isUser = msg.role === "user";
              const linkedOrder = msg.placedOrderId
                ? orders.find((o) => o.order_id === msg.placedOrderId)
                : undefined;

              return (
                <div
                  key={msg.id}
                  className={`flex ${isUser ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-[90%] sm:max-w-[82%] ${
                      isUser
                        ? "rounded-2xl rounded-br-sm bg-[#1C1917] px-4 py-2.5 text-sm text-white"
                        : "w-full rounded-2xl rounded-bl-sm border border-[#E7E2DB] bg-white px-4 py-3 text-sm text-[#1C1917]"
                    }`}
                  >
                    {!isUser && msg.tools && msg.tools.length > 0 && (
                      <ToolActivity tools={msg.tools} />
                    )}

                    {msg.isError ? (
                      <div className="flex items-start gap-2 rounded-lg border border-[#B91C1C]/30 bg-red-50 px-3 py-2 text-xs text-[#B91C1C]">
                        <AlertCircle
                          className="mt-0.5 h-4 w-4 shrink-0"
                          aria-hidden="true"
                        />
                        <div className="space-y-1">
                          <p className="font-medium">{msg.text}</p>
                          {msg.partialDiscarded && (
                            <p className="text-[11px] opacity-90">
                              Incomplete streamed output was discarded so you
                              never see a corrupted answer.
                            </p>
                          )}
                        </div>
                      </div>
                    ) : msg.text ? (
                      <p className="whitespace-pre-wrap leading-relaxed">
                        {msg.text}
                      </p>
                    ) : (
                      !isUser &&
                      isStreaming && (
                        <span className="inline-flex items-center gap-1.5 text-xs text-[#57534E]">
                          <Loader2
                            className="h-3.5 w-3.5 animate-spin text-[#EA580C]"
                            aria-hidden="true"
                          />
                          Genie is working…
                        </span>
                      )
                    )}

                    {!isUser && msg.confirmation && (
                      <CheckoutCard confirmation={msg.confirmation} />
                    )}

                    {!isUser && linkedOrder && (
                      <div className="mt-3">
                        <OrderTrackerCard order={linkedOrder} />
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
            <div ref={endRef} />
          </div>
        )}
      </div>

      {/* Grouped polite live region for screen readers (avoids per-token spam) */}
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {isStreaming ? "Genie is responding" : ""}
      </div>

      <VoiceDock />

      <form
        onSubmit={handleSubmit}
        className="border-t border-[#E7E2DB] bg-white px-3 py-3 sm:px-5"
      >
        <div className="mx-auto flex max-w-3xl items-end gap-2">
          <label htmlFor="genie-composer" className="sr-only">
            Message Genie
          </label>
          <textarea
            id="genie-composer"
            rows={1}
            maxLength={1000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isStreaming}
            placeholder="Ask Genie in English, Hindi, or Hinglish… (Enter to send)"
            className="max-h-32 min-h-[44px] flex-1 resize-none rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3.5 py-2.5 text-sm text-[#1C1917] placeholder:text-[#57534E]/70 disabled:opacity-60"
          />
          {isStreaming ? (
            <button
              type="button"
              onClick={stopStreaming}
              className="inline-flex h-11 shrink-0 items-center gap-1.5 rounded-xl border border-[#B91C1C]/30 bg-red-50 px-3.5 text-xs font-semibold text-[#B91C1C] hover:bg-red-100"
            >
              <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!draft.trim()}
              aria-label="Send message"
              className="inline-flex h-11 shrink-0 items-center gap-1.5 rounded-xl bg-[#EA580C] px-4 text-xs font-semibold text-white transition-colors hover:bg-[#C2410C] disabled:opacity-50"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
              <span className="hidden sm:inline">Send</span>
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
