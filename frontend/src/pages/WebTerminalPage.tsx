import React, { useCallback, useEffect, useRef, useState } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import {
  TerminalSquare,
  RefreshCw,
  Trash2,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  Zap,
} from "lucide-react";
import { useI18n } from "../i18n";

type ConnState = "connecting" | "connected" | "disconnected";

const DIAGNOSTIC_SNIPPETS: { label: string; cmd: string }[] = [
  { label: "System & Uptime", cmd: "uname -a && uptime\r" },
  { label: "IP & Routes", cmd: "ip a && ip r\r" },
  { label: "USB / 4G Modem", cmd: "lsusb\r" },
  { label: "NetworkManager", cmd: "nmcli dev status\r" },
  { label: "Service Status", cmd: "systemctl status iriv-manager --no-pager\r" },
  { label: "Recent Logs", cmd: "journalctl -u iriv-manager -n 20 --no-pager\r" },
  { label: "Disk & RAM", cmd: "free -h && df -h\r" },
];

export const WebTerminalPage: React.FC<{
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ notify }) => {
  const { t } = useI18n();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const termRef = useRef<Terminal | null>(null);
  const fitRef = useRef<FitAddon | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const [connState, setConnState] = useState<ConnState>("connecting");
  const [shellLabel, setShellLabel] = useState<string>("");
  const [fontSize, setFontSize] = useState<number>(13);
  const [fullscreen, setFullscreen] = useState<boolean>(false);

  const sendResize = useCallback(() => {
    const term = termRef.current;
    const fit = fitRef.current;
    const ws = wsRef.current;
    if (!term || !fit) return;
    try {
      fit.fit();
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
      }
    } catch {
      // ignore transient layout errors
    }
  }, []);

  const connect = useCallback(() => {
    const term = termRef.current;
    if (!term) return;

    if (wsRef.current) {
      try {
        wsRef.current.close();
      } catch {
        // ignore
      }
      wsRef.current = null;
    }

    setConnState("connecting");
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${window.location.host}/api/remote/terminal/ws`;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      setConnState("connected");
      sendResize();
      term.focus();
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "output" && typeof msg.data === "string") {
          term.write(msg.data);
        } else if (msg.type === "status") {
          setShellLabel(msg.shell ? `${msg.shell} (${msg.mode})` : "");
        } else if (msg.type === "exit") {
          term.writeln(`\r\n\x1b[33m[Session ended: ${msg.reason || "closed"}]\x1b[0m`);
          setConnState("disconnected");
        } else if (msg.type === "error") {
          term.writeln(`\r\n\x1b[31m[Error: ${msg.message || "unknown"}]\x1b[0m`);
        }
      } catch {
        // ignore malformed frames
      }
    };

    ws.onerror = () => {
      setConnState("disconnected");
    };

    ws.onclose = (ev) => {
      if (wsRef.current === ws) {
        wsRef.current = null;
      }
      setConnState("disconnected");
      if (ev.code === 4401) {
        notify("error", "Terminal authentication expired or support session revoked");
      } else if (ev.code === 4429) {
        notify("warn", "Maximum concurrent terminal sessions reached");
      }
    };
  }, [notify, sendResize]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const term = new Terminal({
      cursorBlink: true,
      fontSize,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace',
      theme: {
        background: "#020617",
        foreground: "#e2e8f0",
        cursor: "#34d399",
        selectionBackground: "#334155",
      },
      scrollback: 2000,
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(el);
    fit.fit();

    termRef.current = term;
    fitRef.current = fit;

    const dataDisp = term.onData((data) => {
      const ws = wsRef.current;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "input", data }));
      }
    });

    const observer = new ResizeObserver(() => {
      sendResize();
    });
    observer.observe(el);

    connect();

    // Periodic keepalive ping so Cloudflare Tunnel doesn't drop idle WebSockets
    const pingTimer = setInterval(() => {
      const ws = wsRef.current;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "ping" }));
      }
    }, 25000);

    return () => {
      clearInterval(pingTimer);
      observer.disconnect();
      dataDisp.dispose();
      if (wsRef.current) {
        try {
          wsRef.current.close();
        } catch {
          // ignore
        }
        wsRef.current = null;
      }
      term.dispose();
      termRef.current = null;
      fitRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (termRef.current) {
      termRef.current.options.fontSize = fontSize;
      sendResize();
    }
  }, [fontSize, sendResize]);

  useEffect(() => {
    const timer = setTimeout(() => sendResize(), 50);
    return () => clearTimeout(timer);
  }, [fullscreen, sendResize]);

  const sendSnippet = (cmd: string) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      notify("warn", t("terminalDisconnected"));
      return;
    }
    ws.send(JSON.stringify({ type: "input", data: cmd }));
    termRef.current?.focus();
  };

  const handleClear = () => {
    termRef.current?.clear();
    termRef.current?.focus();
  };

  return (
    <div
      className={
        fullscreen
          ? "fixed inset-0 z-50 bg-slate-950 p-4 flex flex-col gap-3"
          : "space-y-4"
      }
    >
      {/* Header & Controls */}
      <div
        className={`rounded-2xl border p-4 shadow-xs flex flex-wrap items-center justify-between gap-3 ${
          fullscreen
            ? "bg-slate-900 border-slate-800 text-slate-100"
            : "bg-white border-slate-200 text-slate-900"
        }`}
      >
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-slate-900 text-emerald-400 border border-slate-700 flex items-center justify-center shrink-0">
            <TerminalSquare className="w-5 h-5" />
          </div>
          <div>
            <h2 className={`font-bold text-base ${fullscreen ? "text-white" : "text-slate-900"}`}>
              {t("terminalTitle")}
            </h2>
            <p className={`text-xs ${fullscreen ? "text-slate-400" : "text-slate-500"}`}>
              {t("terminalSubtitle")}
              {shellLabel && <span className="font-mono ml-2">[{shellLabel}]</span>}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border ${
              connState === "connected"
                ? "bg-emerald-500/15 text-emerald-600 border-emerald-500/30"
                : connState === "connecting"
                ? "bg-amber-500/15 text-amber-600 border-amber-500/30"
                : "bg-rose-500/15 text-rose-600 border-rose-500/30"
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full ${
                connState === "connected"
                  ? "bg-emerald-500"
                  : connState === "connecting"
                  ? "bg-amber-500 animate-pulse"
                  : "bg-rose-500"
              }`}
            />
            {connState === "connected"
              ? t("terminalConnected")
              : connState === "connecting"
              ? t("terminalConnecting")
              : t("terminalDisconnected")}
          </span>

          <div className="inline-flex items-center rounded-xl border border-slate-300/60 overflow-hidden text-xs">
            <button
              onClick={() => setFontSize((s) => Math.max(10, s - 1))}
              className="px-2 py-1.5 hover:bg-slate-200/60 cursor-pointer"
              title="Smaller font"
            >
              <Minus className="w-3.5 h-3.5" />
            </button>
            <span className="px-2 font-mono">{fontSize}px</span>
            <button
              onClick={() => setFontSize((s) => Math.min(22, s + 1))}
              className="px-2 py-1.5 hover:bg-slate-200/60 cursor-pointer"
              title="Larger font"
            >
              <Plus className="w-3.5 h-3.5" />
            </button>
          </div>

          <button
            onClick={handleClear}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer ${
              fullscreen
                ? "bg-slate-800 hover:bg-slate-700 text-slate-200"
                : "bg-slate-100 hover:bg-slate-200 text-slate-700"
            }`}
          >
            <Trash2 className="w-3.5 h-3.5" />
            {t("terminalClear")}
          </button>

          <button
            onClick={() => {
              termRef.current?.reset();
              connect();
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            {t("terminalReconnect")}
          </button>

          <button
            onClick={() => setFullscreen((f) => !f)}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer ${
              fullscreen
                ? "bg-slate-800 hover:bg-slate-700 text-slate-200"
                : "bg-slate-900 hover:bg-slate-800 text-white"
            }`}
          >
            {fullscreen ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
            {fullscreen ? t("terminalExitFullscreen") : t("terminalFullscreen")}
          </button>
        </div>
      </div>

      {/* Quick Diagnostic Snippets */}
      <div
        className={`rounded-2xl border px-4 py-3 flex flex-wrap items-center gap-2 ${
          fullscreen
            ? "bg-slate-900 border-slate-800"
            : "bg-white border-slate-200 shadow-xs"
        }`}
      >
        <span
          className={`inline-flex items-center gap-1.5 text-xs font-semibold mr-1 ${
            fullscreen ? "text-slate-300" : "text-slate-600"
          }`}
        >
          <Zap className="w-3.5 h-3.5 text-amber-500" />
          {t("terminalSnippetsTitle")}:
        </span>
        {DIAGNOSTIC_SNIPPETS.map((item) => (
          <button
            key={item.label}
            onClick={() => sendSnippet(item.cmd)}
            className={`px-2.5 py-1 rounded-lg text-xs font-mono transition cursor-pointer ${
              fullscreen
                ? "bg-slate-800 hover:bg-slate-700 text-emerald-300 border border-slate-700"
                : "bg-slate-100 hover:bg-emerald-50 hover:text-emerald-800 text-slate-700 border border-slate-200"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {/* Xterm Terminal Container */}
      <div
        className={`rounded-2xl bg-slate-950 border border-slate-800 p-3 shadow-md overflow-hidden ${
          fullscreen ? "flex-1 min-h-0" : "h-[520px]"
        }`}
      >
        <div ref={containerRef} className="w-full h-full" />
      </div>
    </div>
  );
};
