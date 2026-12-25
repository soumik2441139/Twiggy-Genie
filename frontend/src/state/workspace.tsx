import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError } from "../api/client";
import { commerceApi } from "../api/commerce";
import { genieApi } from "../api/genie";
import { SseHttpError } from "../api/sse";
import {
  MCP_TOOL_LABELS,
  TERMINAL_ORDER_STATES,
  type AgentReply,
  type AgentState,
  type CartView,
  type ContextualOptions,
  type EventView,
  type OrderStatus,
  type OrderView,
  type Preferences,
} from "../types/contracts";
import { useAuth } from "./auth";

export interface ToolActivityItem {
  id: string;
  tool: string;
  label: string;
  status: "running" | "completed" | "error";
  latencyMs?: number;
  errorCode?: string | null;
}

export interface PendingConfirmation {
  confirmationId: string;
  requiresHighValueApproval: boolean;
  stage: "standard" | "second_high_value_confirmation";
  totalMinor: number;
  cartVersion: number | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  timestamp: string;
  state?: AgentState;
  tools?: ToolActivityItem[];
  confirmation?: PendingConfirmation | null;
  placedOrderId?: string | null;
  isError?: boolean;
  errorCode?: string | null;
  partialDiscarded?: boolean;
}

const STATUS_ANNOUNCEMENTS: Record<OrderStatus, string> = {
  PLACED: "Your order has been placed.",
  ACCEPTED: "Your order has been accepted by the restaurant.",
  PREPARING: "Your food is being prepared.",
  OUT_FOR_DELIVERY: "Your order is out for delivery.",
  DELIVERED: "Your order has been delivered.",
  CANCELLED: "Your order has been cancelled.",
};

export interface SavedChatThread {
  id: string;
  title: string;
  updatedAt: string;
  archived: boolean;
  messages: ChatMessage[];
}

