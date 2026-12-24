import { useState } from "react";
import { Loader2, X } from "lucide-react";
import { AuthView } from "./components/AuthView";
import { CartPanel } from "./components/CartPanel";
import { ChatPane } from "./components/ChatPane";
import { ContextBanner } from "./components/ContextBanner";
import { OrdersDrawer } from "./components/OrdersDrawer";
import { ProfileDrawer } from "./components/ProfileDrawer";
import { TopHeader } from "./components/TopHeader";
import { AuthProvider, useAuth } from "./state/auth";
import { WorkspaceProvider } from "./state/workspace";

function AuthenticatedWorkspace() {
  const [profileOpen, setProfileOpen] = useState(false);
  const [ordersOpen, setOrdersOpen] = useState(false);
  const [mobileCartOpen, setMobileCartOpen] = useState(false);

  return (
    <WorkspaceProvider>
      <div className="flex h-full flex-col bg-[#FAF8F5] text-[#1C1917]">
        <TopHeader
          onOpenProfile={() => setProfileOpen(true)}
          onOpenOrders={() => setOrdersOpen(true)}
          onOpenMobileCart={() => setMobileCartOpen(true)}
        />
        <ContextBanner />

        <div className="mx-auto flex min-h-0 w-full max-w-7xl flex-1">
          {/* Primary Genie conversation panel (~68% on desktop) */}
          <div className="flex min-h-0 flex-1 flex-col lg:w-[68%]">
            <ChatPane />
          </div>

          {/* Secondary authoritative live cart & order tracker panel (~32% on desktop) */}
          <div className="hidden border-l border-[#E7E2DB] bg-[#FAF8F5] lg:block lg:w-[32%] lg:min-w-[320px] lg:max-w-[400px]">
            <CartPanel />
          </div>
        </div>

        {/* Mobile cart drawer */}
        {mobileCartOpen && (
          <div
            className="fixed inset-0 z-40 flex items-end bg-black/30 lg:hidden"
            role="dialog"
            aria-modal="true"
            aria-label="Live cart"
          >
            <div className="flex max-h-[85vh] w-full flex-col rounded-t-2xl bg-[#FAF8F5] shadow-xl">
              <div className="flex items-center justify-between border-b border-[#E7E2DB] bg-white px-4 py-3 rounded-t-2xl">
                <span className="text-sm font-semibold">Cart &amp; Tracking</span>
                <button
                  type="button"
                  onClick={() => setMobileCartOpen(false)}
                  aria-label="Close cart"
                  className="rounded-lg p-1.5 text-[#57534E] hover:bg-[#F3EFE9]"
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
      </div>
    </WorkspaceProvider>
  );
}

function AppShell() {
  const { status } = useAuth();

  if (status === "bootstrapping") {
    return (
      <div className="flex h-full items-center justify-center bg-[#FAF8F5] text-sm text-[#57534E]">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#EA580C]" />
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
