import {
  AlertTriangle,
  Clock,
  Minus,
  Plus,
  RefreshCw,
  ShoppingBag,
  Trash2,
} from "lucide-react";
import { useAuth } from "../state/auth";
import { useWorkspace } from "../state/workspace";
import {
  TERMINAL_ORDER_STATES,
  formatInr,
  formatRupees,
} from "../types/contracts";
import { OrderTrackerCard } from "./OrderTrackerCard";

export function CartPanel() {
  const { profile } = useAuth();
  const {
    cart,
    orders,
    pendingConfirmation,
    isStreaming,
    sendMessage,
    refreshAuthoritativeState,
  } = useWorkspace();

  const activeOrders = orders.filter(
    (o) => !TERMINAL_ORDER_STATES.has(o.status)
  );
  const hasItems = Boolean(cart && Array.isArray(cart.items) && cart.items.length > 0);
  const totalItemCount = (cart?.items ?? []).reduce(
    (sum, item) => sum + item.quantity,
    0
  );

  return (
    <aside
      aria-label="Your Order and live tracking"
      className="flex h-full flex-col gap-4 overflow-y-auto bg-[#F7F3ED]/60 p-4 sm:p-5"
    >
      {/* Concept A · Editorial Desktop Live Cart ("Your Order") */}
      <div className="rounded-[20px] border border-[#DFC0B7]/85 bg-white p-5">
        <div className="flex items-center justify-between gap-2 border-b border-[#DFC0B7]/65 pb-3.5">
          <div className="flex items-center gap-2">
            <ShoppingBag className="h-4 w-4 text-[#972B07]" aria-hidden="true" />
            <h2 className="font-editorial text-base font-semibold text-[#1C1C18]">
              Your Order
            </h2>
            <span className="rounded-full bg-[#F1EDE7] px-2.5 py-0.5 text-[11px] font-medium text-[#58423B]">
              {totalItemCount > 0
                ? `${totalItemCount} ${totalItemCount === 1 ? "item" : "items"}`
                : "Empty"}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void refreshAuthoritativeState()}
            className="rounded-full p-1.5 text-[#58423B] transition-colors hover:bg-[#F1EDE7] hover:text-[#1C1C18]"
            aria-label="Refresh authoritative cart"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>

        {!hasItems ? (
          <div className="py-10 text-center">
            <p className="font-editorial text-sm font-semibold text-[#1C1C18]">
              Your table is empty
            </p>
            <p className="mt-1.5 text-xs leading-relaxed text-[#58423B]">
              Ask Genie to explore dishes—items added via MCP sync here
              automatically with authoritative prices.
            </p>
          </div>
        ) : (
          <div className="mt-4 space-y-4">
            {cart?.restaurant && (
              <div className="flex items-start justify-between gap-2 text-xs">
                <div>
                  <p className="font-editorial text-sm font-semibold text-[#1C1C18]">
                    {cart.restaurant.name}
                  </p>
                  <p className="text-[11px] text-[#58423B]">
                    {cart.restaurant.cuisine} · {cart.restaurant.city}
                  </p>
                </div>
                {cart.eta_minutes != null && (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-[#F1EDE7] px-2.5 py-0.5 text-[11px] font-medium text-[#58423B]">
                    <Clock className="h-3 w-3 text-[#972B07]" aria-hidden="true" />
                    {cart.eta_minutes} min
                  </span>
                )}
              </div>
            )}

            <ul className="divide-y divide-[#DFC0B7]/55">
              {cart?.items.map((item) => (
                <li
                  key={item.dish_id}
                  className="flex items-center justify-between gap-2.5 py-3 text-xs"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-[#1C1C18]">
                      {item.name}
                    </p>
                    <p className="font-concierge-mono text-[11px] text-[#58423B]">
                      {formatInr(item.price_minor)} each
                    </p>
                  </div>

                  {/* Route cart mutations through Genie to preserve conversational constraints */}
                  <div className="flex shrink-0 items-center gap-1 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] p-0.5">
                    <button
                      type="button"
                      disabled={isStreaming}
                      aria-label={`Decrease quantity of ${item.name}`}
                      onClick={() =>
                        void sendMessage(
                          item.quantity <= 1
                            ? `Remove ${item.name} (dish_id ${item.dish_id}) from my cart.`
                            : `Set quantity of ${item.name} (dish_id ${item.dish_id}) to ${item.quantity - 1}.`
                        )
                      }
                      className="inline-flex h-7 w-7 items-center justify-center rounded-full text-[#1C1C18] hover:bg-[#F1EDE7] disabled:opacity-50"
                    >
                      <Minus className="h-3 w-3" aria-hidden="true" />
                    </button>
                    <span className="font-concierge-mono w-5 text-center text-xs font-medium">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={isStreaming || item.quantity >= 20}
                      aria-label={`Increase quantity of ${item.name}`}
                      onClick={() =>
                        void sendMessage(
                          `Set quantity of ${item.name} (dish_id ${item.dish_id}) to ${item.quantity + 1}.`
                        )
                      }
                      className="inline-flex h-7 w-7 items-center justify-center rounded-full text-[#1C1C18] hover:bg-[#F1EDE7] disabled:opacity-50"
                    >
                      <Plus className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </div>
                </li>
              ))}
            </ul>

            {cart && cart.warnings.length > 0 && (
              <div className="space-y-1.5">
                {cart.warnings.map((w, idx) => (
                  <div
                    key={`${w.code}_${idx}`}
                    className="flex items-start gap-2 rounded-[12px] border border-[#BA1A1A]/25 bg-[#FFDAD6]/55 px-3 py-2 text-[11px] text-[#93000A]"
                  >
                    <AlertTriangle
                      className="mt-0.5 h-3.5 w-3.5 shrink-0"
                      aria-hidden="true"
                    />
                    <span>{w.message}</span>
                  </div>
                ))}
              </div>
            )}

            <div className="space-y-1.5 border-t border-[#DFC0B7]/65 pt-3 text-xs">
              <div className="flex items-center justify-between font-semibold text-[#1C1C18]">
                <span>Authoritative Total</span>
                <span className="font-concierge-mono text-sm">
                  {formatInr(cart?.total_minor ?? 0)}
                </span>
              </div>
              {profile && (
                <div className="flex items-center justify-between text-[11px] text-[#58423B]">
                  <span>Profile budget cap</span>
                  <span className="font-concierge-mono">
                    {formatRupees(profile.budget)}
                  </span>
                </div>
              )}
            </div>

            <div className="flex gap-2 pt-1">
              <button
                type="button"
                disabled={isStreaming}
                onClick={() =>
                  void sendMessage("Show me the order preview for my current cart.")
                }
                className="min-h-[42px] flex-1 rounded-full bg-[#972B07] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#B8431F] disabled:opacity-50"
              >
                {pendingConfirmation ? "Refresh Order Preview" : "Review Order"}
              </button>
              <button
                type="button"
                disabled={isStreaming}
                onClick={() => void sendMessage("Clear my cart.")}
                aria-label="Clear cart"
                className="inline-flex min-h-[42px] w-[42px] items-center justify-center rounded-full border border-[#DFC0B7] bg-[#FDF9F3] text-[#58423B] transition-colors hover:bg-[#FFDAD6] hover:text-[#93000A] disabled:opacity-50"
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          </div>
        )}
      </div>

      {activeOrders.length > 0 && (
        <div className="space-y-2.5">
          <h2 className="px-1 text-[11px] font-semibold uppercase tracking-wider text-[#58423B]">
            Live Order Tracking ({activeOrders.length})
          </h2>
          {activeOrders.map((order) => (
            <OrderTrackerCard key={order.order_id} order={order} compact />
          ))}
        </div>
      )}
    </aside>
  );
}
