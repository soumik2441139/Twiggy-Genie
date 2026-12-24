import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  MapPin,
  ShieldAlert,
} from "lucide-react";
import { useAuth } from "../state/auth";
import { useWorkspace, type PendingConfirmation } from "../state/workspace";
import { formatInr } from "../types/contracts";

interface CheckoutCardProps {
  confirmation: PendingConfirmation;
}

export function CheckoutCard({ confirmation }: CheckoutCardProps) {
  const { profile } = useAuth();
  const { cart, isStreaming, pendingConfirmation, sendMessage } = useWorkspace();

  const isActive =
    pendingConfirmation?.confirmationId === confirmation.confirmationId &&
    pendingConfirmation?.stage === confirmation.stage;

  const isSecondStage =
    confirmation.requiresHighValueApproval &&
    confirmation.stage === "second_high_value_confirmation";

  const totalMinor =
    confirmation.totalMinor > 0
      ? confirmation.totalMinor
      : (cart?.total_minor ?? 0);

  if (!isActive) {
    return (
      <div className="mt-3 rounded-[14px] border border-[#DFC0B7]/70 bg-[#F7F3ED] px-3.5 py-2.5 text-xs text-[#58423B]">
        Previous order preview (
        <span className="font-concierge-mono">{formatInr(totalMinor)}</span>) is
        no longer active.
      </div>
    );
  }

  return (
    <article
      className={`mt-4 rounded-[18px] border p-5 shadow-xs ${
        isSecondStage
          ? "border-[#BA1A1A]/50 bg-[#FFDAD6]/30"
          : "border-[#DFC0B7] bg-[#FDF9F3]"
      }`}
    >
      <header className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2.5">
          {isSecondStage ? (
            <ShieldAlert
              className="mt-0.5 h-5 w-5 shrink-0 text-[#BA1A1A]"
              aria-hidden="true"
            />
          ) : (
            <CheckCircle2
              className="mt-0.5 h-5 w-5 shrink-0 text-[#972B07]"
              aria-hidden="true"
            />
          )}
          <div>
            <h3 className="font-editorial text-base font-semibold text-[#1C1C18]">
              {isSecondStage
                ? "Step 2 of 2 · High-Value Confirmation"
                : "Order Preview"}
            </h3>
            <p className="text-xs text-[#58423B]">
              {isSecondStage
                ? "Order exceeds ₹2,000 · Explicit second approval required"
                : "Not yet placed · Confirm to send to kitchen"}
            </p>
          </div>
        </div>
        <span className="font-concierge-mono text-base font-semibold text-[#1C1C18]">
          {formatInr(totalMinor)}
        </span>
      </header>

      {cart?.restaurant && (
        <div className="mt-3.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[#58423B]">
          <span className="font-medium text-[#1C1C18]">
            {cart.restaurant.name} · {cart.restaurant.city}
          </span>
          {profile?.address && (
            <span className="inline-flex items-center gap-1">
              <MapPin className="h-3 w-3 text-[#972B07]" aria-hidden="true" />
              {profile.address}
            </span>
          )}
          {cart.eta_minutes != null && (
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3 w-3 text-[#972B07]" aria-hidden="true" />
              ETA ~{cart.eta_minutes} min
            </span>
          )}
        </div>
      )}

      {cart && cart.items.length > 0 && (
        <ul className="mt-3 space-y-1.5 border-t border-[#DFC0B7]/70 pt-3 text-xs">
          {cart.items.map((item) => (
            <li
              key={item.dish_id}
              className="flex items-center justify-between gap-2 text-[#1C1C18]"
            >
              <span>
                {item.quantity} × {item.name}
              </span>
              <span className="font-concierge-mono text-[#58423B]">
                {formatInr(item.line_total_minor)}
              </span>
            </li>
          ))}
        </ul>
      )}

      <p className="font-concierge-mono mt-2.5 text-[10px] text-[#58423B]">
        Snapshot ref: {confirmation.confirmationId.slice(0, 14)}…
      </p>

      {isSecondStage && (
        <div className="mt-3 flex items-start gap-2 rounded-[12px] border border-[#BA1A1A]/30 bg-white px-3.5 py-2.5 text-xs text-[#93000A]">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            This order totals{" "}
            <strong className="font-concierge-mono">
              {formatInr(totalMinor)}
            </strong>{" "}
            (above ₹2,000). Click below to confirm a second time and authorize
            placement.
          </span>
        </div>
      )}

      <footer className="mt-4 flex flex-wrap items-center gap-2.5 border-t border-[#DFC0B7]/70 pt-3.5">
        <button
          type="button"
          disabled={isStreaming}
          onClick={() =>
            void sendMessage(
              isSecondStage
                ? `Yes, I confirm this high-value order of ${formatInr(totalMinor)}. Place the order now.`
                : "Yes, confirm and place the order.",
              { approvedConfirmationId: confirmation.confirmationId }
            )
          }
          className={`min-h-[44px] rounded-full px-5 py-2 text-xs font-semibold text-white transition-colors disabled:opacity-50 ${
            isSecondStage
              ? "bg-[#BA1A1A] hover:bg-[#93000A]"
              : "bg-[#972B07] hover:bg-[#B8431F]"
          }`}
        >
          {isSecondStage
            ? `Confirm High-Value Order · ${formatInr(totalMinor)}`
            : confirmation.requiresHighValueApproval
              ? "Step 1: Confirm Preview"
              : `Confirm & Place Order · ${formatInr(totalMinor)}`}
        </button>

        <button
          type="button"
          disabled={isStreaming}
          onClick={() =>
            void sendMessage(
              "Wait, do not place the order yet. Let me review my cart."
            )
          }
          className="min-h-[44px] rounded-full border border-[#DFC0B7] bg-white px-4 py-2 text-xs font-medium text-[#58423B] transition-colors hover:bg-[#F1EDE7] hover:text-[#1C1C18] disabled:opacity-50"
        >
          Edit Order
        </button>
      </footer>
    </article>
  );
}
