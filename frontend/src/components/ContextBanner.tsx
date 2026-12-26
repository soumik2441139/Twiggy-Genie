import { Clock, Cloud, CloudOff, History, Sparkles } from "lucide-react";
import { useWorkspace } from "../state/workspace";
import { formatInr } from "../types/contracts";

export function ContextBanner() {
  const {
    contextualOptions,
    preferences,
    kitchensOpen,
    isStreaming,
    sendMessage,
  } = useWorkspace();

  const ctx = contextualOptions?.context;
  const weather = ctx?.weather ?? null;
  const eligible =
    contextualOptions?.eligible_dishes ??
    contextualOptions?.eligible_options ??
    [];
  const hasHistory = Boolean(preferences && preferences.sample_orders > 0);

  if (!ctx && !hasHistory) return null;

  const formattedTime = ctx?.local_time_iso
    ? new Date(ctx.local_time_iso).toLocaleTimeString("en-IN", {
        hour: "numeric",
        minute: "2-digit",
      })
    : ctx?.meal_period
      ? ctx.meal_period.replace(/_/g, " ")
      : null;

  return (
    <div className="border-b border-[#DFC0B7]/65 bg-[#F7F3ED] px-3.5 py-2 sm:px-6">
      <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2 text-[#58423B]">
          {formattedTime && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7]/80 bg-white px-3 py-0.5">
              <Clock className="h-3 w-3 text-[#972B07]" aria-hidden="true" />
              <span>
                {ctx?.city} · {formattedTime}
              </span>
            </span>
          )}

          {ctx &&
            (weather ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7]/80 bg-white px-3 py-0.5">
                <Cloud className="h-3 w-3 text-[#58423B]" aria-hidden="true" />
                <span>
                  Live weather:{" "}
                  <span className="font-concierge-mono text-[#1C1C18]">
                    {Math.round(weather.temperature_c)}°C
                  </span>
                  , {weather.condition}
                </span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7]/70 bg-white/80 px-3 py-0.5 text-[#58423B]/80">
                <CloudOff className="h-3 w-3" aria-hidden="true" />
                <span>Weather unavailable</span>
              </span>
            ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {hasHistory && (
            <button
              type="button"
              disabled={isStreaming}
              onClick={() =>
                void sendMessage(
                  "Suggest my usual order based on my past delivered orders and check if it is available now."
                )
              }
              className="inline-flex items-center gap-1.5 rounded-full border border-[#972B07]/30 bg-white px-3 py-1 text-[11px] font-medium text-[#972B07] transition-colors hover:bg-[#FDDBD2]/40 disabled:opacity-50"
            >
              <History className="h-3 w-3" aria-hidden="true" />
              Your usual ({preferences?.sample_orders} delivered)
            </button>
          )}

          {(eligible.length > 0 || (ctx && kitchensOpen)) && (
            <button
              type="button"
              disabled={isStreaming}
              onClick={() =>
                void sendMessage(
                  `Suggest something good right now for ${ctx?.city ?? "my city"} based on the current time, weather, and my profile preferences.`
                )
              }
              className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-white px-3 py-1 text-[11px] font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3 text-[#972B07]" aria-hidden="true" />
              <span>Contextual pick</span>
              {eligible[0] && (
                <span className="hidden text-[#58423B] sm:inline">
                  · {eligible[0].dish_name}{" "}
                  <span className="font-concierge-mono">
                    ({formatInr(eligible[0].price_minor)})
                  </span>
                </span>
              )}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
