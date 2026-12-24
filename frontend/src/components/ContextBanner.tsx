import { Clock, Cloud, CloudOff, History, Sparkles } from "lucide-react";
import { useWorkspace } from "../state/workspace";
import { formatInr } from "../types/contracts";

export function ContextBanner() {
  const { contextualOptions, preferences, isStreaming, sendMessage } =
    useWorkspace();

  const ctx = contextualOptions?.context;
  const weather = ctx?.weather ?? null;
  const eligible = contextualOptions?.eligible_options ?? [];
  const hasHistory = Boolean(preferences && preferences.sample_orders > 0);

  if (!ctx && !hasHistory) return null;

  const formattedTime = ctx?.local_time_iso
    ? new Date(ctx.local_time_iso).toLocaleTimeString("en-IN", {
        hour: "numeric",
        minute: "2-digit",
      })
    : null;

  return (
    <div className="border-b border-[#E7E2DB] bg-[#F3EFE9]/70 px-3 py-2 sm:px-5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2 text-[#57534E]">
          {formattedTime && (
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 border border-[#E7E2DB]">
              <Clock className="h-3 w-3 text-[#EA580C]" aria-hidden="true" />
              <span>
                {ctx?.city} · {formattedTime}
              </span>
            </span>
          )}

          {ctx &&
            (ctx.weather_available && weather ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 border border-[#E7E2DB]">
                <Cloud className="h-3 w-3 text-[#57534E]" aria-hidden="true" />
                <span>
                  Live weather: {Math.round(weather.temperature_c)}°C,{" "}
                  {weather.condition}
                </span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 border border-[#E7E2DB] text-[#57534E]/80">
                <CloudOff className="h-3 w-3" aria-hidden="true" />
                <span>Weather unavailable</span>
              </span>
            ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {hasHistory && (
            <button
              type="button"
              disabled={isStreaming}
              onClick={() =>
                void sendMessage(
                  "Suggest my usual order based on my past delivered orders and check if it is available now."
                )
              }
              className="inline-flex items-center gap-1 rounded-full border border-[#EA580C]/30 bg-white px-2.5 py-1 text-[11px] font-medium text-[#EA580C] hover:bg-orange-50 disabled:opacity-50"
            >
              <History className="h-3 w-3" aria-hidden="true" />
              Your usual ({preferences?.sample_orders} past orders)
            </button>
          )}

          {eligible.length > 0 && (
            <button
              type="button"
              disabled={isStreaming}
              onClick={() =>
                void sendMessage(
                  `Suggest something good right now for ${ctx?.city ?? "my city"} based on the current time, weather, and my profile preferences.`
                )
              }
              className="inline-flex items-center gap-1 rounded-full border border-[#E7E2DB] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1C1917] hover:bg-[#FAF8F5] disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3 text-[#EA580C]" aria-hidden="true" />
              Contextual pick
              {eligible[0] && (
                <span className="hidden text-[#57534E] sm:inline">
                  · e.g. {eligible[0].dish_name} ({formatInr(eligible[0].price_minor)})
                </span>
              )}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
