import React from "react";
import { CheckCircle2, AlertTriangle, XCircle, X } from "lucide-react";

export interface ToastItem {
  id: number;
  type: "success" | "error" | "warn";
  message: string;
}

export const ToastContainer: React.FC<{
  toasts: ToastItem[];
  onDismiss: (id: number) => void;
}> = ({ toasts, onDismiss }) => {
  if (toasts.length === 0) return null;
  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-md">
      {toasts.map((toast) => {
        const styles =
          toast.type === "success"
            ? "bg-emerald-950 text-emerald-50 border-emerald-700"
            : toast.type === "warn"
            ? "bg-amber-950 text-amber-50 border-amber-700"
            : "bg-rose-950 text-rose-50 border-rose-700";
        const Icon =
          toast.type === "success" ? CheckCircle2 : toast.type === "warn" ? AlertTriangle : XCircle;
        return (
          <div
            key={toast.id}
            className={`flex items-start gap-2.5 px-4 py-3 rounded-xl border shadow-lg text-sm ${styles}`}
          >
            <Icon className="w-4 h-4 mt-0.5 shrink-0" />
            <span className="flex-1 leading-snug">{toast.message}</span>
            <button
              onClick={() => onDismiss(toast.id)}
              className="opacity-70 hover:opacity-100 transition"
              aria-label="Close"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        );
      })}
    </div>
  );
};
