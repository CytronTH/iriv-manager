import React, { useRef, useState } from "react";
import { Terminal, Send, Trash2, Activity, Globe } from "lucide-react";
import { api } from "../api/client";
import { useI18n } from "../i18n";

interface ConsoleEntry {
  id: number;
  ts: string;
  command: string;
  raw: string;
  ok: boolean;
  duration_ms: number;
}

const QUICK_COMMANDS = [
  "ATI",
  "AT+CPIN?",
  "AT+CSQ",
  'AT+QENG="servingcell"',
  "AT+COPS?",
  "AT+CGDCONT?",
  "AT+CGPADDR=1",
  'AT+QCFG="usbnet"',
];

export const ConsolePage: React.FC<{
  notify: (type: "success" | "error" | "warn", msg: string) => void;
}> = ({ notify }) => {
  const { t } = useI18n();
  const [command, setCommand] = useState("");
  const [entries, setEntries] = useState<ConsoleEntry[]>([]);
  const [history, setHistory] = useState<string[]>([]);
  const [histIdx, setHistIdx] = useState(-1);
  const [sending, setSending] = useState(false);
  const outputEndRef = useRef<HTMLDivElement | null>(null);

  // Ping & DNS Diagnostics
  const [pingTarget, setPingTarget] = useState("8.8.8.8");
  const [pingCount, setPingCount] = useState(4);
  const [pingOutput, setPingOutput] = useState("");
  const [pingBusy, setPingBusy] = useState(false);

  const [dnsHost, setDnsHost] = useState("google.com");
  const [dnsOutput, setDnsOutput] = useState("");
  const [dnsBusy, setDnsBusy] = useState(false);

  const sendCommand = async (cmdText: string) => {
    const cleaned = cmdText.trim();
    if (!cleaned) return;
    setSending(true);
    try {
      const res = await api.sendAt(cleaned);
      setEntries((prev) => [
        ...prev,
        {
          id: Date.now() + Math.random(),
          ts: new Date().toLocaleTimeString(),
          command: res.command,
          raw: res.raw || res.error || "",
          ok: res.ok,
          duration_ms: res.duration_ms,
        },
      ]);
      setHistory((prev) => [cleaned, ...prev.filter((c) => c !== cleaned)].slice(0, 50));
      setHistIdx(-1);
      setCommand("");
      setTimeout(() => outputEndRef.current?.scrollIntoView({ behavior: "smooth" }), 50);
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "AT command failed");
    } finally {
      setSending(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowUp" && history.length > 0) {
      e.preventDefault();
      const next = Math.min(histIdx + 1, history.length - 1);
      setHistIdx(next);
      setCommand(history[next]);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      const next = histIdx - 1;
      setHistIdx(next);
      setCommand(next >= 0 ? history[next] : "");
    }
  };

  const handlePing = async (e: React.FormEvent) => {
    e.preventDefault();
    setPingBusy(true);
    setPingOutput("Running ping...");
    try {
      const res = await api.pingTest(pingTarget, pingCount);
      setPingOutput(res.output);
    } catch (err) {
      setPingOutput(err instanceof Error ? err.message : "Ping failed");
    } finally {
      setPingBusy(false);
    }
  };

  const handleDns = async (e: React.FormEvent) => {
    e.preventDefault();
    setDnsBusy(true);
    setDnsOutput("Resolving...");
    try {
      const res = await api.dnsTest(dnsHost);
      setDnsOutput(
        res.ok
          ? `Resolved ${res.hostname} in ${res.duration_ms} ms:\n${res.addresses.join("\n")}`
          : `DNS lookup failed: ${res.error}`
      );
    } catch (err) {
      setDnsOutput(err instanceof Error ? err.message : "DNS test failed");
    } finally {
      setDnsBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* AT Command Console */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div>
            <div className="flex items-center gap-2">
              <Terminal className="w-5 h-5 text-emerald-600" />
              <h2 className="font-bold text-slate-900">{t("atConsoleTitle")}</h2>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">{t("atConsoleDesc")}</p>
          </div>
          <button
            onClick={() => setEntries([])}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5" />
            {t("clearTerminal")}
          </button>
        </div>

        {/* Quick Preset Chips */}
        <div className="mb-3">
          <p className="text-[11px] font-semibold text-slate-500 mb-1.5">{t("quickCommands")}</p>
          <div className="flex flex-wrap gap-1.5">
            {QUICK_COMMANDS.map((cmd) => (
              <button
                key={cmd}
                disabled={sending}
                onClick={() => sendCommand(cmd)}
                className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-emerald-50 hover:text-emerald-800 hover:border-emerald-300 border border-slate-200 font-mono text-xs text-slate-700 transition cursor-pointer"
              >
                {cmd}
              </button>
            ))}
          </div>
        </div>

        {/* Terminal Viewport */}
        <div className="bg-slate-950 text-slate-100 rounded-xl p-4 h-72 overflow-y-auto font-mono text-xs space-y-3 border border-slate-800">
          {entries.length === 0 ? (
            <p className="text-slate-500">
              # Ready. Click a preset above or type an AT command below (e.g. ATI, AT+CSQ).
            </p>
          ) : (
            entries.map((e) => (
              <div key={e.id} className="space-y-1">
                <div className="flex items-center justify-between text-slate-400">
                  <span>
                    <span className="text-emerald-400">&gt; </span>
                    <span className="text-white font-semibold">{e.command}</span>
                  </span>
                  <span className="text-[10px]">
                    {e.ts} • {e.duration_ms}ms
                  </span>
                </div>
                <pre
                  className={`whitespace-pre-wrap pl-3 border-l-2 ${
                    e.ok ? "border-emerald-500/60 text-emerald-200" : "border-rose-500/60 text-rose-300"
                  }`}
                >
                  {e.raw}
                </pre>
              </div>
            ))
          )}
          <div ref={outputEndRef} />
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendCommand(command);
          }}
          className="mt-3 flex gap-2"
        >
          <input
            type="text"
            value={command}
            onChange={(e) => setCommand(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={t("atInputPlaceholder")}
            className="flex-1 px-3.5 py-2.5 rounded-xl border border-slate-300 font-mono text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />
          <button
            type="submit"
            disabled={sending || !command.trim()}
            className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50 cursor-pointer"
          >
            <Send className="w-4 h-4" />
            {t("sendBtn")}
          </button>
        </form>
      </div>

      {/* Ping & DNS Diagnostics */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
          <div className="flex items-center gap-2">
            <Activity className="w-5 h-5 text-sky-600" />
            <h3 className="font-semibold text-slate-900 text-sm">{t("pingDiagTitle")}</h3>
          </div>
          <form onSubmit={handlePing} className="flex gap-2">
            <input
              type="text"
              value={pingTarget}
              onChange={(e) => setPingTarget(e.target.value)}
              className="flex-1 px-3 py-2 rounded-xl border border-slate-300 font-mono text-xs"
            />
            <input
              type="number"
              min={1}
              max={10}
              value={pingCount}
              onChange={(e) => setPingCount(Number(e.target.value))}
              className="w-16 px-2.5 py-2 rounded-xl border border-slate-300 font-mono text-xs"
            />
            <button
              type="submit"
              disabled={pingBusy}
              className="px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
            >
              {t("runPing")}
            </button>
          </form>
          {pingOutput && (
            <pre className="bg-slate-950 text-slate-200 rounded-xl p-3 font-mono text-[11px] overflow-x-auto whitespace-pre-wrap">
              {pingOutput}
            </pre>
          )}
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
          <div className="flex items-center gap-2">
            <Globe className="w-5 h-5 text-emerald-600" />
            <h3 className="font-semibold text-slate-900 text-sm">{t("dnsDiagTitle")}</h3>
          </div>
          <form onSubmit={handleDns} className="flex gap-2">
            <input
              type="text"
              value={dnsHost}
              onChange={(e) => setDnsHost(e.target.value)}
              className="flex-1 px-3 py-2 rounded-xl border border-slate-300 font-mono text-xs"
            />
            <button
              type="submit"
              disabled={dnsBusy}
              className="px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
            >
              {t("runDns")}
            </button>
          </form>
          {dnsOutput && (
            <pre className="bg-slate-950 text-slate-200 rounded-xl p-3 font-mono text-[11px] overflow-x-auto whitespace-pre-wrap">
              {dnsOutput}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
};
