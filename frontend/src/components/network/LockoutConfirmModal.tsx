import React from "react";
import { AlertTriangle, X } from "lucide-react";
import { useI18n } from "../../i18n";

export const LockoutConfirmModal: React.FC<{
  open: boolean;
  iface: string;
  clientIp: string;
  onCancel: () => void;
  onConfirm: () => void;
}> = ({ open, iface, clientIp, onCancel, onConfirm }) => {
  const { t } = useI18n();
  if (!open) return null;

  const bodyText = t("lockoutBody")
    .replace("{iface}", iface)
    .replace("{ip}", clientIp || "current session");

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-[1px]">
      <div className="bg-white rounded-2xl border border-amber-300 shadow-xl max-w-md w-full p-6 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5 text-amber-800">
            <div className="w-10 h-10 rounded-xl bg-amber-100 flex items-center justify-center shrink-0">
              <AlertTriangle className="w-5 h-5 text-amber-600" />
            </div>
            <h3 className="font-bold text-sm sm:text-base text-slate-900">{t("lockoutTitle")}</h3>
          </div>
          <button
            type="button"
            onClick={onCancel}
            className="text-slate-400 hover:text-slate-600 p-1 rounded-lg cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <p className="text-xs sm:text-sm text-slate-700 leading-relaxed bg-amber-50/70 border border-amber-200 rounded-xl p-3.5">
          {bodyText}
        </p>

        <div className="flex items-center justify-end gap-2.5 pt-2">
          <button
            type="button"
            onClick={onCancel}
            className="px-4 py-2 rounded-xl border border-slate-300 text-slate-700 hover:bg-slate-50 text-xs font-semibold cursor-pointer"
          >
            {t("cancel")}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold cursor-pointer"
          >
            {t("lockoutConfirmBtn")}
          </button>
        </div>
      </div>
    </div>
  );
};
