import {
  ClipboardList,
  LogOut,
  MapPin,
  MessageSquare,
  ShieldCheck,
  ShoppingBag,
  SlidersHorizontal,
  Users,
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
  onOpenChats: () => void;
  onOpenProfile: () => void;
  onOpenOrders: () => void;
  onOpenGroup: () => void;
  onOpenMobileCart: () => void;
}

export function TopHeader({
  onOpenChats,
  onOpenProfile,
  onOpenOrders,
  onOpenGroup,
  onOpenMobileCart,
}: TopHeaderProps) {
  const { profile, logout } = useAuth();
  const { cart, orders } = useWorkspace();

  const activeOrderCount = orders.filter(
    (o) => !TERMINAL_ORDER_STATES.has(o.status)
  ).length;
  const cartItemCount =
    (cart?.items ?? []).reduce((sum, item) => sum + item.quantity, 0);

  return (
    <header className="sticky top-0 z-20 border-b border-[#DFC0B7]/75 bg-[#FDF9F3]/95 backdrop-blur-xs">
      <div className="mx-auto flex max-w-[1360px] items-center justify-between gap-2 px-3 py-2.5 sm:px-6">
        <div className="flex min-w-0 items-center gap-2 sm:gap-3">
          <span
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#972B07] text-white"
            title="Twiggy Genie"
          >
            <Utensils className="h-4 w-4" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="font-editorial hidden truncate text-base font-semibold tracking-tight text-[#1C1C18] sm:inline">
                Twiggy Genie
              </span>
              {profile && (
                <span className="hidden items-center gap-1 rounded-full bg-[#F1EDE7] px-2.5 py-0.5 text-[11px] font-medium text-[#58423B] sm:inline-flex">
                  <MapPin className="h-3 w-3 text-[#972B07]" aria-hidden="true" />
                  {profile.city}
                </span>
              )}
              {profile && (
                <span
                  className={`hidden items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium md:inline-flex ${
                    profile.diet === "nonveg"
                      ? "bg-[#FFDAD6] text-[#93000A]"
                      : profile.diet === "eggetarian"
                        ? "bg-[#FDE6B8] text-[#7A4A00]"
                        : "bg-[#B9EBC8] text-[#1E462E]"
                  }`}
                >
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  {profile.diet === "nonveg"
                    ? "Non-Veg"
                    : profile.diet === "jain"
                      ? "Jain"
                      : profile.diet === "eggetarian"
                        ? "Eggetarian"
                        : "Veg"}
                  {profile.allergens.length > 0
                    ? ` · No ${profile.allergens.join(", ")}`
                    : ""}
                </span>
              )}
            </div>
            {profile && (
              <p className="hidden truncate text-[11px] text-[#58423B] lg:block">
                Default budget:{" "}
                <span className="font-concierge-mono font-medium text-[#1C1C18]">
                  {formatRupees(profile.budget)}
                </span>
              </p>
            )}
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1 sm:gap-2">
          <button
            type="button"
            onClick={onOpenMobileCart}
            className="inline-flex min-h-[38px] items-center gap-1 rounded-full border border-[#DFC0B7] bg-white px-2.5 py-1.5 text-xs font-medium text-[#1C1C18] hover:bg-[#F7F3ED] sm:gap-1.5 sm:px-3 lg:hidden"
            aria-label={`Open cart, ${cartItemCount} items`}
          >
            <ShoppingBag className="h-3.5 w-3.5 text-[#972B07]" aria-hidden="true" />
            <span className="font-concierge-mono">{cartItemCount}</span>
            {cart && cart.total_minor > 0 && (
              <span className="font-concierge-mono hidden text-[11px] text-[#58423B] sm:inline">
                · {formatInr(cart.total_minor)}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={onOpenChats}
            aria-label="Chats"
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#F7F3ED] px-2.5 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] sm:px-3"
          >
            <MessageSquare className="h-3.5 w-3.5 text-[#972B07]" aria-hidden="true" />
            <span className="hidden sm:inline">Chats</span>
          </button>

          <button
            type="button"
            onClick={onOpenGroup}
            aria-label="Group orders"
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#F7F3ED] px-2.5 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] sm:px-3"
          >
            <Users className="h-3.5 w-3.5 text-[#972B07]" aria-hidden="true" />
            <span className="hidden sm:inline">Group</span>
          </button>

          <button
            type="button"
            onClick={onOpenOrders}
            aria-label="Orders"
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#F7F3ED] px-2.5 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] sm:px-3"
          >
            <ClipboardList className="h-3.5 w-3.5 text-[#58423B]" aria-hidden="true" />
            <span className="hidden sm:inline">Orders</span>
            {activeOrderCount > 0 && (
              <span className="font-concierge-mono inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-[#972B07] px-1.5 text-[10px] font-semibold text-white">
                {activeOrderCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={onOpenProfile}
            aria-label="Preferences"
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#F7F3ED] px-2.5 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] sm:px-3"
          >
            <SlidersHorizontal
              className="h-3.5 w-3.5 text-[#58423B]"
              aria-hidden="true"
            />
            <span className="hidden sm:inline">Preferences</span>
          </button>

          <button
            type="button"
            onClick={() => void logout()}
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-white px-2.5 py-1.5 text-xs font-medium text-[#58423B] transition-colors hover:bg-[#F1EDE7] hover:text-[#1C1C18] sm:px-3"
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
