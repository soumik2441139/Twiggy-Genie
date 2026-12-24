import { useEffect } from "react";
import { History, RefreshCw, X } from "lucide-react";
import { useWorkspace } from "../state/workspace";
import { TERMINAL_ORDER_STATES, formatInr } from "../types/contracts";
import { OrderTrackerCard } from "./OrderTrackerCard";

interface OrdersDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function OrdersDrawer({ open, onClose }: OrdersDrawerProps) {
  const {
    orders,
    preferences,
    isStreaming,
    sendMessage,
    refreshAuthoritativeState,
  } = useWorkspace();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const activeOrders = orders.filter(
    (o) => !TERMINAL_ORDER_STATES.has(o.status)
  );
  const pastOrders = orders.filter((o) => TERMINAL_ORDER_STATES.has(o.status));

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-black/30"
      role="dialog"
      aria-modal="true"
      aria-labelledby="orders-drawer-title"
    >
      <div className="flex h-full w-full max-w-md flex-col bg-[#FAF8F5] shadow-xl">
        <div className="flex items-center justify-between border-b border-[#E7E2DB] bg-white px-5 py-4">
          <h2
            id="orders-drawer-title"
            className="text-base font-semibold text-[#1C1917]"
          >
            Orders &amp; Past Preferences
          </h2>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => void refreshAuthoritativeState()}
              aria-label="Refresh orders"
              className="rounded-lg p-1.5 text-[#57534E] hover:bg-[#F3EFE9]"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close orders"
              className="rounded-lg p-1.5 text-[#57534E] hover:bg-[#F3EFE9]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {preferences && preferences.sample_orders > 0 && (
            <div className="rounded-xl border border-[#EA580C]/30 bg-white p-3.5 text-xs space-y-2">
              <div className="flex items-center gap-1.5 font-semibold text-[#1C1917]">
                <History className="h-4 w-4 text-[#EA580C]" aria-hidden="true" />
                <span>
                  Past Delivered Preferences ({preferences.sample_orders} orders)
                </span>
              </div>
              {preferences.typical_total_minor != null && (
                <p className="text-[#57534E]">
                  Typical order total:{" "}
                  <span className="font-mono font-medium text-[#1C1917]">
                    {formatInr(preferences.typical_total_minor)}
                  </span>
                </p>
              )}
              <button
                type="button"
                disabled={isStreaming}
                onClick={() => {
                  onClose();
                  void sendMessage(
                    "Check if my usual dishes from past delivered orders are available now and suggest my usual."
                  );
                }}
                className="w-full rounded-lg bg-[#EA580C] px-3 py-2 text-xs font-semibold text-white hover:bg-[#C2410C] disabled:opacity-50"
              >
                Ask Genie for my usual (re-validated via MCP)
              </button>
            </div>
          )}

          <div className="space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-[#57534E]">
              Active Orders ({activeOrders.length})
            </h3>
            {activeOrders.length === 0 ? (
              <p className="rounded-xl border border-[#E7E2DB] bg-white p-4 text-xs text-[#57534E]">
                No active orders right now.
              </p>
            ) : (
              activeOrders.map((order) => (
                <OrderTrackerCard key={order.order_id} order={order} />
              ))
            )}
          </div>

          <div className="space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-[#57534E]">
              Previous Orders ({pastOrders.length})
            </h3>
            {pastOrders.length === 0 ? (
              <p className="rounded-xl border border-[#E7E2DB] bg-white p-4 text-xs text-[#57534E]">
                Completed and cancelled orders will appear here.
              </p>
            ) : (
              pastOrders.map((order) => (
                <OrderTrackerCard key={order.order_id} order={order} />
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
