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

function formatOrderDateTime(iso: string | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(d);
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
  const placedAtLabel = formatOrderDateTime(order.created_at);
  const terminalEntry =
    isDelivered || isCancelled
      ? [...(order.history ?? [])]
          .reverse()
          .find((entry) => entry.status === order.status)
      : undefined;
  const completedAtLabel = formatOrderDateTime(terminalEntry?.at);

  return (
    <article className="rounded-[18px] border border-[#DFC0B7]/85 bg-white p-4 text-xs">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            {isCancelled ? (
              <XCircle className="h-4 w-4 text-[#BA1A1A]" aria-hidden="true" />
            ) : isDelivered ? (
              <CheckCircle2
                className="h-4 w-4 text-[#3A684C]"
                aria-hidden="true"
              />
            ) : (
              <Package className="h-4 w-4 text-[#972B07]" aria-hidden="true" />
            )}
            <span className="font-editorial truncate text-sm font-semibold text-[#1C1C18]">
              {order.restaurant_name}
            </span>
          </div>
          <p className="font-concierge-mono mt-0.5 text-[10px] text-[#58423B]">
            #{order.order_id.slice(0, 8)} · {order.status.replace(/_/g, " ")}
          </p>
          {placedAtLabel && (
            <p className="mt-0.5 text-[10px] text-[#58423B]/90">
              Ordered {placedAtLabel}
              {completedAtLabel && completedAtLabel !== placedAtLabel
                ? ` · ${isDelivered ? "Delivered" : "Cancelled"} ${completedAtLabel}`
                : ""}
            </p>
          )}
        </div>
        <span className="font-concierge-mono shrink-0 text-xs font-semibold text-[#1C1C18]">
          {formatInr(order.total_minor)}
        </span>
      </div>

      {!isCancelled ? (
        <ol
          className="mt-3.5 grid grid-cols-5 gap-1.5"
          aria-label="Order delivery progress"
        >
          {STEPS.map((step, idx) => {
            const done = idx <= currentIdx;
            return (
              <li key={step.key} className="space-y-1">
                <div
                  className={`h-1.5 rounded-full ${
                    done
                      ? isDelivered
                        ? "bg-[#3A684C]"
                        : "bg-[#972B07]"
                      : "bg-[#E6E2DC]"
                  }`}
                />
                <span
                  className={`block truncate text-[10px] ${
                    done ? "font-medium text-[#1C1C18]" : "text-[#58423B]/70"
                  }`}
                >
                  {step.label}
                </span>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="mt-2.5 rounded-lg bg-[#FFDAD6]/60 px-3 py-1.5 text-[11px] text-[#93000A]">
          This order was cancelled.
        </p>
      )}

      {!compact && order.items.length > 0 && (
        <ul className="mt-3 space-y-1 border-t border-[#DFC0B7]/60 pt-2.5 text-[11px] text-[#58423B]">
          {order.items.map((item) => (
            <li key={item.dish_id} className="flex justify-between gap-2">
              <span className="truncate">
                {item.quantity} × {item.name}
              </span>
              <span className="font-concierge-mono">
                {formatInr(item.unit_price_minor * item.quantity)}
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#DFC0B7]/60 pt-2.5 text-[10px] text-[#58423B]">
        <span className="inline-flex items-center gap-1">
          <Clock className="h-3 w-3 text-[#972B07]" aria-hidden="true" />
          {order.eta_minutes != null ? `ETA ~${order.eta_minutes}m · ` : ""}
          Simulated backend lifecycle
        </span>

        {canCancel && (
          <button
            type="button"
            disabled={cancellingOrderId === order.order_id}
            onClick={() => void cancelOrder(order.order_id)}
            className="rounded-full border border-[#BA1A1A]/35 bg-white px-3 py-1 text-[11px] font-medium text-[#BA1A1A] transition-colors hover:bg-[#FFDAD6]/50 disabled:opacity-50"
          >
            {cancellingOrderId === order.order_id
              ? "Cancelling…"
              : "Cancel order"}
          </button>
        )}
      </div>
    </article>
  );
}
