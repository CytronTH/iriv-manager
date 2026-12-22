import React, { useState } from "react";
import {
  Server,
  LayoutDashboard,
  Cpu,
  Network,
  ShieldAlert,
  Terminal,
  Settings,
  LogOut,
  Globe,
  Menu,
  X,
  AlertTriangle,
  Boxes,
  Cloud,
  TerminalSquare,
  Power,
  DownloadCloud,
  Monitor,
  BellRing,
  ScrollText,
} from "lucide-react";
import { useI18n } from "../i18n";
import type { RemoteStatus, UpdaterStatus, UserInfo } from "../api/client";

export type PageId =
  | "overview"
  | "oled"
  | "notifications"
  | "dashboard"
  | "sim"
  | "network"
  | "watchdog"
  | "console"
  | "remote"
  | "terminal"
  | "services"
  | "settings";

interface LayoutProps {
  user: UserInfo;
  activePage: PageId;
  onSelectPage: (page: PageId) => void;
  onLogout: () => void;
  remoteStatus: RemoteStatus | null;
  onQuickStopRemote: () => void;
  updaterStatus: UpdaterStatus | null;
  children: React.ReactNode;
}

interface NavGroup {
  title: string;
  items: { id: PageId; label: string; icon: React.ComponentType<{ className?: string }> }[];
}

