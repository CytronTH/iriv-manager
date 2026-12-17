import React, { useEffect, useRef } from "react";

interface OledPreviewCanvasProps {
  previewDataUrl: string;
  width?: number;
  height?: number;
  theme?: "cyan" | "white" | "yellow_blue";
  state?: "ACTIVE" | "DIMMED" | "SLEEPING" | "OFF" | "RELEASED";
  invert?: boolean;
  contrast?: number;
  scale?: number;
  compact?: boolean;
}

export const OledPreviewCanvas: React.FC<OledPreviewCanvasProps> = ({
  previewDataUrl,
  width = 128,
  height = 64,
  theme = "yellow_blue",
  state = "ACTIVE",
  invert = false,
  contrast = 200,
  scale = 3,
  compact = false,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const outW = width * scale;
    const outH = height * scale;
    canvas.width = outW;
    canvas.height = outH;

    // Matte dark OLED glass background
    ctx.fillStyle = "#06090f";
    ctx.fillRect(0, 0, outW, outH);

    if (!previewDataUrl || state === "OFF" || state === "SLEEPING" || state === "RELEASED") {
      return;
    }

    const img = new Image();
    img.onload = () => {
      const off = document.createElement("canvas");
      off.width = width;
      off.height = height;
      const octx = off.getContext("2d");
      if (!octx) return;
      octx.drawImage(img, 0, 0, width, height);
      const data = octx.getImageData(0, 0, width, height).data;

      ctx.fillStyle = "#06090f";
      ctx.fillRect(0, 0, outW, outH);

      const alphaBase =
        state === "DIMMED" ? 0.35 : Math.max(0.35, Math.min(1, 0.35 + (contrast / 255) * 0.65));

      const pxGap = scale >= 3 ? 0.35 : 0;
      const drawSize = scale - pxGap;

      for (let y = 0; y < height; y++) {
        const isYellowBand = theme === "yellow_blue" && height >= 64 && y < 16;
        const litColor = isYellowBand
          ? `rgba(250, 204, 21, ${alphaBase})`
          : theme === "white"
          ? `rgba(241, 245, 249, ${alphaBase})`
          : `rgba(56, 189, 248, ${alphaBase})`;

        ctx.fillStyle = litColor;
        for (let x = 0; x < width; x++) {
          const idx = (y * width + x) * 4;
          const isLit = data[idx] > 127;
          const activePixel = invert ? !isLit : isLit;
          if (activePixel) {
            ctx.fillRect(x * scale, y * scale, drawSize, drawSize);
          }
        }
      }
    };
    img.src = previewDataUrl;
  }, [previewDataUrl, width, height, theme, state, invert, contrast, scale]);

  const isOff = state === "OFF" || state === "SLEEPING" || state === "RELEASED";

  return (
    <div
      className={`inline-flex flex-col items-center rounded-2xl bg-slate-950 border-2 border-slate-700 shadow-lg ${
        compact ? "p-2" : "p-3.5"
      }`}
    >
      <div className="relative rounded-lg overflow-hidden bg-[#06090f] ring-1 ring-slate-800">
        <canvas
          ref={canvasRef}
          className="block max-w-full h-auto"
          style={{ imageRendering: "pixelated" }}
        />
        {isOff && (
          <div className="absolute inset-0 flex items-center justify-center bg-slate-950/75">
            <span className="font-mono text-[11px] font-semibold tracking-wider text-slate-400 px-2.5 py-1 rounded-md border border-slate-800 bg-slate-900/90">
              {state === "SLEEPING"
                ? "SLEEP (AUTO-OFF)"
                : state === "RELEASED"
                ? "NODE-RED OWNS I2C"
                : "DISPLAY OFF"}
            </span>
          </div>
        )}
      </div>
      {!compact && (
        <div className="w-full flex items-center justify-between mt-2 px-1 text-[10px] font-mono text-slate-400">
          <span>IRIV OLED {width}×{height}</span>
          <span
            className={
              state === "ACTIVE"
                ? "text-emerald-400"
                : state === "DIMMED"
                ? "text-amber-300"
                : "text-slate-500"
            }
          >
            ● {state}
          </span>
        </div>
      )}
    </div>
  );
};
