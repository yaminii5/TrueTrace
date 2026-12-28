import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { BrowserQRCodeReader, type IScannerControls } from "@zxing/browser";
import {
  BarcodeFormat,
  BinaryBitmap,
  DecodeHintType,
  GlobalHistogramBinarizer,
  HybridBinarizer,
  NotFoundException,
  QRCodeReader,
  RGBLuminanceSource,
} from "@zxing/library";
import qrScannerIcon from "../../assets/icons/QR Scanner.svg";
import scanAndPayIcon from "../../assets/icons/Scan and Pay.svg";
import scanIcon from "../../assets/icons/Scan.svg";
import successfulIcon from "../../assets/icons/Successful.svg";
import { Button } from "./primitives";

type ScanPhase = "idle" | "scanning" | "success" | "error";

interface BarcodeDetectorLike {
  detect: (source: CanvasImageSource) => Promise<Array<{ rawValue?: string }>>;
}

type BarcodeDetectorCtor = new (opts?: { formats: string[] }) => BarcodeDetectorLike;

function createQrHints(): Map<DecodeHintType, unknown> {
  return new Map<DecodeHintType, unknown>([
    [DecodeHintType.TRY_HARDER, true],
    [DecodeHintType.POSSIBLE_FORMATS, [BarcodeFormat.QR_CODE]],
  ]);
}

function rgbaToLuminances(rgba: Uint8ClampedArray, width: number, height: number): Uint8ClampedArray {
  const total = width * height;
  const luminances = new Uint8ClampedArray(total);
  for (let i = 0; i < total; i++) {
    const idx = i * 4;
    const a = rgba[idx + 3] ?? 255;
    let r = rgba[idx] ?? 0;
    let g = rgba[idx + 1] ?? 0;
    let b = rgba[idx + 2] ?? 0;
    if (a < 255) {
      const invA = 255 - a;
      r = Math.round((r * a + 255 * invA) / 255);
      g = Math.round((g * a + 255 * invA) / 255);
      b = Math.round((b * a + 255 * invA) / 255);
    }
    luminances[i] = ((r * 77 + g * 150 + b * 29) >> 8) & 0xff;
  }
  return luminances;
}

function decodeLuminanceSource(
  source: RGBLuminanceSource,
  reader: QRCodeReader,
  hints: Map<DecodeHintType, unknown>,
): string | null {
  try {
    const hybrid = new BinaryBitmap(new HybridBinarizer(source));
    return reader.decode(hybrid, hints).getText().trim() || null;
  } catch (err) {
    if (!(err instanceof NotFoundException)) {
      // Fall through to GlobalHistogramBinarizer for low-contrast or anti-aliased renders
    }
  }
  try {
    const global = new BinaryBitmap(new GlobalHistogramBinarizer(source));
    return reader.decode(global, hints).getText().trim() || null;
  } catch {
    return null;
  }
}

function extractLuminanceTile(
  luminances: Uint8ClampedArray,
  imgW: number,
  x: number,
  y: number,
  w: number,
  h: number,
): { tile: Uint8ClampedArray; hasDark: boolean } {
  const tile = new Uint8ClampedArray(w * h);
  let hasDark = false;
  for (let row = 0; row < h; row++) {
    const srcOffset = (y + row) * imgW + x;
    const dstOffset = row * w;
    for (let col = 0; col < w; col++) {
      const val = luminances[srcOffset + col] ?? 255;
      if (val < 200) hasDark = true;
      tile[dstOffset + col] = val;
    }
  }
  return { tile, hasDark };
}

