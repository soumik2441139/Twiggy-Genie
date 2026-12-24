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

export function ToolActivity({ tools }: ToolActivityProps) {
  const [expanded, setExpanded] = useState(false);

  if (tools.length === 0) return null;

  const running = tools.find((t) => t.status === "running");
  const errorCount = tools.filter((t) => t.status === "error").length;

  return (
    <div className="mb-2 rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3 py-2 text-xs">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-2 text-left"
      >
        <span className="flex items-center gap-2 font-medium text-[#1C1917]">
          {running ? (
            <Loader2
              className="h-3.5 w-3.5 animate-spin text-[#EA580C]"
              aria-hidden="true"
            />
          ) : errorCount > 0 ? (
            <AlertTriangle
              className="h-3.5 w-3.5 text-[#B45309]"
              aria-hidden="true"
            />
          ) : (
            <CheckCircle2
              className="h-3.5 w-3.5 text-[#15803D]"
              aria-hidden="true"
            />
          )}
          <span>
            {running
              ? `${running.label}…`
              : `${tools.length} MCP tool ${tools.length === 1 ? "call" : "calls"} completed${
                  errorCount > 0 ? ` (${errorCount} blocked/error)` : ""
                }`}
          </span>
        </span>

        <span className="inline-flex items-center gap-1 text-[11px] text-[#57534E]">
          <Terminal className="h-3 w-3" aria-hidden="true" />
          <span>{expanded ? "Hide trace" : "Inspect MCP"}</span>
          {expanded ? (
            <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          )}
        </span>
      </button>

      {expanded && (
        <ul className="mt-2 space-y-1.5 border-t border-[#E7E2DB] pt-2">
          {tools.map((item) => (
            <li
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-2 text-[11px]"
            >
              <div className="flex items-center gap-1.5">
                {item.status === "running" ? (
                  <Loader2
                    className="h-3 w-3 animate-spin text-[#EA580C]"
                    aria-hidden="true"
                  />
                ) : item.status === "error" ? (
                  <AlertTriangle
                    className="h-3 w-3 text-[#B91C1C]"
                    aria-hidden="true"
                  />
                ) : (
                  <CheckCircle2
                    className="h-3 w-3 text-[#15803D]"
                    aria-hidden="true"
                  />
                )}
                <span className="font-mono font-medium text-[#1C1917]">
                  {item.tool}
                </span>
                <span className="text-[#57534E]">— {item.label}</span>
              </div>
              <div className="flex items-center gap-2 font-mono text-[10px]">
                {item.errorCode && (
                  <span className="rounded bg-red-50 px-1.5 py-0.5 text-[#B91C1C]">
                    {item.errorCode}
                  </span>
                )}
                {item.latencyMs !== undefined && (
                  <span className="text-[#57534E]">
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
