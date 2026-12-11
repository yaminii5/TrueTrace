import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { BrowserQRCodeReader, type IScannerControls } from "@zxing/browser";
import {
  BinaryBitmap,
  HybridBinarizer,
  NotFoundException,
  QRCodeReader,
  RGBLuminanceSource,
} from "@zxing/library";
import * as pdfjsLib from "pdfjs-dist";
import { Button } from "./primitives";

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

const IS_DEV_SCANNER_ENABLED =
  (import.meta.env.VITE_APP_ENV as string | undefined)?.trim().toLowerCase() === "dev";

type ScanPhase = "idle" | "scanning" | "success" | "error";

function decodeRegionQr(
  rgba: Uint8ClampedArray,
  imgW: number,
  x: number,
  y: number,
  w: number,
  h: number,
  reader: QRCodeReader,
): string | null {
  const luminances = new Uint8ClampedArray(w * h);
  for (let row = 0; row < h; row++) {
    const srcOffset = ((y + row) * imgW + x) * 4;
    const dstOffset = row * w;
    for (let col = 0; col < w; col++) {
      const idx = srcOffset + col * 4;
      const r = rgba[idx] ?? 0;
      const g = rgba[idx + 1] ?? 0;
      const b = rgba[idx + 2] ?? 0;
      luminances[dstOffset + col] = ((r * 77 + g * 150 + b * 29) >> 8) & 0xff;
    }
  }
  const source = new RGBLuminanceSource(luminances, w, h);
  const bitmap = new BinaryBitmap(new HybridBinarizer(source));
  try {
    return reader.decode(bitmap).getText().trim() || null;
  } catch (err) {
    if (err instanceof NotFoundException) return null;
    return null;
  }
}

function decodeCanvasMultiQr(canvas: HTMLCanvasElement): string[] {
  const ctx = canvas.getContext("2d");
  if (!ctx) return [];
  const { width, height } = canvas;
  const rgba = ctx.getImageData(0, 0, width, height).data;
  const reader = new QRCodeReader();
  const found = new Set<string>();

  // Scan overlapping grid tiles so multi-QR sheets (e.g. A4_4x10) and single photos both decode
  const cols = width > 600 ? 4 : 1;
  const rows = height > 800 ? 10 : height > 500 ? 4 : 1;
  if (cols === 1 && rows === 1) {
    const single = decodeRegionQr(rgba, width, 0, 0, width, height, reader);
    if (single) found.add(single);
    return Array.from(found);
  }

  const cellW = Math.floor(width / cols);
  const cellH = Math.floor(height / rows);
  const padX = Math.floor(cellW * 0.15);
  const padY = Math.floor(cellH * 0.15);

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const x = Math.max(0, c * cellW - padX);
      const y = Math.max(0, r * cellH - padY);
      const w = Math.min(width - x, cellW + padX * 2);
      const h = Math.min(height - y, cellH + padY * 2);
      const code = decodeRegionQr(rgba, width, x, y, w, h, reader);
      if (code) found.add(code);
    }
  }
  if (found.size === 0) {
    const fallback = decodeRegionQr(rgba, width, 0, 0, width, height, reader);
    if (fallback) found.add(fallback);
  }
  return Array.from(found);
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Clipboard API may be blocked in non-HTTPS contexts
  }
  return false;
}