function boxBlurLuminances(
  src: Uint8ClampedArray,
  w: number,
  h: number,
  radius: number,
): Uint8ClampedArray {
  const horiz = new Float32Array(w * h);
  const out = new Uint8ClampedArray(w * h);
  for (let y = 0; y < h; y++) {
    const row = y * w;
    for (let x = 0; x < w; x++) {
      const x0 = Math.max(0, x - radius);
      const x1 = Math.min(w - 1, x + radius);
      let sum = 0;
      for (let xx = x0; xx <= x1; xx++) {
        sum += src[row + xx] ?? 255;
      }
      horiz[row + x] = sum / (x1 - x0 + 1);
    }
  }
  for (let y = 0; y < h; y++) {
    const y0 = Math.max(0, y - radius);
    const y1 = Math.min(h - 1, y + radius);
    const count = y1 - y0 + 1;
    for (let x = 0; x < w; x++) {
      let sum = 0;
      for (let yy = y0; yy <= y1; yy++) {
        sum += horiz[yy * w + x] ?? 255;
      }
      out[y * w + x] = Math.round(sum / count);
    }
  }
  return out;
}

function downsample2xLuminances(
  src: Uint8ClampedArray,
  w: number,
  h: number,
): { lum: Uint8ClampedArray; w: number; h: number } {
  const nw = Math.floor(w / 2);
  const nh = Math.floor(h / 2);
  const out = new Uint8ClampedArray(nw * nh);
  for (let y = 0; y < nh; y++) {
    const srcRow = y * 2 * w;
    const dstRow = y * nw;
    for (let x = 0; x < nw; x++) {
      const i = srcRow + x * 2;
      out[dstRow + x] = Math.round(
        ((src[i] ?? 255) +
          (src[i + 1] ?? 255) +
          (src[i + w] ?? 255) +
          (src[i + w + 1] ?? 255)) /
          4,
      );
    }
  }
  return { lum: out, w: nw, h: nh };
}

function decodeLuminanceCrop(
  luminances: Uint8ClampedArray,
  imgW: number,
  imgH: number,
  x: number,
  y: number,
  w: number,
  h: number,
  reader: QRCodeReader,
  hints: Map<DecodeHintType, unknown>,
): string | null {
  if (w < 16 || h < 16) return null;
  const rawResult = decodeLuminanceSource(
    new RGBLuminanceSource(luminances, w, h, imgW, imgH, x, y),
    reader,
    hints,
  );
  if (rawResult) return rawResult;

  // Fallback for NeuralQR A1/A2 microtextured QRs: smooth/downsample sub-module white dots
  // into dark gray so single-pixel module sampling doesn't misread textured dark modules.
  const { tile, hasDark } = extractLuminanceTile(luminances, imgW, x, y, w, h);
  if (!hasDark) return null;

  const radii = Math.min(w, h) >= 280 ? [1, 2] : [1];
  for (const radius of radii) {
    const blurred = boxBlurLuminances(tile, w, h, radius);
    const res = decodeLuminanceSource(new RGBLuminanceSource(blurred, w, h), reader, hints);
    if (res) return res;
  }

  if (w >= 64 && h >= 64) {
    const ds = downsample2xLuminances(tile, w, h);
    const dsRes = decodeLuminanceSource(
      new RGBLuminanceSource(ds.lum, ds.w, ds.h),
      reader,
      hints,
    );
    if (dsRes) return dsRes;
  }
  return null;
}

