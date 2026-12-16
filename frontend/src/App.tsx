import React, { useCallback, useEffect, useState } from "react";
import { api, type UserInfo } from "./api/client";
import { Layout, type PageId } from "./components/Layout";
import { ToastContainer, type ToastItem } from "./components/Toast";
import { ConsolePage } from "./pages/ConsolePage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { NetworkPage } from "./pages/NetworkPage";
import { OverviewPage } from "./pages/OverviewPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SimApnPage } from "./pages/SimApnPage";
import { WatchdogPage } from "./pages/WatchdogPage";

export default function App() {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [page, setPage] = useState<PageId>("overview");
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const notify = useCallback((type: "success" | "error" | "warn", message: string) => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, type, message }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const checkAuth = useCallback(async () => {
    try {
      const me = await api.me();
      setUser(me);
    } catch {
      setUser(null);
    } finally {
      setCheckingAuth(false);
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setUser(null);
    setPage("overview");
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-950 text-slate-300 text-sm">
        IRIV Manager...
      </div>
    );
  }

  if (!user) {
    return (
      <>
        <LoginPage onLoggedIn={(u) => setUser(u)} />
        <ToastContainer toasts={toasts} onDismiss={dismissToast} />
      </>
    );
  }

  return (
    <>
      <Layout user={user} activePage={page} onSelectPage={setPage} onLogout={handleLogout}>
        {page === "overview" && <OverviewPage onNavigate={setPage} notify={notify} />}
        {page === "dashboard" && <DashboardPage onNavigate={setPage} notify={notify} />}
        {page === "sim" && <SimApnPage notify={notify} />}
        {page === "network" && <NetworkPage notify={notify} />}
        {page === "watchdog" && <WatchdogPage notify={notify} />}
        {page === "console" && <ConsolePage notify={notify} />}
        {page === "settings" && (
          <SettingsPage onPasswordChanged={checkAuth} notify={notify} />
        )}
      </Layout>
      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </>
  );
}
