import { useCallback, useEffect, useState } from "react";

const STORAGE_KEY = "iriv_soft_reboot_until";
export const DEFAULT_SOFT_REBOOT_COOLDOWN_SEC = 20;

const listeners = new Set<() => void>();

function readUntilMs(): number {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return 0;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : 0;
  } catch {
    return 0;
  }
}

function writeUntilMs(untilMs: number): void {
  try {
    if (untilMs <= Date.now()) {
      window.sessionStorage.removeItem(STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(STORAGE_KEY, String(untilMs));
    }
  } catch {
    // ignore storage quota / privacy mode errors
  }
  listeners.forEach((fn) => fn());
}

function calcRemainingSeconds(): number {
  const diff = readUntilMs() - Date.now();
  if (diff <= 0) return 0;
  return Math.ceil(diff / 1000);
}

export function useSoftRebootCooldown() {
  const [cooldown, setCooldown] = useState<number>(() => calcRemainingSeconds());

  useEffect(() => {
    const sync = () => setCooldown(calcRemainingSeconds());
    listeners.add(sync);
    sync();

    const timer = window.setInterval(sync, 500);
    return () => {
      listeners.delete(sync);
      window.clearInterval(timer);
    };
  }, []);

  const startCooldown = useCallback((seconds: number = DEFAULT_SOFT_REBOOT_COOLDOWN_SEC) => {
    const sec = Math.max(0, Math.ceil(seconds));
    writeUntilMs(sec > 0 ? Date.now() + sec * 1000 : 0);
  }, []);

  const syncFromServer = useCallback((serverRemaining?: number) => {
    if (typeof serverRemaining !== "number" || serverRemaining <= 0) return;
    const current = calcRemainingSeconds();
    if (serverRemaining > current + 1) {
      writeUntilMs(Date.now() + serverRemaining * 1000);
    }
  }, []);

  return { cooldown, startCooldown, syncFromServer };
}