interface WorkspaceContextValue {
  messages: ChatMessage[];
  threads: SavedChatThread[];
  activeThreadId: string;
  cart: CartView | null;
  preferences: Preferences | null;
  contextualOptions: ContextualOptions | null;
  orders: OrderView[];
  pendingConfirmation: PendingConfirmation | null;
  isBootstrapping: boolean;
  isStreaming: boolean;
  voiceAvailable: boolean;
  kitchensOpen: boolean;
  sessionDurable: boolean;
  connectionBanner: string | null;
  cancellingOrderId: string | null;
  sendMessage: (
    text: string,
    options?: { approvedConfirmationId?: string | null }
  ) => Promise<void>;
  submitVoiceUtterance: (
    voiceSessionId: string,
    utterance: string,
    utteranceId: string
  ) => Promise<AgentReply>;
  upsertVoiceTranscript: (
    transcriptId: string,
    role: "user" | "assistant",
    text: string,
    isDelta: boolean
  ) => void;
  startNewChat: () => Promise<void>;
  selectThread: (threadId: string) => void;
  toggleArchiveThread: (threadId: string) => void;
  deleteThreadFrontendOnly: (threadId: string) => void;
  stopStreaming: () => void;
  cancelOrder: (orderId: string) => Promise<void>;
  refreshAuthoritativeState: () => Promise<void>;
  invalidateLocalConfirmation: () => void;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

function nextId(prefix: string): string {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function threadsStorageKey(userId: string): string {
  return `twiggy_genie_threads_${userId}`;
}

function readStoredThreads(userId: string): SavedChatThread[] {
  try {
    const raw = window.localStorage.getItem(threadsStorageKey(userId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    // Collapse any legacy duplicate snapshots created across reloads.
    const seen = new Set<string>();
    const deduped: SavedChatThread[] = [];
    for (const item of parsed as SavedChatThread[]) {
      const sig = `${item.title}::${item.messages?.length ?? 0}::${item.messages?.[0]?.text ?? ""}`;
      if (seen.has(sig)) continue;
      seen.add(sig);
      deduped.push(item);
    }
    return deduped;
  } catch {
    return [];
  }
}

function writeStoredThreads(userId: string, threads: SavedChatThread[]): void {
  try {
    window.localStorage.setItem(
      threadsStorageKey(userId),
      JSON.stringify(threads.slice(0, 30))
    );
  } catch {
    // Ignore storage quota errors
  }
}

function deriveThreadTitle(messages: ChatMessage[]): string {
  const firstUser = messages.find((m) => m.role === "user" && m.text.trim());
  const raw = (firstUser?.text ?? "Conversation").trim().replace(/\s+/g, " ");
  return raw.length > 48 ? `${raw.slice(0, 48)}…` : raw;
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { status, profile, getAccessToken, refreshSession, withFreshTokenRead } =
    useAuth();

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [threads, setThreads] = useState<SavedChatThread[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string>(() =>
    nextId("chat")
  );
  const [cart, setCart] = useState<CartView | null>(null);
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [contextualOptions, setContextualOptions] =
    useState<ContextualOptions | null>(null);
  const [orders, setOrders] = useState<OrderView[]>([]);
  const [pendingConfirmation, setPendingConfirmation] =
    useState<PendingConfirmation | null>(null);
  const [isBootstrapping, setIsBootstrapping] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [voiceAvailable, setVoiceAvailable] = useState(false);
  const [kitchensOpen, setKitchensOpen] = useState(true);
  const [sessionDurable, setSessionDurable] = useState(false);
  const [connectionBanner, setConnectionBanner] = useState<string | null>(null);
  const [cancellingOrderId, setCancellingOrderId] = useState<string | null>(null);

  const chatAbortRef = useRef<AbortController | null>(null);
  const streamingGuardRef = useRef(false);
  const cartVersionRef = useRef<number | null>(null);
  const orderStreamControllersRef = useRef<Map<string, AbortController>>(new Map());
  const orderCursorRef = useRef<Map<string, number>>(new Map());
  const orderSeenSeqRef = useRef<Map<string, Set<number>>>(new Map());

  const stopAllOrderStreams = useCallback(() => {
    for (const ctrl of orderStreamControllersRef.current.values()) {
      ctrl.abort();
    }
    orderStreamControllersRef.current.clear();
  }, []);

  const invalidateLocalConfirmation = useCallback(() => {
    setPendingConfirmation(null);
  }, []);

  const syncCart = useCallback((rawCart: CartView | null) => {
    const unwrapped =
      rawCart &&
      typeof rawCart === "object" &&
      !Array.isArray(rawCart.items) &&
      "cart" in (rawCart as unknown as Record<string, unknown>)
        ? ((rawCart as unknown as { cart?: CartView | null }).cart ?? null)
        : rawCart;
    const nextCart =
      unwrapped && Array.isArray(unwrapped.items) ? unwrapped : null;
    setCart(nextCart);
    const nextVersion = nextCart?.version ?? null;
    if (
      cartVersionRef.current !== null &&
      nextVersion !== cartVersionRef.current
    ) {
      // Any authoritative cart version change invalidates stale checkout UI.
      setPendingConfirmation(null);
    }
    cartVersionRef.current = nextVersion;
  }, []);

  const refreshAuthoritativeState = useCallback(async () => {
    if (status !== "authenticated") return;
    try {
      const [ctxResult, ordersResult] = await Promise.allSettled([
        withFreshTokenRead((tok) => genieApi.getContext(tok)),
        withFreshTokenRead((tok) => commerceApi.listOrders(tok, 20, 0)),
      ]);

      if (ctxResult.status === "fulfilled") {
        syncCart(ctxResult.value.cart);
        setPreferences(ctxResult.value.preferences);
        setContextualOptions(ctxResult.value.contextual_options);
        setVoiceAvailable(Boolean(ctxResult.value.voice_available));
        setKitchensOpen(ctxResult.value.kitchens_open !== false);
        setSessionDurable(Boolean(ctxResult.value.session_durable));
        const restored = ctxResult.value.messages ?? [];
        if (restored.length > 0) {
          const restoredMsgs: ChatMessage[] = restored.map((m, idx) => ({
            id: `restored_${idx}`,
            role: m.role,
            text: m.text,
            timestamp: "",
            tools: [],
          }));
          // Reuse matching existing thread ID so reloads never create duplicate threads.
          const firstText = restoredMsgs[0]?.text ?? "";
          setThreads((prev) => {
            const match = prev.find(
              (t) =>
                !t.archived &&
                t.messages.length > 0 &&
                t.messages[0]?.text === firstText
            );
            if (match) {
              setActiveThreadId(match.id);
            }
            return prev;
          });
          setMessages((prev) => (prev.length > 0 ? prev : restoredMsgs));
        }
        setConnectionBanner(null);
      } else {
        // Fallback to direct commerce cart + preferences if Genie gateway is offline
        const [cartRes, prefRes] = await Promise.allSettled([
          withFreshTokenRead((tok) => commerceApi.getCart(tok)),
          withFreshTokenRead((tok) => commerceApi.getPreferences(tok)),
        ]);
        if (cartRes.status === "fulfilled") syncCart(cartRes.value);
        if (prefRes.status === "fulfilled") setPreferences(prefRes.value);
        setConnectionBanner(
          "Genie streaming gateway is currently unreachable. Start the local Genie gateway to chat."
        );
      }

      if (ordersResult.status === "fulfilled") {
        setOrders(ordersResult.value);
      }
    } catch {
      setConnectionBanner("Unable to refresh authoritative commerce state.");
    }
  }, [status, syncCart, withFreshTokenRead]);

  // Initial workspace bootstrap and active-order recovery
  useEffect(() => {
    if (status !== "authenticated") {
      stopAllOrderStreams();
      setMessages([]);
      setCart(null);
      setPreferences(null);
      setContextualOptions(null);
      setOrders([]);
      setPendingConfirmation(null);
      cartVersionRef.current = null;
      return;
    }

    let cancelled = false;
    async function load() {
      setIsBootstrapping(true);
      await refreshAuthoritativeState();
      if (!cancelled) setIsBootstrapping(false);
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [status, profile?.id, refreshAuthoritativeState, stopAllOrderStreams]);

  // Load saved local chat threads when user signs in
  useEffect(() => {
    if (status === "authenticated" && profile?.id) {
      setThreads(readStoredThreads(profile.id));
    } else {
      setThreads([]);
    }
  }, [status, profile?.id]);

  // Auto-persist active non-empty thread into localStorage (frontend history only)
  useEffect(() => {
    if (status !== "authenticated" || !profile?.id || messages.length === 0) {
      return;
    }
    const uid = profile.id;
    const nowIso = new Date().toISOString();
    setThreads((prev) => {
      const title = deriveThreadTitle(messages);
      const idx = prev.findIndex((t) => t.id === activeThreadId);
      let next: SavedChatThread[];
      if (idx >= 0) {
        next = [...prev];
        next[idx] = {
          ...next[idx],
          title,
          updatedAt: nowIso,
          messages,
        };
      } else {
        next = [
          {
            id: activeThreadId,
            title,
            updatedAt: nowIso,
            archived: false,
            messages,
          },
          ...prev,
        ];
      }
      writeStoredThreads(uid, next);
      return next;
    });
  }, [status, profile?.id, activeThreadId, messages]);

  const startNewChat = useCallback(async () => {
    chatAbortRef.current?.abort();
    setMessages([]);
    setPendingConfirmation(null);
    setActiveThreadId(nextId("chat"));
    const token = getAccessToken() ?? (await refreshSession());
    if (token) {
      try {
        await genieApi.resetSession(token);
      } catch {
        // Best-effort backend session reset; local new chat is already ready
      }
    }
  }, [getAccessToken, refreshSession]);

  const selectThread = useCallback(
    (threadId: string) => {
      const found = threads.find((t) => t.id === threadId);
      if (!found) return;
      chatAbortRef.current?.abort();
      setActiveThreadId(found.id);
      setMessages(found.messages);
      setPendingConfirmation(null);
    },
    [threads]
  );

  const toggleArchiveThread = useCallback(
    (threadId: string) => {
      if (!profile?.id) return;
      const uid = profile.id;
      setThreads((prev) => {
        const next = prev.map((t) =>
          t.id === threadId ? { ...t, archived: !t.archived } : t
        );
        writeStoredThreads(uid, next);
        return next;
      });
    },
    [profile?.id]
  );

  const deleteThreadFrontendOnly = useCallback(
    (threadId: string) => {
      if (!profile?.id) return;
      const uid = profile.id;
      const target = threads.find((t) => t.id === threadId);
      const matchesCurrent =
        threadId === activeThreadId ||
        Boolean(
          target &&
            messages.length > 0 &&
            target.messages[0]?.text === messages[0]?.text
        );
      let shouldClearActive = matchesCurrent;
      setThreads((prev) => {
        const next = prev.filter((t) => t.id !== threadId);
        if (next.length === 0) {
          shouldClearActive = true;
        }
        writeStoredThreads(uid, next);
        return next;
      });
      if (shouldClearActive) {
        chatAbortRef.current?.abort();
        setMessages([]);
        setPendingConfirmation(null);
        setActiveThreadId(nextId("chat"));
        void (async () => {
          const token = getAccessToken() ?? (await refreshSession());
          if (token) {
            try {
              await genieApi.resetSession(token);
            } catch {
              // Best-effort session reset; backend orders/preferences stay intact
            }
          }
        })();
      }
    },
    [profile?.id, threads, messages, activeThreadId, getAccessToken, refreshSession]
  );

  // Invalidate pending confirmation whenever profile version changes
  useEffect(() => {
    setPendingConfirmation(null);
  }, [profile?.version]);

  // G3 live order tracking via authenticated SSE with Last-Event-ID & deduplication
  const subscribeOrderStream = useCallback(
    (orderId: string) => {
      if (orderStreamControllersRef.current.has(orderId)) return;
      const controller = new AbortController();
      orderStreamControllersRef.current.set(orderId, controller);
      if (!orderSeenSeqRef.current.has(orderId)) {
        orderSeenSeqRef.current.set(orderId, new Set());
      }

      const run = async () => {
        let attempts = 0;
        const maxAttempts = 5;

        while (!controller.signal.aborted && attempts < maxAttempts) {
          const token = getAccessToken() ?? (await refreshSession());
          if (!token || controller.signal.aborted) break;

          const cursor = orderCursorRef.current.get(orderId) ?? 0;
          let reachedTerminal = false;

          try {
            await genieApi.streamOrderEvents({
              token,
              orderId,
              after: cursor,
              lastEventId: cursor > 0 ? String(cursor) : null,
              signal: controller.signal,
              onFrame: (frame) => {
                if (frame.event === "order_error") {
                  reachedTerminal = true;
                  return;
                }
                if (frame.event !== "order_event") return;
                let parsed: EventView;
                try {
                  parsed = JSON.parse(frame.data) as EventView;
                } catch {
                  return;
                }
                const seq = Number(parsed.sequence || 0);
                const seen = orderSeenSeqRef.current.get(orderId);
                if (!seen || seq <= 0 || seen.has(seq)) return;
                seen.add(seq);
                orderCursorRef.current.set(
                  orderId,
                  Math.max(orderCursorRef.current.get(orderId) ?? 0, seq)
                );

                const nextStatus = parsed.payload?.status as OrderStatus | undefined;
                if (nextStatus) {
                  setOrders((prev) =>
                    prev.map((o) => {
                      if (o.order_id !== orderId) return o;
                      const alreadyInHistory = o.history.some(
                        (h) => h.status === nextStatus
                      );
                      return {
                        ...o,
                        status: nextStatus,
                        history: alreadyInHistory
                          ? o.history
                          : [...o.history, { status: nextStatus, at: parsed.at }],
                      };
                    })
                  );

                  // Deterministically announce status transitions in chat (no LLM call)
                  if (nextStatus !== "PLACED") {
                    const announcement = STATUS_ANNOUNCEMENTS[nextStatus];
                    if (announcement) {
                      setMessages((prev) => [
                        ...prev,
                        {
                          id: `order_ev_${orderId}_${seq}`,
                          role: "system",
                          text: `Order ${orderId.slice(0, 8)}… — ${announcement}`,
                          timestamp: parsed.at,
                        },
                      ]);
                    }
                  }

                  if (TERMINAL_ORDER_STATES.has(nextStatus)) {
                    reachedTerminal = true;
                  }
                }
              },
            });
            attempts = 0;
            if (reachedTerminal) break;
          } catch (err) {
            if (controller.signal.aborted) break;
            if (err instanceof SseHttpError && err.status === 401) {
              const refreshed = await refreshSession();
              if (!refreshed) break;
            }
            attempts += 1;
            if (attempts < maxAttempts) {
              const delayMs = Math.min(8000, 1000 * 2 ** (attempts - 1));
              await new Promise((r) => setTimeout(r, delayMs));
            }
          }
        }

        orderStreamControllersRef.current.delete(orderId);
      };

      void run();
    },
    [getAccessToken, refreshSession]
  );

  // Automatically subscribe to all non-terminal orders
  useEffect(() => {
    if (status !== "authenticated") return;
    for (const order of orders) {
      if (!TERMINAL_ORDER_STATES.has(order.status)) {
        subscribeOrderStream(order.order_id);
      }
    }
  }, [orders, status, subscribeOrderStream]);

  // Clean up SSE streams on unmount
  useEffect(() => {
    return () => {
      chatAbortRef.current?.abort();
      stopAllOrderStreams();
    };
  }, [stopAllOrderStreams]);

  const stopStreaming = useCallback(() => {
    if (chatAbortRef.current) {
      chatAbortRef.current.abort();
      chatAbortRef.current = null;
    }
  }, []);

  const sendMessage = useCallback(
    async (
      rawText: string,
      options?: { approvedConfirmationId?: string | null }
    ) => {
      const text = rawText.trim();
      if (!text || streamingGuardRef.current) return;

      streamingGuardRef.current = true;
      setIsStreaming(true);
      setConnectionBanner(null);

      const userMsgId = nextId("usr");
      const assistantMsgId = nextId("asst");
      const nowIso = new Date().toISOString();

      setMessages((prev) => [
        ...prev,
        { id: userMsgId, role: "user", text, timestamp: nowIso },
        {
          id: assistantMsgId,
          role: "assistant",
          text: "",
          timestamp: nowIso,
          tools: [],
        },
      ]);

      const controller = new AbortController();
      chatAbortRef.current = controller;

      let hadMutationTool = false;

      try {
        let token = getAccessToken();
        if (!token) {
          token = await refreshSession();
        }
        if (!token) {
          throw new ApiError(401, "UNAUTHORIZED", "Please sign in to continue.");
        }

        const runStream = (activeToken: string) =>
          genieApi.streamChat({
            token: activeToken,
            body: {
              message: text,
              approved_confirmation_id: options?.approvedConfirmationId ?? null,
            },
            signal: controller.signal,
            onFrame: (frame) => {
            let payload: Record<string, unknown>;
            try {
              payload = JSON.parse(frame.data) as Record<string, unknown>;
            } catch {
              return;
            }

            if (frame.event === "text_delta") {
              const delta = String(payload.delta ?? "");
              if (!delta) return;
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId ? { ...m, text: m.text + delta } : m
                )
              );
              return;
            }

            if (frame.event === "tool_started") {
              const tool = String(payload.tool ?? "tool");
              if (
                tool === "add_to_cart" ||
                tool === "place_order" ||
                tool === "cancel_order"
              ) {
                hadMutationTool = true;
              }
              const label =
                String(payload.label ?? "") ||
                MCP_TOOL_LABELS[tool] ||
                `Running ${tool}`;
              const item: ToolActivityItem = {
                id: nextId("tool"),
                tool,
                label,
                status: "running",
              };
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId
                    ? { ...m, tools: [...(m.tools ?? []), item] }
                    : m
                )
              );
              return;
            }

            if (frame.event === "tool_completed") {
              const tool = String(payload.tool ?? "");
              const isError = Boolean(payload.is_error);
              const latencyMs =
                typeof payload.latency_ms === "number"
                  ? payload.latency_ms
                  : undefined;
              const errorCode =
                typeof payload.error_code === "string" ? payload.error_code : null;
              setMessages((prev) =>
                prev.map((m) => {
                  if (m.id !== assistantMsgId) return m;
                  const tools = [...(m.tools ?? [])];
                  for (let i = tools.length - 1; i >= 0; i -= 1) {
                    if (tools[i].tool === tool && tools[i].status === "running") {
                      tools[i] = {
                        ...tools[i],
                        status: isError ? "error" : "completed",
                        latencyMs,
                        errorCode,
                      };
                      break;
                    }
                  }
                  return { ...m, tools };
                })
              );
              return;
            }

            if (frame.event === "cart_updated") {
              const maybeCart =
                "cart" in payload ? payload.cart : payload;
              syncCart((maybeCart ?? null) as CartView | null);
              return;
            }

            if (frame.event === "confirmation_required") {
              const cid = String(payload.confirmation_id ?? "");
              if (!cid) return;
              const requiresHv = Boolean(payload.requires_high_value_approval);
              const stage =
                payload.stage === "second_high_value_confirmation"
                  ? "second_high_value_confirmation"
                  : "standard";
              const totalMinor = Number(payload.total_minor ?? 0);
              const conf: PendingConfirmation = {
                confirmationId: cid,
                requiresHighValueApproval: requiresHv,
                stage,
                totalMinor,
                cartVersion: cartVersionRef.current,
              };
              setPendingConfirmation(conf);
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId ? { ...m, confirmation: conf } : m
                )
              );
              return;
            }

            if (frame.event === "turn_error") {
              const discarded = Boolean(payload.partial_output_discarded);
              const errMsg = String(
                payload.message ?? "Genie encountered a temporary error."
              );
              const errCode = String(payload.code ?? "AGENT_ERROR");
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId
                    ? {
                        ...m,
                        // Never present broken partial output as a completed answer.
                        text: discarded ? errMsg : m.text || errMsg,
                        isError: true,
                        errorCode: errCode,
                        partialDiscarded: discarded,
                      }
                    : m
                )
              );
              return;
            }

            if (frame.event === "turn_completed") {
              const reply = payload as unknown as AgentReply;
              if (reply.cart !== undefined) {
                syncCart(reply.cart);
              }
              if (reply.pending_confirmation_id) {
                const stage =
                  reply.state === "AWAITING_HIGH_VALUE_CONFIRMATION"
                    ? "second_high_value_confirmation"
                    : "standard";
                const conf: PendingConfirmation = {
                  confirmationId: reply.pending_confirmation_id,
                  requiresHighValueApproval: reply.requires_high_value_approval,
                  stage,
                  totalMinor: reply.cart?.total_minor ?? 0,
                  cartVersion: reply.cart?.version ?? cartVersionRef.current,
                };
                setPendingConfirmation(conf);
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? {
                          ...m,
                          text: reply.text || m.text,
                          state: reply.state,
                          confirmation: conf,
                        }
                      : m
                  )
                );
              } else {
                setPendingConfirmation(null);
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? {
                          ...m,
                          text: reply.text || m.text,
                          state: reply.state,
                          placedOrderId: reply.placed_order_id,
                        }
                      : m
                  )
                );
              }

              if (reply.placed_order_id) {
                void (async () => {
                  try {
                    const updatedOrders = await withFreshTokenRead((tok) =>
                      commerceApi.listOrders(tok, 20, 0)
                    );
                    setOrders(updatedOrders);
                  } catch {
                    // Best-effort refresh
                  }
                })();
              }
            }
          },
        });

        try {
          await runStream(token);
        } catch (streamErr) {
          if (
            streamErr instanceof SseHttpError &&
            streamErr.status === 401 &&
            !controller.signal.aborted
          ) {
            const refreshed = await refreshSession();
            if (!refreshed) {
              throw streamErr;
            }
            await runStream(refreshed);
          } else {
            throw streamErr;
          }
        }
      } catch (err) {
        if (controller.signal.aborted) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? {
                    ...m,
                    text:
                      (m.text ? `${m.text}\n\n` : "") +
                      "Stream stopped. Any backend action already dispatched may still have completed — refreshing cart and orders.",
                    isError: true,
                    errorCode: "STREAM_ABORTED",
                  }
                : m
            )
          );
          void refreshAuthoritativeState();
        } else {
          const message =
            err instanceof Error
              ? err.message
              : "Connection to Genie was interrupted.";
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? {
                    ...m,
                    text: hadMutationTool
                      ? `${message} Checking your cart and orders to verify whether any change completed.`
                      : message,
                    isError: true,
                    errorCode:
                      err instanceof SseHttpError
                        ? `HTTP_${err.status}`
                        : "NETWORK_ERROR",
                  }
                : m
            )
          );
          if (hadMutationTool) {
            void refreshAuthoritativeState();
          }
        }
      } finally {
        chatAbortRef.current = null;
        streamingGuardRef.current = false;
        setIsStreaming(false);
      }
    },
    [
      getAccessToken,
      refreshAuthoritativeState,
      refreshSession,
      syncCart,
      withFreshTokenRead,
    ]
  );

  const upsertVoiceTranscript = useCallback(
    (
      transcriptId: string,
      role: "user" | "assistant",
      text: string,
      isDelta: boolean
    ) => {
      const msgId = `vtr_${transcriptId}`;
      const nowIso = new Date().toISOString();
      setMessages((prev) => {
        const idx = prev.findIndex((m) => m.id === msgId);
        if (idx >= 0) {
          const existing = prev[idx];
          const nextText = isDelta ? existing.text + text : text;
          const copy = [...prev];
          copy[idx] = { ...existing, text: nextText };
          return copy;
        }
        return [
          ...prev,
          { id: msgId, role, text, timestamp: nowIso },
        ];
      });
    },
    []
  );

  const submitVoiceUtterance = useCallback(
    async (
      voiceSessionId: string,
      utterance: string,
      utteranceId: string
    ): Promise<AgentReply> => {
      const token = getAccessToken() ?? (await refreshSession());
      if (!token) {
        throw new ApiError(401, "UNAUTHORIZED", "Please sign in to continue.");
      }
      const turnBody = {
        voice_session_id: voiceSessionId,
        utterance_id: utteranceId,
        utterance,
        is_final: true,
        is_background_speech: false,
      };
      let reply: AgentReply;
      try {
        reply = await genieApi.sendVoiceTurn(token, turnBody);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          const refreshed = await refreshSession();
          if (!refreshed) throw err;
          reply = await genieApi.sendVoiceTurn(refreshed, turnBody);
        } else {
          throw err;
        }
      }
      if (reply.ignored) {
        return reply;
      }
      if (reply.cart !== undefined) {
        syncCart(reply.cart);
      }
      const nowIso = new Date().toISOString();
      const conf: PendingConfirmation | null = reply.pending_confirmation_id
        ? {
            confirmationId: reply.pending_confirmation_id,
            requiresHighValueApproval: reply.requires_high_value_approval,
            stage:
              reply.state === "AWAITING_HIGH_VALUE_CONFIRMATION"
                ? "second_high_value_confirmation"
                : "standard",
            totalMinor: reply.cart?.total_minor ?? 0,
            cartVersion: reply.cart?.version ?? cartVersionRef.current,
          }
        : null;
      setPendingConfirmation(conf);
      // Only attach confirmation/order card to main chat when a checkout action is pending;
      // live spoken user & assistant text streams directly via upsertVoiceTranscript.
      if (conf) {
        setMessages((prev) => [
          ...prev,
          {
            id: nextId("vconf"),
            role: "assistant",
            text: reply.text,
            timestamp: nowIso,
            state: reply.state,
            confirmation: conf,
          },
        ]);
      }
      return reply;
    },
    [getAccessToken, refreshSession, syncCart]
  );

  const cancelOrder = useCallback(
    async (orderId: string) => {
      setCancellingOrderId(orderId);
      try {
        const token = getAccessToken() ?? (await refreshSession());
        if (!token) {
          throw new ApiError(401, "UNAUTHORIZED", "Please sign in again.");
        }
        let updated: OrderView;
        try {
          updated = await commerceApi.cancelOrder(token, orderId);
        } catch (err) {
          if (err instanceof ApiError && err.status === 401) {
            const refreshed = await refreshSession();
            if (!refreshed) throw err;
            updated = await commerceApi.cancelOrder(refreshed, orderId);
          } else {
            throw err;
          }
        }
        setOrders((prev) =>
          prev.map((o) => (o.order_id === orderId ? updated : o))
        );
      } finally {
        setCancellingOrderId(null);
      }
    },
    [getAccessToken, refreshSession]
  );

  const value = useMemo<WorkspaceContextValue>(
    () => ({
      messages,
      threads,
      activeThreadId,
      cart,
      preferences,
      contextualOptions,
      orders,
      pendingConfirmation,
      isBootstrapping,
      isStreaming,
      voiceAvailable,
      kitchensOpen,
      sessionDurable,
      connectionBanner,
      cancellingOrderId,
      sendMessage,
      submitVoiceUtterance,
      upsertVoiceTranscript,
      startNewChat,
      selectThread,
      toggleArchiveThread,
      deleteThreadFrontendOnly,
      stopStreaming,
      cancelOrder,
      refreshAuthoritativeState,
      invalidateLocalConfirmation,
    }),
    [
      messages,
      threads,
      activeThreadId,
      cart,
      preferences,
      contextualOptions,
      orders,
      pendingConfirmation,
      isBootstrapping,
      isStreaming,
      voiceAvailable,
      kitchensOpen,
      sessionDurable,
      connectionBanner,
      cancellingOrderId,
      sendMessage,
      submitVoiceUtterance,
      upsertVoiceTranscript,
      startNewChat,
      selectThread,
      toggleArchiveThread,
      deleteThreadFrontendOnly,
      stopStreaming,
      cancelOrder,
      refreshAuthoritativeState,
      invalidateLocalConfirmation,
    ]
  );

  return (
    <WorkspaceContext.Provider value={value}>
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error("useWorkspace must be used inside WorkspaceProvider");
  }
  return ctx;
}
