import React from "react";
import { RotateCcw } from "lucide-react";
import { useI18n } from "../i18n";

interface SimSoftResetButtonProps {
  busy: boolean;
  cooldown: number;
  onTrigger: () => void;
}

export const SimSoftResetButton: React.FC<SimSoftResetButtonProps> = ({
  busy,
  cooldown,
  onTrigger,
}) => {
  const { t } = useI18n();
  const isDisabled = busy || cooldown > 0;

  return (
    <button
      type="button"
      disabled={isDisabled}
      onClick={onTrigger}
      title={t("simRecheckTooltip")}
      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[11px] font-semibold border transition ${
        isDisabled
          ? "bg-slate-100 text-slate-500 border-slate-200 cursor-not-allowed"
          : "bg-rose-50 hover:bg-rose-100 text-rose-700 border-rose-200 cursor-pointer"
      }`}
    >
      <RotateCcw className={`w-3 h-3 shrink-0 ${busy ? "animate-spin" : ""}`} />
      {busy ? (
        <span>{t("simRechecking")}</span>
      ) : cooldown > 0 ? (
        <span className="font-mono tabular-nums">
          {t("simRecheckCooldown")} ({cooldown}s)
        </span>
      ) : (
        <span>{t("simRecheckBtn")}</span>
      )}
    </button>
  );
};
