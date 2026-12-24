import { useState } from "react";
import { Loader2, X } from "lucide-react";
import { AuthView } from "./components/AuthView";
import { CartPanel } from "./components/CartPanel";
import { ChatPane } from "./components/ChatPane";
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

  const [profileOpen, setProfileOpen] = useState(false);
  const [ordersOpen, setOrdersOpen] = useState(false);
  const [groupOpen, setGroupOpen] = useState(Boolean(initialInvite));
  const [mobileCartOpen, setMobileCartOpen] = useState(false);

  return (
    <WorkspaceProvider>
      <div className="flex h-full flex-col bg-[#FDF9F3] text-[#1C1C18]">
        <TopHeader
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

export function App() {
  return (
    <AuthProvider>
      <AppShell />
    </AuthProvider>
  );
}
