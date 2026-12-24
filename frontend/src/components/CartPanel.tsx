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
  const hasItems = Boolean(cart && cart.items.length > 0);

  return (
    <aside
      aria-label="Live cart and active order tracking"
      className="flex h-full flex-col gap-4 overflow-y-auto p-4"
    >
      <div className="rounded-2xl border border-[#E7E2DB] bg-white p-4">
        <div className="flex items-center justify-between gap-2 border-b border-[#E7E2DB] pb-3">
          <div className="flex items-center gap-2">
            <ShoppingBag className="h-4 w-4 text-[#EA580C]" aria-hidden="true" />
            <h2 className="text-sm font-semibold text-[#1C1917]">Live Cart</h2>
            {cart && (
              <span className="rounded bg-[#F3EFE9] px-1.5 py-0.5 font-mono text-[10px] text-[#57534E]">
                v{cart.version}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={() => void refreshAuthoritativeState()}
            className="rounded-lg p-1 text-[#57534E] hover:bg-[#F3EFE9] hover:text-[#1C1917]"
            aria-label="Refresh authoritative cart"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>

        {!hasItems ? (
          <div className="py-8 text-center">
            <p className="text-xs font-medium text-[#1C1917]">
              Your cart is empty
            </p>
            <p className="mt-1 text-[11px] text-[#57534E]">
              Ask Genie to search restaurants or add dishes—your cart syncs
              automatically from MCP.
            </p>
          </div>
        ) : (
          <div className="mt-3 space-y-3">
            {cart?.restaurant && (
              <div className="flex items-center justify-between gap-2 text-xs">
                <div>
                  <p className="font-semibold text-[#1C1917]">
                    {cart.restaurant.name}
                  </p>
                  <p className="text-[11px] text-[#57534E]">
                    {cart.restaurant.cuisine} · {cart.restaurant.city}
                  </p>
                </div>
                {cart.eta_minutes != null && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[#F3EFE9] px-2 py-0.5 text-[11px] text-[#57534E]">
                    <Clock className="h-3 w-3" aria-hidden="true" />
                    {cart.eta_minutes}m
                  </span>
                )}
              </div>
            )}

            <ul className="divide-y divide-[#E7E2DB]">
              {cart?.items.map((item) => (
                <li
                  key={item.dish_id}
                  className="flex items-center justify-between gap-2 py-2.5 text-xs"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-[#1C1917]">
                      {item.name}
                    </p>
                    <p className="font-mono text-[11px] text-[#57534E]">
                      {formatInr(item.price_minor)} each
                    </p>
                  </div>

                  {/* Route cart mutations through Genie to preserve conversational constraints */}
                  <div className="flex shrink-0 items-center gap-1">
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
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-[#E7E2DB] bg-[#FAF8F5] text-[#1C1917] hover:bg-[#F3EFE9] disabled:opacity-50"
                    >
                      <Minus className="h-3 w-3" aria-hidden="true" />
                    </button>
                    <span className="w-6 text-center font-mono text-xs font-medium">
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
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-[#E7E2DB] bg-[#FAF8F5] text-[#1C1917] hover:bg-[#F3EFE9] disabled:opacity-50"
                    >
                      <Plus className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </div>
                </li>
              ))}
            </ul>

            {cart && cart.warnings.length > 0 && (
              <div className="space-y-1">
                {cart.warnings.map((w, idx) => (
                  <div
                    key={`${w.code}_${idx}`}
                    className="flex items-start gap-1.5 rounded-lg border border-[#B45309]/30 bg-amber-50 px-2.5 py-1.5 text-[11px] text-[#B45309]"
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

            <div className="space-y-1 border-t border-[#E7E2DB] pt-2.5 text-xs">
              <div className="flex items-center justify-between font-semibold text-[#1C1917]">
                <span>Authoritative Total</span>
                <span className="font-mono">
                  {formatInr(cart?.total_minor ?? 0)}
                </span>
              </div>
              {profile && (
                <div className="flex items-center justify-between text-[11px] text-[#57534E]">
                  <span>Profile budget cap</span>
                  <span className="font-mono">{formatRupees(profile.budget)}</span>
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
                className="flex-1 rounded-xl bg-[#EA580C] px-3 py-2 text-xs font-semibold text-white hover:bg-[#C2410C] disabled:opacity-50"
              >
                {pendingConfirmation ? "Refresh Preview" : "Preview Order"}
              </button>
              <button
                type="button"
                disabled={isStreaming}
                onClick={() => void sendMessage("Clear my cart.")}
                aria-label="Clear cart"
                className="inline-flex items-center justify-center rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-2.5 py-2 text-[#57534E] hover:bg-[#F3EFE9] hover:text-[#B91C1C] disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        )}
      </div>

      {activeOrders.length > 0 && (
        <div className="space-y-2">
          <h2 className="px-1 text-xs font-semibold uppercase tracking-wide text-[#57534E]">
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
