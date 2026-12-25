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
      className="fixed inset-0 z-40 flex justify-end bg-[#1C1C18]/35"
      role="dialog"
      aria-modal="true"
      aria-labelledby="orders-drawer-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-md flex-col bg-[#FDF9F3] shadow-xl">
        <div className="flex items-center justify-between border-b border-[#DFC0B7]/80 bg-white px-5 py-4">
          <h2
            id="orders-drawer-title"
            className="font-editorial text-lg font-semibold text-[#1C1C18]"
          >
            Orders &amp; Past Preferences
          </h2>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => void refreshAuthoritativeState()}
              aria-label="Refresh orders"
              className="rounded-full p-2 text-[#58423B] hover:bg-[#F1EDE7]"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close orders"
              className="rounded-full p-2 text-[#58423B] hover:bg-[#F1EDE7]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {preferences && preferences.sample_orders > 0 && (
            <div className="space-y-2.5 rounded-[18px] border border-[#972B07]/30 bg-white p-4 text-xs">
              <div className="flex items-center gap-1.5 font-semibold text-[#1C1C18]">
                <History className="h-4 w-4 text-[#972B07]" aria-hidden="true" />
                <span>
                  Past Delivered Preferences ({preferences.sample_orders} orders)
                </span>
              </div>
              {preferences.typical_total_minor != null && (
                <p className="text-[#58423B]">
                  Typical order total:{" "}
                  <span className="font-concierge-mono font-medium text-[#1C1C18]">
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
                className="min-h-[40px] w-full rounded-full bg-[#972B07] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#B8431F] disabled:opacity-50"
              >
                Ask Genie for My Usual (MCP Re-Validated)
              </button>
            </div>
          )}

          <div className="space-y-2.5">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#58423B]">
              Active Orders ({activeOrders.length})
            </h3>
            {activeOrders.length === 0 ? (
              <p className="rounded-[16px] border border-[#DFC0B7]/75 bg-white p-4 text-xs text-[#58423B]">
                No active orders right now.
              </p>
            ) : (
              activeOrders.map((order) => (
                <OrderTrackerCard key={order.order_id} order={order} />
              ))
            )}
          </div>

          <div className="space-y-2.5">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#58423B]">
              Previous Orders ({pastOrders.length})
            </h3>
            {pastOrders.length === 0 ? (
              <p className="rounded-[16px] border border-[#DFC0B7]/75 bg-white p-4 text-xs text-[#58423B]">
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
