import React, { useCallback, useEffect, useState } from "react";
import { api, type RemoteStatus, type UpdaterStatus, type UserInfo } from "./api/client";
import { Layout, type PageId } from "./components/Layout";
import { ToastContainer, type ToastItem } from "./components/Toast";
import { ConsolePage } from "./pages/ConsolePage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { NetworkPage } from "./pages/NetworkPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { OledPage } from "./pages/OledPage";
import { OverviewPage } from "./pages/OverviewPage";
import { RemoteSupportPage } from "./pages/RemoteSupportPage";
import { ServicesLogsPage } from "./pages/ServicesLogsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SimApnPage } from "./pages/SimApnPage";
import { WatchdogPage } from "./pages/WatchdogPage";
import { WebTerminalPage } from "./pages/WebTerminalPage";

export default function App() {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [page, setPage] = useState<PageId>("overview");
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [remoteStatus, setRemoteStatus] = useState<RemoteStatus | null>(null);
  const [updaterStatus, setUpdaterStatus] = useState<UpdaterStatus | null>(null);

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
      setRemoteStatus(null);
      setUpdaterStatus(null);
    } finally {
      setCheckingAuth(false);
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  const pollRemoteStatus = useCallback(async () => {
    if (!user) return;
    try {
      const st = await api.getRemoteStatus();
      setRemoteStatus(st);
    } catch {
      // ignore transient errors; if support session was revoked, re-check auth
      checkAuth();
    }
  }, [user, checkAuth]);

  useEffect(() => {
    if (!user) return;
    pollRemoteStatus();
    const timer = setInterval(pollRemoteStatus, 8000);
    return () => clearInterval(timer);
  }, [user, pollRemoteStatus]);

  useEffect(() => {
    if (!user) return;
    const pollUpdater = async () => {
      try {
        const st = await api.getUpdaterStatus();
        setUpdaterStatus(st);
      } catch {
        // ignore transient errors
      }
    };
    pollUpdater();
    const timer = setInterval(pollUpdater, 60000);
    return () => clearInterval(timer);
  }, [user]);

  const handleQuickStopRemote = async () => {
    try {
      const st = await api.stopTunnel();
      setRemoteStatus(st);
      notify("warn", "Remote Support tunnel stopped");
      if (user?.role === "support") {
        setUser(null);
      }
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Failed to stop tunnel");
    }
  };

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setUser(null);
    setRemoteStatus(null);
    setUpdaterStatus(null);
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
      <Layout
        user={user}
        activePage={page}
        onSelectPage={setPage}
        onLogout={handleLogout}
        remoteStatus={remoteStatus}
        onQuickStopRemote={handleQuickStopRemote}
        updaterStatus={updaterStatus}
      >
        {page === "overview" && <OverviewPage user={user} onNavigate={setPage} notify={notify} />}
        {page === "oled" && <OledPage user={user} notify={notify} />}
        {page === "notifications" && <NotificationsPage user={user} notify={notify} />}
        {page === "dashboard" && <DashboardPage user={user} onNavigate={setPage} notify={notify} />}
        {page === "sim" && <SimApnPage notify={notify} />}
        {page === "network" && <NetworkPage notify={notify} />}
        {page === "watchdog" && <WatchdogPage notify={notify} />}
        {page === "console" && <ConsolePage notify={notify} />}
        {page === "remote" && (
          <RemoteSupportPage
            user={user}
            onNavigate={setPage}
            onRemoteStatusChange={setRemoteStatus}
            notify={notify}
          />
        )}
        {page === "terminal" && <WebTerminalPage notify={notify} />}
        {page === "services" && <ServicesLogsPage user={user} notify={notify} />}
        {page === "settings" && (
          <SettingsPage
            user={user}
            remoteStatus={remoteStatus}
            onUpdaterStatusChange={setUpdaterStatus}
            onPasswordChanged={checkAuth}
            notify={notify}
          />
        )}
      </Layout>
      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </>
  );
}