export function DevQrScannerWidget() {
  const [open, setOpen] = useState(false);
  const [phase, setPhase] = useState<ScanPhase>("idle");
  const [statusText, setStatusText] = useState("Choose camera, photo, or PDF to decode QR codes.");
  const [cameraActive, setCameraActive] = useState(false);
  const [codes, setCodes] = useState<string[]>([]);
  const [copiedIdx, setCopiedIdx] = useState<number | "all" | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const controlsRef = useRef<IScannerControls | null>(null);
  const photoInputRef = useRef<HTMLInputElement | null>(null);
  const pdfInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!cameraActive || !open) {
      controlsRef.current?.stop();
      controlsRef.current = null;
      return;
    }

    let cancelled = false;
    const reader = new BrowserQRCodeReader();
    setPhase("scanning");
    setStatusText("Camera active — point at a QR code...");

    (async () => {
      try {
        if (!videoRef.current) return;
        const controls = await reader.decodeFromVideoDevice(
          undefined,
          videoRef.current,
          (result) => {
            if (cancelled || !result) return;
            const text = result.getText().trim();
            if (!text) return;
            setCodes((prev) => {
              if (prev.includes(text)) return prev;
              const next = [...prev, text];
              void copyText(next.join("\n"));
              return next;
            });
            setPhase("success");
            setStatusText("QR decoded & copied to clipboard.");
            setCopiedIdx("all");
          },
        );
        if (cancelled) {
          controls.stop();
        } else {
          controlsRef.current = controls;
        }
      } catch {
        if (!cancelled) {
          setCameraActive(false);
          setPhase("error");
          setStatusText("Camera access unavailable or denied.");
        }
      }
    })();

    return () => {
      cancelled = true;
      controlsRef.current?.stop();
      controlsRef.current = null;
    };
  }, [cameraActive, open]);

  if (!IS_DEV_SCANNER_ENABLED) {
    return null;
  }

  async function applyDecoded(found: string[], sourceLabel: string) {
    const unique = Array.from(new Set(found.map((c) => c.trim()).filter(Boolean)));
    if (unique.length === 0) {
      setPhase("error");
      setStatusText(`No QR codes detected in ${sourceLabel}.`);
      return;
    }
    const merged = Array.from(new Set([...codes, ...unique]));
    setCodes(merged);
    const copied = await copyText(merged.join("\n"));
    setPhase("success");
    setCopiedIdx(copied ? "all" : null);
    setStatusText(
      `Decoded ${unique.length} QR code(s) from ${sourceLabel}${copied ? " — copied to clipboard!" : "."}`,
    );
  }

  async function handlePhotoUpload(ev: ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    ev.target.value = "";
    if (!file) return;

    setCameraActive(false);
    setPhase("scanning");
    setStatusText(`Decoding ${file.name}...`);

    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      await new Promise<void>((resolve, reject) => {
        img.onload = () => resolve();
        img.onerror = () => reject(new Error("Failed to load image"));
        img.src = url;
      });
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      const ctx = canvas.getContext("2d");
      ctx?.drawImage(img, 0, 0);
      const found = decodeCanvasMultiQr(canvas);
      await applyDecoded(found, file.name);
    } catch {
      setPhase("error");
      setStatusText(`Could not read image ${file.name}.`);
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  async function handlePdfUpload(ev: ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    ev.target.value = "";
    if (!file) return;

    setCameraActive(false);
    setPhase("scanning");
    setStatusText(`Loading ${file.name}...`);

    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const doc = await pdfjsLib.getDocument({ data: bytes }).promise;
      const allFound: string[] = [];

      for (let pageNum = 1; pageNum <= doc.numPages; pageNum++) {
        setStatusText(`Scanning PDF page ${pageNum} of ${doc.numPages}...`);
        const page = await doc.getPage(pageNum);
        const viewport = page.getViewport({ scale: 2.2 });
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        const ctx = canvas.getContext("2d");
        if (ctx) {
          await page.render({ canvasContext: ctx, viewport, canvas }).promise;
          allFound.push(...decodeCanvasMultiQr(canvas));
        }
      }
      await applyDecoded(allFound, file.name);
    } catch {
      setPhase("error");
      setStatusText(`Could not decode PDF ${file.name}.`);
    }
  }

  function handleClose() {
    setCameraActive(false);
    setOpen(false);
  }

  return (
    <div className="dev-scanner-root">
      {open && (
        <section className="dev-scanner-pop" aria-label="QR Scanner Assistant">
          <header className="dev-scanner-head">
            <div className="dev-scanner-title">
              <img src="/icons/Scan%20and%20Pay.svg" alt="" className="dev-scanner-icon-sm" />
              <div>
                <strong>QR Scanner Helper</strong>
                <div className="dev-scanner-sub">DEV · Auto-copies URLs</div>
              </div>
            </div>
            <button
              type="button"
              className="dev-scanner-close"
              aria-label="Close QR Scanner"
              onClick={handleClose}
            >
              ×
            </button>
          </header>

          <div className="dev-scanner-body">
            <div className="dev-scanner-actions">
              <Button
                variant={cameraActive ? "gold" : "pri"}
                size="sm"
                onClick={() => setCameraActive((v) => !v)}
              >
                {cameraActive ? "Stop Camera" : "Open Camera"}
              </Button>
              <Button variant="line" size="sm" onClick={() => photoInputRef.current?.click()}>
                Upload Photo
              </Button>
              <Button variant="line" size="sm" onClick={() => pdfInputRef.current?.click()}>
                Upload PDF
              </Button>
            </div>

            <input
              ref={photoInputRef}
              type="file"
              accept="image/*"
              hidden
              onChange={(e) => void handlePhotoUpload(e)}
            />
            <input
              ref={pdfInputRef}
              type="file"
              accept="application/pdf,.pdf"
              hidden
              onChange={(e) => void handlePdfUpload(e)}
            />

            {cameraActive && (
              <video ref={videoRef} muted playsInline className="dev-scanner-video" />
            )}

            <div className={`dev-scanner-status ${phase}`}>
              {phase === "scanning" && (
                <img src="/icons/Scan.svg" alt="" className="dev-scanner-icon-md" />
              )}
              {phase === "success" && (
                <img src="/icons/Successful.svg" alt="" className="dev-scanner-icon-md" />
              )}
              <span>{statusText}</span>
            </div>

            {codes.length > 0 && (
              <div className="dev-scanner-results">
                <div className="flex-between" style={{ marginBottom: 6 }}>
                  <span className="muted" style={{ fontSize: 12 }}>
                    Decoded ({codes.length})
                  </span>
                  <div className="row-actions">
                    <Button
                      variant="pri"
                      size="sm"
                      onClick={() => {
                        void copyText(codes.join("\n"));
                        setCopiedIdx("all");
                      }}
                    >
                      {copiedIdx === "all" ? "Copied All" : "Copy All"}
                    </Button>
                    <Button
                      variant="line"
                      size="sm"
                      onClick={() => {
                        setCodes([]);
                        setPhase("idle");
                        setCopiedIdx(null);
                        setStatusText("Choose camera, photo, or PDF to decode QR codes.");
                      }}
                    >
                      Clear
                    </Button>
                  </div>
                </div>
                <ul className="dev-scanner-list">
                  {codes.map((url, idx) => (
                    <li key={url} className="dev-scanner-item">
                      <span className="mono dev-scanner-url" title={url}>
                        {url}
                      </span>
                      <button
                        type="button"
                        className="btn btn-line btn-sm"
                        onClick={() => {
                          void copyText(url);
                          setCopiedIdx(idx);
                        }}
                      >
                        {copiedIdx === idx ? "Copied" : "Copy"}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>
      )}

      <button
        type="button"
        className="dev-scanner-fab"
        aria-label={open ? "Close QR Scanner" : "Open QR Scanner"}
        onClick={() => setOpen((v) => !v)}
      >
        <img src="/icons/QR%20Scanner.svg" alt="" />
      </button>
    </div>
  );
}