async function decodeCanvasMultiQr(canvas: HTMLCanvasElement): Promise<string[]> {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return [];
  const { width, height } = canvas;
  if (width === 0 || height === 0) return [];

  const found = new Set<string>();

  if (typeof window !== "undefined" && "BarcodeDetector" in window) {
    try {
      const Detector = (window as unknown as { BarcodeDetector: BarcodeDetectorCtor })
        .BarcodeDetector;
      const detector = new Detector({ formats: ["qr_code"] });
      const detected = await detector.detect(canvas);
      for (const item of detected) {
        const val = item.rawValue?.trim();
        if (val) found.add(val);
      }
    } catch {
      // Native BarcodeDetector unavailable or failed for this canvas; continue with ZXing
    }
  }

  const rgba = ctx.getImageData(0, 0, width, height).data;
  const luminances = rgbaToLuminances(rgba, width, height);
  const reader = new QRCodeReader();
  const hints = createQrHints();

  const fullCode = decodeLuminanceCrop(luminances, width, height, 0, 0, width, height, reader, hints);
  if (fullCode) found.add(fullCode);

  // Scan overlapping grid tiles for multi-QR sheets (e.g. A4_4x10, A4_2x4) and large photos
  if (width > 500 || height > 500) {
    const grids: Array<[number, number]> = [
      [2, 2],
      [2, 4],
      [4, 10],
    ];
    for (const [cols, rows] of grids) {
      const cellW = Math.floor(width / cols);
      const cellH = Math.floor(height / rows);
      const padX = Math.floor(cellW * 0.18);
      const padY = Math.floor(cellH * 0.18);
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const x = Math.max(0, c * cellW - padX);
          const y = Math.max(0, r * cellH - padY);
          const w = Math.min(width - x, cellW + padX * 2);
          const h = Math.min(height - y, cellH + padY * 2);
          const code = decodeLuminanceCrop(
            luminances,
            width,
            height,
            x,
            y,
            w,
            h,
            reader,
            hints,
          );
          if (code) found.add(code);
        }
      }
    }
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
    // Clipboard API may be blocked in non-HTTPS contexts; try execCommand fallback
  }
  try {
    if (typeof document !== "undefined") {
      const el = document.createElement("textarea");
      el.value = text;
      el.setAttribute("readonly", "");
      el.style.position = "fixed";
      el.style.opacity = "0";
      el.style.pointerEvents = "none";
      document.body.appendChild(el);
      el.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(el);
      if (ok) return true;
    }
  } catch {
    // Ignore fallback copy failure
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

  const codesRef = useRef<string[]>([]);
  codesRef.current = codes;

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

    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setCameraActive(false);
      setPhase("error");
      setStatusText("Camera requires HTTPS or localhost. Use Upload Photo or Upload PDF.");
      return;
    }

    let cancelled = false;
    const reader = new BrowserQRCodeReader(createQrHints());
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
            if (!codesRef.current.includes(text)) {
              const next = [...codesRef.current, text];
              codesRef.current = next;
              setCodes(next);
              void copyText(next.join("\n")).then((copied) => {
                if (!cancelled) {
                  setCopiedIdx(copied ? "all" : null);
                  setPhase("success");
                  setStatusText(
                    copied
                      ? "QR decoded & copied to clipboard."
                      : "QR decoded (click Copy to copy manually).",
                  );
                }
              });
            }
          },
        );
        if (cancelled) {
          controls.stop();
        } else {
          controlsRef.current = controls;
        }
      } catch (err) {
        if (!cancelled) {
          setCameraActive(false);
          setPhase("error");
          const detail = err instanceof Error && err.message ? ` (${err.message})` : "";
          setStatusText(`Camera access unavailable or denied${detail}.`);
        }
      }
    })();

    return () => {
      cancelled = true;
      controlsRef.current?.stop();
      controlsRef.current = null;
    };
  }, [cameraActive, open]);

  async function applyDecoded(found: string[], sourceLabel: string) {
    const unique = Array.from(new Set(found.map((c) => c.trim()).filter(Boolean)));
    if (unique.length === 0) {
      setPhase("error");
      setStatusText(`No QR codes detected in ${sourceLabel}.`);
      return;
    }
    const merged = Array.from(new Set([...codesRef.current, ...unique]));
    codesRef.current = merged;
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
      const maxDim = 2400;
      const scale =
        Math.max(img.naturalWidth, img.naturalHeight) > maxDim
          ? maxDim / Math.max(img.naturalWidth, img.naturalHeight)
          : 1;
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      if (ctx) {
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      }
      const found = await decodeCanvasMultiQr(canvas);
      await applyDecoded(found, file.name);
    } catch (err) {
      console.error("QR photo decode failed:", err);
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

    let workerInstance: Worker | null = null;
    try {
      const pdfjsLib = await import("pdfjs-dist/legacy/build/pdf.mjs");
      let pdfWorker: InstanceType<typeof pdfjsLib.PDFWorker> | undefined;

      if (typeof Worker !== "undefined") {
        try {
          const workerMod = await import("pdfjs-dist/legacy/build/pdf.worker.min.mjs?worker");
          const candidate = new workerMod.default();
          // Verify the module worker loads without MIME/network error before handing it to PDF.js
          const loaded = await new Promise<boolean>((resolve) => {
            let settled = false;
            const timer = setTimeout(() => done(false), 5000);
            const done = (ok: boolean) => {
              if (settled) return;
              settled = true;
              clearTimeout(timer);
              resolve(ok);
            };
            candidate.addEventListener(
              "message",
              (ev: MessageEvent<{ action?: string }>) => {
                if (ev.data?.action === "ready") done(true);
              },
            );
            candidate.addEventListener("error", () => done(false), { once: true });
            candidate.addEventListener("messageerror", () => done(false), { once: true });
          });
          if (loaded) {
            workerInstance = candidate;
            pdfWorker = new pdfjsLib.PDFWorker({
              port: candidate as unknown as null,
            });
          } else {
            candidate.terminate();
          }
        } catch {
          workerInstance?.terminate();
          workerInstance = null;
          pdfWorker = undefined;
        }
      }

      if (!pdfWorker) {
        // Fallback: bundle worker handler directly as JS so no external .mjs fetch is needed
        await import("pdfjs-dist/legacy/build/pdf.worker.min.mjs");
      }

      const bytes = new Uint8Array(await file.arrayBuffer());
      const doc = await pdfjsLib.getDocument({
        data: bytes,
        ...(pdfWorker ? { worker: pdfWorker } : {}),
      }).promise;
      const allFound: string[] = [];

      try {
        for (let pageNum = 1; pageNum <= doc.numPages; pageNum++) {
          setStatusText(`Scanning PDF page ${pageNum} of ${doc.numPages}...`);
          const page = await doc.getPage(pageNum);
          const baseViewport = page.getViewport({ scale: 1 });
          const scale = Math.min(4, Math.max(2.2, 2400 / Math.max(baseViewport.width, 1)));
          const viewport = page.getViewport({ scale });
          const canvas = document.createElement("canvas");
          canvas.width = Math.ceil(viewport.width);
          canvas.height = Math.ceil(viewport.height);
          const ctx = canvas.getContext("2d", { willReadFrequently: true });
          if (ctx) {
            ctx.fillStyle = "#ffffff";
            ctx.fillRect(0, 0, canvas.width, canvas.height);
            await page.render({ canvasContext: ctx, viewport, canvas }).promise;
            allFound.push(...(await decodeCanvasMultiQr(canvas)));
          }
        }
      } finally {
        const destroyable = doc as unknown as { destroy?: () => Promise<void> };
        await destroyable.destroy?.().catch(() => {});
        pdfWorker?.destroy();
      }
      await applyDecoded(allFound, file.name);
    } catch (err) {
      console.error("QR PDF decode failed:", err);
      setPhase("error");
      setStatusText(`Could not decode PDF ${file.name}.`);
    } finally {
      workerInstance?.terminate();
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
              <img src={scanAndPayIcon} alt="" className="dev-scanner-icon-sm" />
              <div>
                <strong>QR Scanner Helper</strong>
                <div className="dev-scanner-sub">Camera, Photo &amp; PDF · Auto-copies URLs</div>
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
                <img src={scanIcon} alt="" className="dev-scanner-icon-md" />
              )}
              {phase === "success" && (
                <img src={successfulIcon} alt="" className="dev-scanner-icon-md" />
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
                        void copyText(codes.join("\n")).then((ok) => {
                          if (ok) setCopiedIdx("all");
                        });
                      }}
                    >
                      {copiedIdx === "all" ? "Copied All" : "Copy All"}
                    </Button>
                    <Button
                      variant="line"
                      size="sm"
                      onClick={() => {
                        codesRef.current = [];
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
                          void copyText(url).then((ok) => {
                            if (ok) setCopiedIdx(idx);
                          });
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
        <img src={qrScannerIcon} alt="" />
      </button>
    </div>
  );
}
