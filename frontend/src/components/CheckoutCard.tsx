import { AlertTriangle, CheckCircle2, Clock, ShieldAlert } from "lucide-react";
import { useWorkspace, type PendingConfirmation } from "../state/workspace";
import { formatInr } from "../types/contracts";

interface CheckoutCardProps {
  confirmation: PendingConfirmation;
}

export function CheckoutCard({ confirmation }: CheckoutCardProps) {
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
      <div className="mt-2 rounded-xl border border-[#E7E2DB] bg-[#F3EFE9]/60 px-3 py-2 text-xs text-[#57534E]">
        Previous order preview ({formatInr(totalMinor)}) is no longer active.
      </div>
    );
  }

  return (
    <div
      className={`mt-3 rounded-xl border p-4 ${
        isSecondStage
          ? "border-[#B45309] bg-amber-50/70"
          : "border-[#EA580C]/40 bg-[#FAF8F5]"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          {isSecondStage ? (
            <ShieldAlert
              className="h-4 w-4 shrink-0 text-[#B45309]"
              aria-hidden="true"
            />
          ) : (
            <CheckCircle2
              className="h-4 w-4 shrink-0 text-[#EA580C]"
              aria-hidden="true"
            />
          )}
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-[#1C1917]">
              {isSecondStage
                ? "Step 2 of 2 · High-Value Second Confirmation (> ₹2,000)"
                : "Order Preview · Explicit Confirmation Required"}
            </p>
            {cart?.restaurant && (
              <p className="text-xs text-[#57534E]">
                {cart.restaurant.name} · {cart.restaurant.city}
              </p>
            )}
          </div>
        </div>
        <span className="font-mono text-sm font-semibold text-[#1C1917]">
          {formatInr(totalMinor)}
        </span>
      </div>

      {cart && cart.items.length > 0 && (
        <ul className="mt-3 space-y-1 border-t border-[#E7E2DB] pt-2.5 text-xs">
          {cart.items.map((item) => (
            <li
              key={item.dish_id}
              className="flex items-center justify-between gap-2 text-[#1C1917]"
            >
              <span>
                {item.name}{" "}
                <span className="text-[#57534E]">× {item.quantity}</span>
              </span>
              <span className="font-mono text-[#57534E]">
                {formatInr(item.line_total_minor)}
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-2.5 flex flex-wrap items-center gap-3 text-[11px] text-[#57534E]">
        {cart?.eta_minutes != null && (
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3 w-3" aria-hidden="true" />
            ETA ~{cart.eta_minutes} mins
          </span>
        )}
        <span className="font-mono">
          Ref: {confirmation.confirmationId.slice(0, 12)}…
        </span>
      </div>

      {isSecondStage && (
        <div className="mt-2.5 flex items-start gap-2 rounded-lg border border-[#B45309]/30 bg-white px-3 py-2 text-xs text-[#B45309]">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>
            This order exceeds ₹2,000 ({formatInr(totalMinor)}). Please confirm a
            second time to authorize placement.
          </span>
        </div>
      )}

      <div className="mt-3.5 flex flex-wrap items-center gap-2">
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
          className={`rounded-lg px-3.5 py-2 text-xs font-semibold text-white transition-colors disabled:opacity-50 ${
            isSecondStage
              ? "bg-[#B45309] hover:bg-amber-800"
              : "bg-[#EA580C] hover:bg-[#C2410C]"
          }`}
        >
          {isSecondStage
            ? `Confirm High-Value Order (${formatInr(totalMinor)})`
            : confirmation.requiresHighValueApproval
              ? "Step 1: Confirm Preview"
              : `Confirm & Place Order (${formatInr(totalMinor)})`}
        </button>

        <button
          type="button"
          disabled={isStreaming}
          onClick={() =>
            void sendMessage("Wait, do not place the order yet. Let me review my cart.")
          }
          className="rounded-lg border border-[#E7E2DB] bg-white px-3 py-2 text-xs font-medium text-[#57534E] hover:bg-[#F3EFE9] hover:text-[#1C1917] disabled:opacity-50"
        >
          Review / Cancel
        </button>
      </div>
    </div>
  );
}
