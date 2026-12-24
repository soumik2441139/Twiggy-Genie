import { CheckCircle2, Clock, Package, XCircle } from "lucide-react";
import { useWorkspace } from "../state/workspace";
import {
  CANCELLABLE_ORDER_STATES,
  formatInr,
  type OrderStatus,
  type OrderView,
} from "../types/contracts";

const STEPS: { key: OrderStatus; label: string }[] = [
  { key: "PLACED", label: "Placed" },
  { key: "ACCEPTED", label: "Accepted" },
  { key: "PREPARING", label: "Preparing" },
  { key: "OUT_FOR_DELIVERY", label: "On the way" },
  { key: "DELIVERED", label: "Delivered" },
];

interface OrderTrackerCardProps {
  order: OrderView;
  compact?: boolean;
}

export function OrderTrackerCard({
  order,
  compact = false,
}: OrderTrackerCardProps) {
  const { cancelOrder, cancellingOrderId } = useWorkspace();
  const isCancelled = order.status === "CANCELLED";
  const isDelivered = order.status === "DELIVERED";
  const canCancel = CANCELLABLE_ORDER_STATES.has(order.status);
  const currentIdx = STEPS.findIndex((s) => s.key === order.status);

  return (
    <div className="rounded-xl border border-[#E7E2DB] bg-white p-3.5 text-xs">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            {isCancelled ? (
              <XCircle className="h-4 w-4 text-[#B91C1C]" aria-hidden="true" />
            ) : isDelivered ? (
              <CheckCircle2
                className="h-4 w-4 text-[#15803D]"
                aria-hidden="true"
              />
            ) : (
              <Package className="h-4 w-4 text-[#EA580C]" aria-hidden="true" />
            )}
            <span className="truncate font-semibold text-[#1C1917]">
              {order.restaurant_name}
            </span>
          </div>
          <p className="mt-0.5 font-mono text-[10px] text-[#57534E]">
            Order #{order.order_id.slice(0, 8)} · {order.status.replace(/_/g, " ")}
          </p>
        </div>
        <span className="shrink-0 font-mono font-semibold text-[#1C1917]">
          {formatInr(order.total_minor)}
        </span>
      </div>

      {!isCancelled ? (
        <ol
          className="mt-3 grid grid-cols-5 gap-1"
          aria-label="Order delivery progress"
        >
          {STEPS.map((step, idx) => {
            const done = idx <= currentIdx;
            return (
              <li key={step.key} className="space-y-1">
                <div
                  className={`h-1.5 rounded-full ${
                    done ? "bg-[#EA580C]" : "bg-[#E7E2DB]"
                  }`}
                />
                <span
                  className={`block truncate text-[10px] ${
                    done ? "font-medium text-[#1C1917]" : "text-[#57534E]/70"
                  }`}
                >
                  {step.label}
                </span>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="mt-2 rounded-lg bg-red-50 px-2.5 py-1.5 text-[11px] text-[#B91C1C]">
          This order was cancelled.
        </p>
      )}

      {!compact && order.items.length > 0 && (
        <ul className="mt-2.5 space-y-0.5 border-t border-[#E7E2DB] pt-2 text-[11px] text-[#57534E]">
          {order.items.map((item) => (
            <li key={item.dish_id} className="flex justify-between gap-2">
              <span className="truncate">
                {item.name} × {item.quantity}
              </span>
              <span className="font-mono">
                {formatInr(item.unit_price_minor * item.quantity)}
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-[#E7E2DB] pt-2 text-[10px] text-[#57534E]">
        <span className="inline-flex items-center gap-1">
          <Clock className="h-3 w-3" aria-hidden="true" />
          {order.eta_minutes != null ? `ETA ~${order.eta_minutes}m · ` : ""}
          Simulated backend lifecycle
        </span>

        {canCancel && (
          <button
            type="button"
            disabled={cancellingOrderId === order.order_id}
            onClick={() => void cancelOrder(order.order_id)}
            className="rounded-md border border-[#B91C1C]/30 bg-white px-2 py-1 text-[11px] font-medium text-[#B91C1C] hover:bg-red-50 disabled:opacity-50"
          >
            {cancellingOrderId === order.order_id
              ? "Cancelling…"
              : "Cancel order"}
          </button>
        )}
      </div>
    </div>
  );
}
