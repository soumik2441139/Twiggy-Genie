import { Component, useState, type ErrorInfo, type ReactNode } from "react";
import { Loader2, X } from "lucide-react";
import { AuthView } from "./components/AuthView";
import { CartPanel } from "./components/CartPanel";
import { ChatPane } from "./components/ChatPane";
import { ChatsDrawer } from "./components/ChatsDrawer";
import { ContextBanner } from "./components/ContextBanner";
import { GroupOrderDrawer } from "./components/GroupOrderDrawer";
import { OrdersDrawer } from "./components/OrdersDrawer";
import { ProfileDrawer } from "./components/ProfileDrawer";
import { TopHeader } from "./components/TopHeader";
import { AuthProvider, useAuth } from "./state/auth";
import { WorkspaceProvider } from "./state/workspace";

function AuthenticatedWorkspace() {
  const initialInvite =
    typeof window !== "undefined"
      ? new URLSearchParams(window.location.search).get("group_invite")
      : null;

  const [chatsOpen, setChatsOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [ordersOpen, setOrdersOpen] = useState(false);
  const [groupOpen, setGroupOpen] = useState(Boolean(initialInvite));
  const [mobileCartOpen, setMobileCartOpen] = useState(false);

  return (
    <WorkspaceProvider>
      <div className="flex h-full flex-col bg-[#FDF9F3] text-[#1C1C18]">
        <TopHeader
          onOpenChats={() => setChatsOpen(true)}
          onOpenProfile={() => setProfileOpen(true)}
          onOpenOrders={() => setOrdersOpen(true)}
          onOpenGroup={() => setGroupOpen(true)}
          onOpenMobileCart={() => setMobileCartOpen(true)}
        />
        <ContextBanner />

        {/* Concept A · Calm 1360px Editorial Workspace with 380px Coordinated Live Cart */}
        <div className="mx-auto flex min-h-0 w-full max-w-[1360px] flex-1">
          <div className="flex min-h-0 flex-1 flex-col">
            <ChatPane />
          </div>

          <div className="hidden border-l border-[#DFC0B7]/75 bg-[#F7F3ED]/60 lg:block lg:w-[380px] lg:shrink-0">
            <CartPanel />
          </div>
        </div>

        {/* Concept C · Mobile Expandable Cart Sheet */}
        {mobileCartOpen && (
          <div
            className="fixed inset-0 z-40 flex items-end bg-[#1C1C18]/35 lg:hidden"
            role="dialog"
            aria-modal="true"
            aria-label="Your Order"
            onClick={(e) => {
              if (e.target === e.currentTarget) setMobileCartOpen(false);
            }}
          >
            <div className="flex max-h-[85vh] w-full flex-col rounded-t-[24px] bg-[#FDF9F3] shadow-xl">
              <div className="flex items-center justify-between rounded-t-[24px] border-b border-[#DFC0B7]/75 bg-white px-5 py-3.5">
                <span className="font-editorial text-base font-semibold text-[#1C1C18]">
                  Your Order &amp; Tracking
                </span>
                <button
                  type="button"
                  onClick={() => setMobileCartOpen(false)}
                  aria-label="Close cart"
                  className="rounded-full p-2 text-[#58423B] hover:bg-[#F1EDE7]"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
              <div className="overflow-y-auto">
                <CartPanel />
              </div>
            </div>
          </div>
        )}

        <ChatsDrawer open={chatsOpen} onClose={() => setChatsOpen(false)} />
        <ProfileDrawer
          open={profileOpen}
          onClose={() => setProfileOpen(false)}
        />
        <OrdersDrawer open={ordersOpen} onClose={() => setOrdersOpen(false)} />
        <GroupOrderDrawer
          open={groupOpen}
          initialInviteToken={initialInvite}
          onClose={() => setGroupOpen(false)}
        />
      </div>
    </WorkspaceProvider>
  );
}

function AppShell() {
  const { status } = useAuth();

  if (status === "bootstrapping") {
    return (
      <div className="flex h-full items-center justify-center bg-[#FDF9F3] text-sm text-[#58423B]">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#972B07]" />
        Restoring your Twiggy Genie session…
      </div>
    );
  }

  if (status !== "authenticated") {
    return <AuthView />;
  }

  return <AuthenticatedWorkspace />;
}

class AppErrorBoundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error is displayed via fallback UI.
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex h-full flex-col items-center justify-center gap-3 bg-[#FDF9F3] px-6 text-center text-[#1C1C18]">
          <p className="font-editorial text-lg font-semibold">
            Something went wrong loading Twiggy Genie
          </p>
          <p className="max-w-md text-xs text-[#58423B]">
            {this.state.error.message || "Unexpected rendering error."}
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="rounded-full bg-[#972B07] px-5 py-2 text-xs font-semibold text-white hover:bg-[#7A2205]"
          >
            Reload page
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

export function App() {
  return (
    <AppErrorBoundary>
      <AuthProvider>
        <AppShell />
      </AuthProvider>
    </AppErrorBoundary>
  );
}
