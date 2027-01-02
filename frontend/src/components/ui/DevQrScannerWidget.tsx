import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { BrowserQRCodeReader, type IScannerControls } from "@zxing/browser";
import qrScannerIcon from "../../assets/icons/QR Scanner.svg";
import scanAndPayIcon from "../../assets/icons/Scan and Pay.svg";
import scanIcon from "../../assets/icons/Scan.svg";
import successfulIcon from "../../assets/icons/Successful.svg";
import { Button } from "./primitives";
import {
  computePdfRenderScale,
  createQrHints,
  decodeCanvasMultiQr,
} from "./qrMultiDecoder";

type ScanPhase = "idle" | "scanning" | "success" | "error";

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
    let frameBusy = false;
    const reader = new BrowserQRCodeReader(createQrHints());
    const frameCanvas = document.createElement("canvas");
    setPhase("scanning");
    setStatusText("Camera active — point at a QR code...");

    const appendCameraCodes = (foundList: string[]) => {
      const fresh = foundList.map((t) => t.trim()).filter((t) => t && !codesRef.current.includes(t));
      if (fresh.length === 0) return;
      const next = Array.from(new Set([...codesRef.current, ...fresh]));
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
    };

    // Auxiliary frame pass applies CDP A1/A2 microtexture filtering and multi-QR decoding on camera video
    const frameTimer = window.setInterval(() => {
      if (cancelled || frameBusy) return;
      const video = videoRef.current;
      if (!video || video.readyState < 2 || video.videoWidth <= 0 || video.videoHeight <= 0) {
        return;
      }
      frameBusy = true;
      const maxFrameDim = 1280;
      const scale =
        Math.max(video.videoWidth, video.videoHeight) > maxFrameDim
          ? maxFrameDim / Math.max(video.videoWidth, video.videoHeight)
          : 1;
      frameCanvas.width = Math.max(1, Math.round(video.videoWidth * scale));
      frameCanvas.height = Math.max(1, Math.round(video.videoHeight * scale));
      const ctx = frameCanvas.getContext("2d", { willReadFrequently: true });
      if (!ctx) {
        frameBusy = false;
        return;
      }
      ctx.drawImage(video, 0, 0, frameCanvas.width, frameCanvas.height);
      void decodeCanvasMultiQr(frameCanvas)
        .then((found) => {
          if (!cancelled && found.length > 0) appendCameraCodes(found);
        })
        .catch(() => {})
        .finally(() => {
          frameBusy = false;
        });
    }, 350);

    (async () => {
      try {
        if (!videoRef.current) return;
        const controls = await reader.decodeFromVideoDevice(
          undefined,
          videoRef.current,
          (result) => {
            if (cancelled || !result) return;
            const text = result.getText().trim();
            if (text) appendCameraCodes([text]);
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
      window.clearInterval(frameTimer);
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
      const maxDim = 3000;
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
          const scale = computePdfRenderScale(baseViewport.width, baseViewport.height);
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
