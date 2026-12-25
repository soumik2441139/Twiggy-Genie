import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  Check,
  Copy,
  Minus,
  Plus,
  Search,
  ShieldAlert,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { ApiError } from "../api/client";
import { commerceApi } from "../api/commerce";
import { useAuth } from "../state/auth";
import { useWorkspace } from "../state/workspace";
import {
  formatInr,
  type GroupView,
  type Preview,
  type RestaurantMatch,
} from "../types/contracts";
import { OrderTrackerCard } from "./OrderTrackerCard";

interface GroupOrderDrawerProps {
  open: boolean;
  initialInviteToken?: string | null;
  onClose: () => void;
}

const TERMINAL_GROUP_STATES = new Set(["ORDERED", "CANCELLED", "EXPIRED"]);

export function GroupOrderDrawer({
  open,
  initialInviteToken,
  onClose,
}: GroupOrderDrawerProps) {
  const { profile, getAccessToken, refreshSession } = useAuth();
  const { refreshAuthoritativeState } = useWorkspace();

  const [tab, setTab] = useState<"create" | "join">(
    initialInviteToken ? "join" : "create"
  );
  const [displayLabel, setDisplayLabel] = useState("Host");
  const [budgetInput, setBudgetInput] = useState("");
  const [inviteTokenInput, setInviteTokenInput] = useState(
    initialInviteToken ?? ""
  );

  const [group, setGroup] = useState<GroupView | null>(null);
  const [shareToken, setShareToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<RestaurantMatch[]>([]);
  const [searching, setSearching] = useState(false);

  const [preview, setPreview] = useState<Preview | null>(null);
  const [hvStageReady, setHvStageReady] = useState(false);
  const [needsReplaceCartConfirm, setNeedsReplaceCartConfirm] = useState(false);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialInviteToken) {
      setInviteTokenInput(initialInviteToken);
      setTab("join");
      setDisplayLabel("Friend");
    }
  }, [initialInviteToken]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const tokenOrThrow = useCallback(async (): Promise<string> => {
    const tok = getAccessToken() ?? (await refreshSession());
    if (!tok) throw new ApiError(401, "UNAUTHORIZED", "Please sign in again.");
    return tok;
  }, [getAccessToken, refreshSession]);

  const withAuthRetry = useCallback(
    async <T,>(fn: (token: string) => Promise<T>): Promise<T> => {
      const tok = await tokenOrThrow();
      try {
        return await fn(tok);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          const fresh = await refreshSession();
          if (fresh) {
            return await fn(fresh);
          }
        }
        throw err;
      }
    },
    [tokenOrThrow, refreshSession]
  );

  // Bounded 5-second polling while group is active (stops automatically on terminal states).
  useEffect(() => {
    if (!open || !group || TERMINAL_GROUP_STATES.has(group.status)) return;
    const gid = group.group_id;
    const id = window.setInterval(() => {
      void (async () => {
        try {
          const fresh = await withAuthRetry((tok) =>
            commerceApi.getGroup(tok, gid)
          );
          setGroup(fresh);
        } catch {
          // Ignore transient poll errors
        }
      })();
    }, 5000);
    return () => window.clearInterval(id);
  }, [open, group?.group_id, group?.status, withAuthRetry]);

  if (!open) return null;

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const parsedBudget =
        budgetInput.trim() === "" ? null : Number(budgetInput);
      const res = await withAuthRetry((tok) =>
        commerceApi.createGroup(tok, {
          display_label: displayLabel.trim() || "Host",
          budget: parsedBudget,
        })
      );
      setGroup(res.group);
      setShareToken(res.invite_token);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create group.");
    } finally {
      setBusy(false);
    }
  }

  async function handleJoin(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const joined = await withAuthRetry((tok) =>
        commerceApi.joinGroup(tok, {
          invite_token: inviteTokenInput.trim(),
          display_label: displayLabel.trim() || "Guest",
        })
      );
      setGroup(joined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to join group.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    setSearching(true);
    setError(null);
    try {
      const res = await withAuthRetry((tok) =>
        commerceApi.searchRestaurants(tok, searchQuery)
      );
      setSearchResults(res.restaurants);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  }

  async function handleAddDish(dishId: string) {
    if (!group) return;
    setBusy(true);
    setError(null);
    try {
      const tok = await tokenOrThrow();
      const updated = await commerceApi.addGroupItem(tok, group.group_id, {
        dish_id: dishId,
        quantity: 1,
        expected_version: group.version,
      });
      setGroup(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add dish.");
    } finally {
      setBusy(false);
    }
  }

  async function handleQtyChange(itemId: string, nextQty: number) {
    if (!group) return;
    setBusy(true);
    setError(null);
    try {
      const tok = await tokenOrThrow();
      const updated =
        nextQty <= 0
          ? await commerceApi.deleteGroupItem(tok, group.group_id, itemId)
          : await commerceApi.updateGroupItem(tok, group.group_id, itemId, {
              quantity: nextQty,
              expected_version: group.version,
            });
      setGroup(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update item.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStartCheckout(replaceExistingCart: boolean) {
    if (!group) return;
    setBusy(true);
    setError(null);
    setNeedsReplaceCartConfirm(false);
    try {
      const tok = await tokenOrThrow();
      const res = await commerceApi.checkoutGroup(tok, group.group_id, {
        expected_version: group.version,
        replace_existing_cart: replaceExistingCart,
      });
      setGroup(res.group);
      setPreview(res.preview);
      setHvStageReady(false);
    } catch (err) {
      if (err instanceof ApiError && err.code === "HOST_CART_NOT_EMPTY") {
        setNeedsReplaceCartConfirm(true);
      } else {
        setError(err instanceof Error ? err.message : "Checkout failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmOrder() {
    if (!group || !preview) return;
    setBusy(true);
    setError(null);
    try {
      const tok = await tokenOrThrow();
      if (preview.requires_high_value_approval && !hvStageReady) {
        // Stage 1 for orders > ₹2,000: require a distinct second click.
        setHvStageReady(true);
        setBusy(false);
        return;
      }
      if (preview.requires_high_value_approval) {
        await commerceApi.approveHighValue(tok, preview.confirmation_id);
      }
      await commerceApi.placeOrder(
        tok,
        preview.confirmation_id,
        preview.requires_high_value_approval
      );
      const fresh = await commerceApi.getGroup(tok, group.group_id);
      setGroup(fresh);
      setPreview(null);
      setHvStageReady(false);
      await refreshAuthoritativeState();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Order placement failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUnlock() {
    if (!group) return;
    setBusy(true);
    setError(null);
    try {
      const tok = await tokenOrThrow();
      const fresh = await commerceApi.unlockGroup(tok, group.group_id);
      setGroup(fresh);
      setPreview(null);
      setHvStageReady(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not unlock group.");
    } finally {
      setBusy(false);
    }
  }

  const shareUrl =
    shareToken && typeof window !== "undefined"
      ? `${window.location.origin}/?group_invite=${encodeURIComponent(shareToken)}`
      : null;

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-[#1C1C18]/35"
      role="dialog"
      aria-modal="true"
      aria-labelledby="group-drawer-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-lg flex-col bg-[#FDF9F3] shadow-xl">
        <div className="flex items-center justify-between border-b border-[#DFC0B7]/80 bg-white px-5 py-4">
          <div className="flex items-center gap-2">
            <Users className="h-4 w-4 text-[#972B07]" aria-hidden="true" />
            <h2
              id="group-drawer-title"
              className="font-editorial text-lg font-semibold text-[#1C1C18]"
            >
              Group Order
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close group order"
            className="rounded-full p-2 text-[#58423B] hover:bg-[#F1EDE7]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-[14px] border border-[#BA1A1A]/30 bg-[#FFDAD6]/60 px-3.5 py-2.5 text-[#93000A]"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {!group ? (
            <div className="space-y-4 rounded-[20px] border border-[#DFC0B7] bg-white p-5">
              <div className="grid grid-cols-2 rounded-full bg-[#F1EDE7] p-1">
                <button
                  type="button"
                  onClick={() => setTab("create")}
                  className={`min-h-[38px] rounded-full font-medium ${
                    tab === "create"
                      ? "bg-white text-[#1C1C18] shadow-xs"
                      : "text-[#58423B]"
                  }`}
                >
                  Host a Group
                </button>
                <button
                  type="button"
                  onClick={() => setTab("join")}
                  className={`min-h-[38px] rounded-full font-medium ${
                    tab === "join"
                      ? "bg-white text-[#1C1C18] shadow-xs"
                      : "text-[#58423B]"
                  }`}
                >
                  Join via Link
                </button>
              </div>

              {tab === "create" ? (
                <form onSubmit={handleCreate} className="space-y-3">
                  <div>
                    <label
                      htmlFor="grp-host-label"
                      className="mb-1 block font-medium text-[#1C1C18]"
                    >
                      Your display name
                    </label>
                    <input
                      id="grp-host-label"
                      type="text"
                      required
                      maxLength={64}
                      value={displayLabel}
                      onChange={(e) => setDisplayLabel(e.target.value)}
                      className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="grp-budget"
                      className="mb-1 block font-medium text-[#1C1C18]"
                    >
                      Optional group budget (₹ INR)
                    </label>
                    <input
                      id="grp-budget"
                      type="number"
                      min={0}
                      max={1000000}
                      value={budgetInput}
                      onChange={(e) => setBudgetInput(e.target.value)}
                      placeholder="Leave empty for no extra cap"
                      className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2 text-sm"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="min-h-[44px] w-full rounded-full bg-[#972B07] px-5 py-2 text-sm font-semibold text-white hover:bg-[#B8431F] disabled:opacity-50"
                  >
                    {busy ? "Creating…" : "Create Group & Get Invite Link"}
                  </button>
                </form>
              ) : (
                <form onSubmit={handleJoin} className="space-y-3">
                  <div>
                    <label
                      htmlFor="grp-token"
                      className="mb-1 block font-medium text-[#1C1C18]"
                    >
                      Invite token
                    </label>
                    <input
                      id="grp-token"
                      type="text"
                      required
                      value={inviteTokenInput}
                      onChange={(e) => setInviteTokenInput(e.target.value)}
                      placeholder="Paste invite token from host"
                      className="font-concierge-mono w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2 text-xs"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="grp-guest-label"
                      className="mb-1 block font-medium text-[#1C1C18]"
                    >
                      Your display name
                    </label>
                    <input
                      id="grp-guest-label"
                      type="text"
                      required
                      maxLength={64}
                      value={displayLabel}
                      onChange={(e) => setDisplayLabel(e.target.value)}
                      className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2 text-sm"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="min-h-[44px] w-full rounded-full bg-[#972B07] px-5 py-2 text-sm font-semibold text-white hover:bg-[#B8431F] disabled:opacity-50"
                  >
                    {busy ? "Joining…" : "Join Group Order"}
                  </button>
                </form>
              )}
            </div>
          ) : (
            <>
              {/* Active Group Header & Invite Share */}
              <div className="space-y-3 rounded-[18px] border border-[#DFC0B7] bg-white p-4">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="font-editorial text-sm font-semibold text-[#1C1C18]">
                      {group.restaurant?.name ?? "Choose any restaurant to begin"}
                    </p>
                    <p className="font-concierge-mono text-[10px] text-[#58423B]">
                      Status: {group.status} · Total{" "}
                      {formatInr(group.total_minor)}
                    </p>
                  </div>
                  <span className="rounded-full bg-[#B9EBC8] px-2.5 py-0.5 text-[11px] font-medium text-[#1E462E]">
                    {group.members.length}{" "}
                    {group.members.length === 1 ? "member" : "members"}
                  </span>
                </div>

                {shareUrl && group.status === "OPEN" && (
                  <div className="flex items-center gap-2 rounded-[12px] bg-[#F7F3ED] p-2.5">
                    <span className="font-concierge-mono flex-1 truncate text-[11px] text-[#1C1C18]">
                      {shareUrl}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        void navigator.clipboard?.writeText(shareUrl);
                        setCopied(true);
                        setTimeout(() => setCopied(false), 2000);
                      }}
                      className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-[11px] font-medium text-[#1C1C18] border border-[#DFC0B7]"
                    >
                      {copied ? (
                        <Check className="h-3 w-3 text-[#3A684C]" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                      {copied ? "Copied" : "Copy link"}
                    </button>
                  </div>
                )}

                {/* Participant Breakdown */}
                <div className="flex flex-wrap gap-1.5">
                  {group.members.map((m) => (
                    <span
                      key={m.user_id}
                      className="rounded-full border border-[#DFC0B7]/80 bg-[#FDF9F3] px-2.5 py-0.5 text-[11px] text-[#1C1C18]"
                    >
                      {m.display_label}
                      {m.is_host &&
                      m.display_label.trim().toLowerCase() !== "host"
                        ? " (Host)"
                        : ""}{" "}
                      ·{" "}
                      <span className="font-concierge-mono">
                        {formatInr(m.subtotal_minor)}
                      </span>
                    </span>
                  ))}
                </div>
              </div>

              {/* Linked Order Tracker when placed */}
              {group.order && <OrderTrackerCard order={group.order} />}

              {/* Browse & Add Dishes (while OPEN) */}
              {group.status === "OPEN" && (
                <div className="space-y-2.5 rounded-[18px] border border-[#DFC0B7]/85 bg-white p-4">
                  <form onSubmit={handleSearch} className="flex gap-2">
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder="Search eligible dishes to add…"
                      className="flex-1 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2 text-xs"
                    />
                    <button
                      type="submit"
                      disabled={searching}
                      className="inline-flex items-center gap-1 rounded-full bg-[#972B07] px-3.5 py-2 font-semibold text-white hover:bg-[#B8431F]"
                    >
                      <Search className="h-3.5 w-3.5" />
                      Search
                    </button>
                  </form>

                  {searchResults.length > 0 && (
                    <div className="max-h-48 space-y-2 overflow-y-auto pt-1">
                      {searchResults.map((rest) => (
                        <div key={rest.restaurant_id} className="space-y-1">
                          <p className="font-editorial text-xs font-semibold text-[#1C1C18]">
                            {rest.name} ({rest.cuisine})
                          </p>
                          {rest.matching_dishes.slice(0, 4).map((dish) => (
                            <div
                              key={dish.dish_id}
                              className="flex items-center justify-between gap-2 rounded-lg bg-[#FDF9F3] px-2.5 py-1.5"
                            >
                              <span className="truncate text-[#1C1C18]">
                                {dish.name} ·{" "}
                                <span className="font-concierge-mono text-[#58423B]">
                                  {formatInr(dish.price_minor)}
                                </span>
                              </span>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => void handleAddDish(dish.dish_id)}
                                className="shrink-0 rounded-full bg-[#972B07] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#B8431F]"
                              >
                                + Add
                              </button>
                            </div>
                          ))}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Shared Items List */}
              <div className="space-y-2 rounded-[18px] border border-[#DFC0B7]/85 bg-white p-4">
                <h3 className="font-editorial text-sm font-semibold text-[#1C1C18]">
                  Shared Selections ({group.items.length})
                </h3>
                {group.items.length === 0 ? (
                  <p className="text-[#58423B]">
                    No items added yet. Search above to add dishes.
                  </p>
                ) : (
                  <ul className="divide-y divide-[#DFC0B7]/50">
                    {group.items.map((item) => {
                      const isMine = profile?.id === item.user_id;
                      return (
                        <li
                          key={item.item_id}
                          className="flex items-center justify-between gap-2 py-2.5"
                        >
                          <div className="min-w-0">
                            <p className="truncate font-medium text-[#1C1C18]">
                              {item.dish_name}
                            </p>
                            <p className="text-[11px] text-[#58423B]">
                              Added by {item.added_by_label} ·{" "}
                              <span className="font-concierge-mono">
                                {formatInr(item.line_total_minor)}
                              </span>
                            </p>
                          </div>
                          {group.status === "OPEN" && isMine ? (
                            <div className="flex items-center gap-1 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] p-0.5">
                              <button
                                type="button"
                                disabled={busy}
                                aria-label={`Decrease ${item.dish_name}`}
                                onClick={() =>
                                  void handleQtyChange(
                                    item.item_id,
                                    item.quantity - 1
                                  )
                                }
                                className="inline-flex h-6 w-6 items-center justify-center rounded-full hover:bg-[#F1EDE7]"
                              >
                                <Minus className="h-3 w-3" />
                              </button>
                              <span className="font-concierge-mono w-5 text-center">
                                {item.quantity}
                              </span>
                              <button
                                type="button"
                                disabled={busy}
                                aria-label={`Increase ${item.dish_name}`}
                                onClick={() =>
                                  void handleQtyChange(
                                    item.item_id,
                                    item.quantity + 1
                                  )
                                }
                                className="inline-flex h-6 w-6 items-center justify-center rounded-full hover:bg-[#F1EDE7]"
                              >
                                <Plus className="h-3 w-3" />
                              </button>
                            </div>
                          ) : (
                            <span className="font-concierge-mono text-[#58423B]">
                              × {item.quantity}
                            </span>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>

              {/* Host Checkout & Two-Stage Confirmation */}
              {group.is_host && group.status === "OPEN" && group.items.length > 0 && (
                <div className="space-y-2.5">
                  {needsReplaceCartConfirm && (
                    <div className="space-y-2 rounded-[14px] border border-[#BA1A1A]/35 bg-[#FFDAD6]/50 p-3.5 text-[#93000A]">
                      <p className="font-medium">
                        Your personal cart already has items. Replace it with
                        this group order?
                      </p>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleStartCheckout(true)}
                        className="min-h-[38px] rounded-full bg-[#BA1A1A] px-4 py-1.5 font-semibold text-white"
                      >
                        Yes, Replace Personal Cart &amp; Preview
                      </button>
                    </div>
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleStartCheckout(false)}
                    className="min-h-[44px] w-full rounded-full bg-[#972B07] px-5 py-2 text-sm font-semibold text-white hover:bg-[#B8431F] disabled:opacity-50"
                  >
                    Review &amp; Prepare Group Checkout ·{" "}
                    {formatInr(group.total_minor)}
                  </button>
                </div>
              )}

              {group.is_host && group.status === "LOCKED" && preview && (
                <div className="space-y-3 rounded-[18px] border border-[#972B07]/50 bg-white p-4">
                  <div className="flex items-center justify-between">
                    <h3 className="font-editorial text-sm font-semibold text-[#1C1C18]">
                      {hvStageReady
                        ? "Step 2 of 2 · High-Value Second Confirmation"
                        : "Confirm Group Order"}
                    </h3>
                    <span className="font-concierge-mono font-semibold text-[#1C1C18]">
                      {formatInr(preview.cart.total_minor)}
                    </span>
                  </div>
                  {preview.requires_high_value_approval && (
                    <p className="flex items-center gap-1.5 text-[11px] text-[#93000A]">
                      <ShieldAlert className="h-4 w-4 shrink-0" />
                      Order exceeds ₹2,000 — two distinct confirmations required.
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleConfirmOrder()}
                      className="min-h-[42px] flex-1 rounded-full bg-[#972B07] px-4 py-2 font-semibold text-white hover:bg-[#B8431F] disabled:opacity-50"
                    >
                      {hvStageReady
                        ? `Confirm High-Value Order · ${formatInr(preview.cart.total_minor)}`
                        : preview.requires_high_value_approval
                          ? "Step 1: Confirm Preview"
                          : `Confirm & Place Order · ${formatInr(preview.cart.total_minor)}`}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleUnlock()}
                      className="min-h-[42px] rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-4 py-2 font-medium text-[#58423B]"
                    >
                      Unlock &amp; Edit
                    </button>
                  </div>
                </div>
              )}

              {/* Leave / Cancel Controls */}
              {TERMINAL_GROUP_STATES.has(group.status) ? (
                <div className="flex items-center justify-between gap-2 rounded-[16px] border border-[#DFC0B7]/80 bg-white px-4 py-3">
                  <span className="text-[11px] text-[#58423B]">
                    This group is {group.status.toLowerCase()}.
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setGroup(null);
                      setShareToken(null);
                      setPreview(null);
                      setSearchQuery("");
                      setSearchResults([]);
                      setError(null);
                    }}
                    className="rounded-full bg-[#972B07] px-3.5 py-1.5 text-[11px] font-semibold text-white hover:bg-[#B8431F]"
                  >
                    Start or Join New Group
                  </button>
                </div>
              ) : (
                <div className="flex justify-end pt-1">
                  {group.is_host ? (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void (async () => {
                          setBusy(true);
                          setError(null);
                          try {
                            await withAuthRetry((tok) =>
                              commerceApi.cancelGroup(tok, group.group_id)
                            );
                            setGroup(null);
                            setShareToken(null);
                            setPreview(null);
                            setSearchQuery("");
                            setSearchResults([]);
                          } catch (err) {
                            setError(
                              err instanceof Error
                                ? err.message
                                : "Could not cancel group."
                            );
                          } finally {
                            setBusy(false);
                          }
                        })()
                      }
                      className="inline-flex items-center gap-1 rounded-full border border-[#BA1A1A]/35 px-3 py-1.5 text-[11px] font-medium text-[#BA1A1A] hover:bg-[#FFDAD6]/50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Cancel Group
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void (async () => {
                          setBusy(true);
                          setError(null);
                          try {
                            await withAuthRetry((tok) =>
                              commerceApi.leaveGroup(tok, group.group_id)
                            );
                            setGroup(null);
                            setShareToken(null);
                            setPreview(null);
                          } catch (err) {
                            setError(
                              err instanceof Error
                                ? err.message
                                : "Could not leave group."
                            );
                          } finally {
                            setBusy(false);
                          }
                        })()
                      }
                      className="rounded-full border border-[#DFC0B7] px-3 py-1.5 text-[11px] font-medium text-[#58423B] hover:text-[#BA1A1A]"
                    >
                      Leave Group
                    </button>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
