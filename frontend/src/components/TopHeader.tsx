import {
  ClipboardList,
  LogOut,
  MapPin,
  ShoppingBag,
  SlidersHorizontal,
  Utensils,
} from "lucide-react";
import { useAuth } from "../state/auth";
import { useWorkspace } from "../state/workspace";
import {
  TERMINAL_ORDER_STATES,
  formatInr,
  formatRupees,
} from "../types/contracts";

interface TopHeaderProps {
  onOpenProfile: () => void;
  onOpenOrders: () => void;
  onOpenMobileCart: () => void;
}

export function TopHeader({
  onOpenProfile,
  onOpenOrders,
  onOpenMobileCart,
}: TopHeaderProps) {
  const { profile, logout } = useAuth();
  const { cart, orders } = useWorkspace();

  const activeOrderCount = orders.filter(
    (o) => !TERMINAL_ORDER_STATES.has(o.status)
  ).length;
  const cartItemCount =
    cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;

  return (
    <header className="sticky top-0 z-20 border-b border-[#E7E2DB] bg-white/95 backdrop-blur-xs">
      <div className="mx-auto flex max-w-7xl items-center justify-between gap-2 px-3 py-2.5 sm:px-5">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#EA580C] text-white">
            <Utensils className="h-4 w-4" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-tight text-[#1C1917]">
                Twiggy Genie
              </span>
              {profile && (
                <span className="hidden items-center gap-1 rounded-full bg-[#F3EFE9] px-2 py-0.5 text-[11px] font-medium text-[#57534E] sm:inline-flex">
                  <MapPin className="h-3 w-3 text-[#EA580C]" aria-hidden="true" />
                  {profile.city}
                </span>
              )}
            </div>
            {profile && (
              <p className="hidden truncate text-[11px] text-[#57534E] md:block">
                Diet: <strong className="font-medium capitalize">{profile.diet}</strong>
                {" · "}
                Budget: <strong className="font-medium">{formatRupees(profile.budget)}</strong>
                {profile.allergens.length > 0 && (
                  <>
                    {" · "}
                    No{" "}
                    <strong className="font-medium text-[#B91C1C]">
                      {profile.allergens.join(", ")}
                    </strong>
                  </>
                )}
              </p>
            )}
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
          <button
            type="button"
            onClick={onOpenMobileCart}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E2DB] bg-[#FAF8F5] px-2.5 py-1.5 text-xs font-medium text-[#1C1917] hover:bg-[#F3EFE9] lg:hidden"
            aria-label={`Open cart, ${cartItemCount} items`}
          >
            <ShoppingBag className="h-3.5 w-3.5 text-[#EA580C]" aria-hidden="true" />
            <span>{cartItemCount}</span>
            {cart && cart.total_minor > 0 && (
              <span className="font-mono text-[11px] text-[#57534E]">
                {formatInr(cart.total_minor)}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={onOpenOrders}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E2DB] bg-white px-2.5 py-1.5 text-xs font-medium text-[#1C1917] hover:bg-[#F3EFE9]"
          >
            <ClipboardList className="h-3.5 w-3.5 text-[#57534E]" aria-hidden="true" />
            <span className="hidden sm:inline">Orders</span>
            {activeOrderCount > 0 && (
              <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[#EA580C] px-1 text-[10px] font-semibold text-white">
                {activeOrderCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={onOpenProfile}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E2DB] bg-white px-2.5 py-1.5 text-xs font-medium text-[#1C1917] hover:bg-[#F3EFE9]"
          >
            <SlidersHorizontal
              className="h-3.5 w-3.5 text-[#57534E]"
              aria-hidden="true"
            />
            <span className="hidden sm:inline">Preferences</span>
          </button>

          <button
            type="button"
            onClick={() => void logout()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E2DB] bg-white px-2.5 py-1.5 text-xs font-medium text-[#57534E] hover:bg-[#F3EFE9] hover:text-[#1C1917]"
            aria-label="Sign out"
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden md:inline">Sign out</span>
          </button>
        </div>
      </div>
    </header>
  );
}