export const Layout: React.FC<LayoutProps> = ({
  user,
  activePage,
  onSelectPage,
  onLogout,
  remoteStatus,
  onQuickStopRemote,
  updaterStatus,
  children,
}) => {
  const { lang, setLang, t } = useI18n();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [updateBannerDismissed, setUpdateBannerDismissed] = useState(false);

  const navGroups: NavGroup[] = [
    {
      title: t("groupPlatform"),
      items: [
        { id: "overview", label: t("navOverview"), icon: Server },
        { id: "oled", label: t("navOled"), icon: Monitor },
        { id: "notifications", label: t("navNotifications"), icon: BellRing },
      ],
    },
    {
      title: t("groupCellular"),
      items: [
        { id: "dashboard", label: t("navDashboard"), icon: LayoutDashboard },
        { id: "sim", label: t("navSimApn"), icon: Cpu },
        { id: "network", label: t("navNetwork"), icon: Network },
        { id: "watchdog", label: t("navWatchdog"), icon: ShieldAlert },
        { id: "console", label: t("navConsole"), icon: Terminal },
      ],
    },
    {
      title: t("groupRemote"),
      items: [
        { id: "remote", label: t("navRemote"), icon: Cloud },
        { id: "terminal", label: t("navTerminal"), icon: TerminalSquare },
      ],
    },
    {
      title: t("groupSystem"),
      items: [
        { id: "services", label: t("navServices"), icon: ScrollText },
        { id: "settings", label: t("navSettings"), icon: Settings },
      ],
    },
  ];

  const handleNav = (id: PageId) => {
    onSelectPage(id);
    setMobileOpen(false);
  };

  const renderNavGroups = () => (
    <nav className="flex-1 p-3 space-y-5 overflow-y-auto">
      {navGroups.map((group) => (
        <div key={group.title}>
          <p className="px-3.5 mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            {group.title}
          </p>
          <div className="space-y-1">
            {group.items.map((item) => {
              const Icon = item.icon;
              const active = activePage === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => handleNav(item.id)}
                  className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition cursor-pointer ${
                    active
                      ? "bg-emerald-600 text-white shadow-xs"
                      : "text-slate-300 hover:bg-slate-800 hover:text-white"
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <span className="truncate flex-1 text-left">{item.label}</span>
                  {item.id === "remote" && remoteStatus?.state === "running" && (
                    <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse shrink-0" />
                  )}
                  {item.id === "settings" && updaterStatus?.update_available && (
                    <span className="w-2 h-2 rounded-full bg-sky-400 animate-pulse shrink-0" />
                  )}
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </nav>
  );

  return (
    <div className="min-h-screen flex bg-slate-100/80">
      {/* Sidebar Desktop */}
      <aside className="hidden lg:flex lg:flex-col w-64 bg-slate-900 text-slate-100 shrink-0 sticky top-0 h-screen">
        <div className="p-5 border-b border-slate-800">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center">
              <Boxes className="w-5 h-5 text-emerald-400" />
            </div>
            <div>
              <h1 className="font-bold text-sm tracking-tight text-white leading-tight">
                {t("appName")}
              </h1>
              <p className="text-[11px] text-slate-400">Cytron IRIV Series</p>
            </div>
          </div>
          <div className="mt-3">
            <span
              className={`inline-flex items-center gap-1.5 text-[11px] font-medium px-2.5 py-0.5 rounded-full ${
                user.mode === "mock"
                  ? "bg-amber-500/20 text-amber-300 border border-amber-500/30"
                  : "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
              }`}
            >
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  user.mode === "mock" ? "bg-amber-400" : "bg-emerald-400"
                }`}
              />
              {user.mode === "mock" ? t("mockModeBadge") : t("hardwareModeBadge")}
            </span>
          </div>
        </div>

        {renderNavGroups()}

        <div className="p-3 border-t border-slate-800 space-y-2">
          <div className="flex items-center justify-between px-3 py-1.5 text-xs text-slate-400">
            <span className="truncate">
              {user.role === "support" ? t("remoteSupportRoleBadge") : `Admin: ${user.username}`}
            </span>
            <button
              onClick={() => setLang(lang === "th" ? "en" : "th")}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-slate-800 text-slate-200 hover:bg-slate-700 cursor-pointer"
            >
              <Globe className="w-3.5 h-3.5" />
              {lang === "th" ? "TH" : "EN"}
            </button>
          </div>
          <button
            onClick={onLogout}
            className="w-full flex items-center gap-2.5 px-3.5 py-2 rounded-xl text-sm text-slate-300 hover:bg-rose-950/60 hover:text-rose-200 transition cursor-pointer"
          >
            <LogOut className="w-4 h-4" />
            <span>{t("logout")}</span>
          </button>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden flex">
          <div className="fixed inset-0 bg-slate-950/60" onClick={() => setMobileOpen(false)} />
          <div className="relative z-50 w-64 bg-slate-900 text-slate-100 flex flex-col">
            <div className="p-4 flex items-center justify-between border-b border-slate-800">
              <span className="font-bold text-sm">{t("appName")}</span>
              <button onClick={() => setMobileOpen(false)} className="text-slate-400 hover:text-white">
                <X className="w-5 h-5" />
              </button>
            </div>
            {renderNavGroups()}
            <div className="p-3 border-t border-slate-800">
              <button
                onClick={onLogout}
                className="w-full flex items-center gap-2 px-3 py-2 rounded-xl text-sm text-rose-300 hover:bg-rose-950/60"
              >
                <LogOut className="w-4 h-4" />
                {t("logout")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="lg:hidden bg-white border-b border-slate-200 px-4 py-3 flex items-center justify-between sticky top-0 z-30">
          <div className="flex items-center gap-2.5">
            <button onClick={() => setMobileOpen(true)} className="p-1.5 rounded-lg hover:bg-slate-100">
              <Menu className="w-5 h-5 text-slate-700" />
            </button>
            <span className="font-bold text-sm text-slate-900">{t("appName")}</span>
          </div>
          <button
            onClick={() => setLang(lang === "th" ? "en" : "th")}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 text-xs font-semibold text-slate-700"
          >
            <Globe className="w-3.5 h-3.5" />
            {lang === "th" ? "ไทย / EN" : "EN / ไทย"}
          </button>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">
          {remoteStatus?.state === "running" && (
            <div className="mb-5 flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-xl bg-emerald-50 border border-emerald-300 text-emerald-950 text-xs sm:text-sm shadow-xs">
              <div className="flex items-center gap-2.5 min-w-0">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse shrink-0" />
                <span className="font-semibold shrink-0">{t("remoteBannerActive")}</span>
                {remoteStatus.public_url && (
                  <span className="font-mono text-xs text-emerald-800 truncate hidden sm:inline">
                    {remoteStatus.public_url}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {activePage !== "remote" && (
                  <button
                    onClick={() => onSelectPage("remote")}
                    className="text-xs font-semibold px-3 py-1 rounded-lg bg-emerald-200/80 hover:bg-emerald-300/80 text-emerald-950 cursor-pointer"
                  >
                    {t("remoteBannerManage")}
                  </button>
                )}
                <button
                  onClick={onQuickStopRemote}
                  className="inline-flex items-center gap-1 text-xs font-semibold px-3 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white cursor-pointer"
                >
                  <Power className="w-3 h-3" />
                  {t("remoteBannerStop")}
                </button>
              </div>
            </div>
          )}
          {updaterStatus?.update_available &&
            updaterStatus.latest &&
            !updateBannerDismissed &&
            activePage !== "settings" && (
              <div className="mb-5 flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-xl bg-sky-50 border border-sky-200 text-sky-950 text-xs sm:text-sm shadow-xs">
                <div className="flex items-center gap-2.5 min-w-0">
                  <DownloadCloud className="w-4 h-4 text-sky-600 shrink-0" />
                  <span className="font-semibold">{t("updaterBannerAvailable")}:</span>
                  <span className="font-mono font-bold text-sky-800">
                    {updaterStatus.latest.channel === "release"
                      ? `v${updaterStatus.latest.version.replace(/^v/, "")}`
                      : updaterStatus.latest.version}
                  </span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => onSelectPage("settings")}
                    className="text-xs font-semibold px-3 py-1 rounded-lg bg-sky-600 hover:bg-sky-700 text-white cursor-pointer"
                  >
                    {t("updaterBannerAction")}
                  </button>
                  <button
                    onClick={() => setUpdateBannerDismissed(true)}
                    className="p-1 text-sky-700 hover:text-sky-950 cursor-pointer"
                    aria-label="Dismiss"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>
            )}
          {user.must_change_password && user.role === "admin" && activePage !== "settings" && (
            <div className="mb-5 flex items-center justify-between gap-3 px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                <span>{t("defaultPasswordWarn")}</span>
              </div>
              <button
                onClick={() => onSelectPage("settings")}
                className="text-xs font-semibold px-3 py-1 rounded-lg bg-amber-200/80 hover:bg-amber-300/80 text-amber-950 shrink-0 cursor-pointer"
              >
                {t("navSettings")}
              </button>
            </div>
          )}
          {children}
        </main>
      </div>
    </div>
  );
};
