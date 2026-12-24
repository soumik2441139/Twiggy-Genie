import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Loader2,
  Terminal,
} from "lucide-react";
import type { ToolActivityItem } from "../state/workspace";

interface ToolActivityProps {
  tools: ToolActivityItem[];
}

/**
 * Concept B MCP Observability patterns (compact status pill, running/done/error states,
 * exact MCP tool name & latency telemetry) harmonized with Concept A warm ivory tokens.
 */
export function ToolActivity({ tools }: ToolActivityProps) {
  const [expanded, setExpanded] = useState(false);

  if (tools.length === 0) return null;

  const running = tools.find((t) => t.status === "running");
  const errorCount = tools.filter((t) => t.status === "error").length;
  const totalLatencyMs = tools.reduce(
    (sum, t) => sum + (typeof t.latencyMs === "number" ? t.latencyMs : 0),
    0
  );

  return (
    <div className="mb-3 rounded-[14px] border border-[#DFC0B7]/85 bg-[#F7F3ED] px-3.5 py-2 text-xs">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-2 text-left"
      >
        <span className="flex items-center gap-2 font-medium text-[#1C1C18]">
          {running ? (
            <Loader2
              className="h-3.5 w-3.5 animate-spin text-[#972B07]"
              aria-hidden="true"
            />
          ) : errorCount > 0 ? (
            <AlertTriangle
              className="h-3.5 w-3.5 text-[#BA1A1A]"
              aria-hidden="true"
            />
          ) : (
            <CheckCircle2
              className="h-3.5 w-3.5 text-[#3A684C]"
              aria-hidden="true"
            />
          )}
          <span>
            {running
              ? `${running.label}…`
              : `${tools.length} MCP ${tools.length === 1 ? "tool" : "tools"} executed${
                  errorCount > 0 ? ` · ${errorCount} blocked` : ""
                }`}
          </span>
        </span>

        <span className="inline-flex items-center gap-2">
          {!running && totalLatencyMs > 0 && (
            <span className="font-concierge-mono rounded-md border border-[#005685]/20 bg-white px-2 py-0.5 text-[10px] font-medium text-[#005685]">
              MCP · {Math.round(totalLatencyMs)}ms
            </span>
          )}
          <span className="inline-flex items-center gap-1 text-[11px] text-[#58423B]">
            <Terminal className="h-3 w-3 text-[#005685]" aria-hidden="true" />
            <span className="hidden sm:inline">
              {expanded ? "Hide trace" : "Inspect"}
            </span>
            {expanded ? (
              <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
            )}
          </span>
        </span>
      </button>

      {expanded && (
        <ul className="mt-2.5 space-y-2 border-t border-[#DFC0B7]/70 pt-2.5">
          {tools.map((item) => (
            <li
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white px-2.5 py-1.5 text-[11px] border border-[#DFC0B7]/50"
            >
              <div className="flex items-center gap-2">
                {item.status === "running" ? (
                  <Loader2
                    className="h-3 w-3 animate-spin text-[#972B07]"
                    aria-hidden="true"
                  />
                ) : item.status === "error" ? (
                  <AlertTriangle
                    className="h-3 w-3 text-[#BA1A1A]"
                    aria-hidden="true"
                  />
                ) : (
                  <CheckCircle2
                    className="h-3 w-3 text-[#3A684C]"
                    aria-hidden="true"
                  />
                )}
                <span className="font-concierge-mono font-medium text-[#005685]">
                  {item.tool}
                </span>
                <span className="text-[#58423B]">— {item.label}</span>
              </div>
              <div className="font-concierge-mono flex items-center gap-2 text-[10px]">
                {item.errorCode && (
                  <span className="rounded bg-[#FFDAD6] px-1.5 py-0.5 text-[#93000A]">
                    {item.errorCode}
                  </span>
                )}
                {item.latencyMs !== undefined && (
                  <span className="text-[#58423B]">
                    {Math.round(item.latencyMs)} ms
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
