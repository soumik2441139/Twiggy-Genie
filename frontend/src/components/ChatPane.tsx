import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import {
  AlertCircle,
  ArrowUp,
  Clock,
  Loader2,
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

function timeOfDayGreeting(hour: number | undefined): string {
  if (hour === undefined) return "Welcome back";
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function renderInlineMarkdown(text: string): ReactNode[] {
  // Pure React inline formatter (**bold**, *italic*, `code`) — zero HTML injection risk.
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|\*[^*\n]+\*|`[^`\n]+`)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={key++} className="font-semibold">
          {token.slice(2, -2)}
        </strong>
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={key++} className="italic">
          {token.slice(1, -1)}
        </em>
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={key++}
          className="font-concierge-mono rounded bg-[#F1EDE7] px-1 py-0.5 text-[0.9em]"
        >
          {token.slice(1, -1)}
        </code>
      );
    }
    lastIndex = match.index + token.length;
  }
  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function FormattedMessage({ text }: { text: string }) {
  const lines = text.split("\n");
  return (
    <div className="space-y-1.5">
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (!trimmed) {
          return <div key={idx} className="h-1" />;
        }
        const headingMatch = /^#{1,3}\s+(.+)$/.exec(trimmed);
        if (headingMatch) {
          return (
            <p key={idx} className="font-editorial text-sm font-semibold">
              {renderInlineMarkdown(headingMatch[1])}
            </p>
          );
        }
        const bulletMatch = /^[-*•]\s+(.+)$/.exec(trimmed);
        if (bulletMatch) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-current opacity-60" />
              <span className="flex-1">{renderInlineMarkdown(bulletMatch[1])}</span>
            </div>
          );
        }
        return <p key={idx}>{renderInlineMarkdown(line)}</p>;
      })}
    </div>
  );
}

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

  const eligiblePicks = (
    contextualOptions?.eligible_dishes ??
    contextualOptions?.eligible_options ??
    []
  ).slice(0, 3);
  const ctx = contextualOptions?.context;
  const greetingPrefix = timeOfDayGreeting(ctx?.local_hour);

  return (
    <section
      aria-label="Genie conversation"
      className="flex min-h-0 flex-1 flex-col bg-[#FDF9F3]"
    >
      {connectionBanner && (
        <div
          role="alert"
          className="mx-3.5 mt-3 flex items-center gap-2 rounded-[14px] border border-[#BA1A1A]/30 bg-[#FFDAD6]/60 px-4 py-2.5 text-xs text-[#93000A] sm:mx-6"
        >
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{connectionBanner}</span>
        </div>
      )}

      <div className="flex-1 overflow-y-auto px-3.5 py-5 sm:px-6">
        {isBootstrapping && messages.length === 0 ? (
          <div className="flex h-full items-center justify-center text-xs text-[#58423B]">
            <Loader2 className="mr-2 h-4 w-4 animate-spin text-[#972B07]" />
            Loading your concierge profile, cart, and city context…
          </div>
        ) : messages.length === 0 ? (
          /* Concept C · Friendly Personal Empty Workspace translated into Concept A Editorial System */
          <div className="mx-auto max-w-2xl space-y-7 py-6 sm:py-12">
            <div className="space-y-3 text-center">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[#F1EDE7] px-3.5 py-1 text-xs font-medium text-[#58423B]">
                <Sparkles className="h-3.5 w-3.5 text-[#972B07]" aria-hidden="true" />
                {ctx?.weather
                  ? `${ctx.weather.condition} in ${ctx.city} · ${Math.round(ctx.weather.temperature_c)}°C`
                  : `Personal Food Concierge · ${profile?.city ?? "India"}`}
              </span>
              <h1 className="font-editorial text-2xl font-semibold leading-snug tracking-tight text-[#1C1C18] sm:text-4xl">
                {greetingPrefix} in {profile?.city ?? "your city"}. What are we
                craving?
              </h1>
              <p className="mx-auto max-w-lg text-sm leading-relaxed text-[#58423B]">
                Ask naturally in English, Hindi, or Hinglish. Your{" "}
                <span
                  className={`font-medium ${
                    profile?.diet === "nonveg"
                      ? "text-[#93000A]"
                      : profile?.diet === "eggetarian"
                        ? "text-[#7A4A00]"
                        : "text-[#1E462E]"
                  }`}
                >
                  {profile?.diet === "nonveg"
                    ? "Non-Veg"
                    : profile?.diet === "jain"
                      ? "Jain"
                      : profile?.diet === "eggetarian"
                        ? "Eggetarian"
                        : "Veg"}
                </span>{" "}
                diet and allergen rules are enforced deterministically on every
                tool call.
              </p>
            </div>

            <div className="flex flex-wrap justify-center gap-2">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={isStreaming}
                  onClick={() => void sendMessage(prompt)}
                  className="rounded-full border border-[#DFC0B7] bg-white px-4 py-2 text-left text-xs font-medium text-[#1C1C18] transition-colors hover:border-[#972B07] hover:bg-[#F7F3ED] disabled:opacity-50"
                >
                  {prompt}
                </button>
              ))}
            </div>

            {/* Concept A · Editorial Text-First Grounded Dish Cards */}
            {eligiblePicks.length > 0 && (
              <div className="space-y-2.5 pt-2">
                <p className="text-xs font-medium text-[#58423B]">
                  Curated open kitchens matching your profile right now:
                </p>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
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
                      className="flex flex-col justify-between rounded-[18px] border border-[#DFC0B7]/85 bg-white p-4 text-left transition-colors hover:border-[#972B07] hover:bg-[#F7F3ED]/50 disabled:opacity-50"
                    >
                      <div>
                        <p className="font-editorial text-sm font-semibold leading-snug text-[#1C1C18]">
                          {opt.dish_name}
                        </p>
                        <p className="mt-1 truncate text-xs text-[#58423B]">
                          {opt.restaurant_name} · {opt.cuisine}
                        </p>
                      </div>
                      <div className="mt-3 flex items-center justify-between border-t border-[#DFC0B7]/50 pt-2.5 text-xs">
                        <span className="font-concierge-mono font-semibold text-[#1C1C18]">
                          {formatInr(opt.price_minor)}
                        </span>
                        <span className="inline-flex items-center gap-1.5 text-[11px] text-[#58423B]">
                          {opt.rating != null && (
                            <span className="inline-flex items-center gap-0.5">
                              <Star
                                className="h-3 w-3 text-[#972B07]"
                                aria-hidden="true"
                              />
                              {opt.rating}
                            </span>
                          )}
                          {opt.eta_minutes != null && (
                            <span className="inline-flex items-center gap-0.5">
                              <Clock className="h-3 w-3" aria-hidden="true" />
                              {opt.eta_minutes}m
                            </span>
                          )}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : (
          /* Concept A · Active Editorial Conversation Thread */
          <div className="mx-auto max-w-3xl space-y-5">
            {messages.map((msg) => {
              if (msg.role === "system") {
                return (
                  <div
                    key={msg.id}
                    className="flex justify-center"
                    role="status"
                  >
                    <span className="rounded-full border border-[#DFC0B7] bg-[#F7F3ED] px-3.5 py-1 text-[11px] font-medium text-[#58423B]">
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
                    className={`max-w-[92%] sm:max-w-[84%] ${
                      isUser
                        ? "rounded-[20px] rounded-br-[6px] bg-[#31302D] px-4 py-3 text-sm leading-relaxed text-[#F4F0EA]"
                        : "w-full rounded-[20px] rounded-bl-[6px] border border-[#DFC0B7]/85 bg-white px-5 py-4 text-sm text-[#1C1C18]"
                    }`}
                  >
                    {!isUser && msg.tools && msg.tools.length > 0 && (
                      <ToolActivity tools={msg.tools} />
                    )}

                    {msg.isError ? (
                      <div className="flex items-start gap-2.5 rounded-[14px] border border-[#BA1A1A]/30 bg-[#FFDAD6]/60 px-3.5 py-2.5 text-xs text-[#93000A]">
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
                      <div className="leading-relaxed">
                        <FormattedMessage text={msg.text} />
                      </div>
                    ) : (
                      !isUser &&
                      isStreaming && (
                        <span className="inline-flex items-center gap-2 text-xs text-[#58423B]">
                          <Loader2
                            className="h-3.5 w-3.5 animate-spin text-[#972B07]"
                            aria-hidden="true"
                          />
                          Genie is checking live kitchens…
                        </span>
                      )
                    )}

                    {!isUser && msg.confirmation && (
                      <CheckoutCard confirmation={msg.confirmation} />
                    )}

                    {!isUser && linkedOrder && (
                      <div className="mt-3.5">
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

      {/* Grouped polite live region for screen readers */}
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {isStreaming ? "Genie is responding" : ""}
      </div>

      <VoiceDock />

      {/* Concept C · Sticky Pill Composer in Concept A Ivory/Terracotta Palette */}
      <form
        onSubmit={handleSubmit}
        className="border-t border-[#DFC0B7]/75 bg-[#FDF9F3] px-3.5 py-3 sm:px-6"
      >
        <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-[26px] border border-[#DFC0B7] bg-white p-1.5 pl-4 shadow-xs focus-within:border-[#972B07]">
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
            placeholder="Ask Genie in English, Hindi, or Hinglish…"
            className="max-h-32 min-h-[40px] flex-1 resize-none bg-transparent py-2.5 text-sm leading-5 text-[#1C1C18] placeholder:truncate placeholder:text-[#58423B]/70 focus:outline-none disabled:opacity-60"
          />
          {isStreaming ? (
            <button
              type="button"
              onClick={stopStreaming}
              className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-full bg-[#FFDAD6] px-4 text-xs font-semibold text-[#93000A] transition-colors hover:bg-[#BA1A1A] hover:text-white"
            >
              <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!draft.trim()}
              aria-label="Send message"
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#972B07] text-white transition-colors hover:bg-[#B8431F] disabled:opacity-45 sm:w-auto sm:gap-1.5 sm:px-4"
            >
              <ArrowUp className="h-4 w-4" aria-hidden="true" />
              <span className="hidden text-xs font-semibold sm:inline">Send</span>
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
