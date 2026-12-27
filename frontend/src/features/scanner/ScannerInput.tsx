import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Button } from "../../components/ui";

interface BarcodeDetectorInstance {
  detect: (source: HTMLVideoElement) => Promise<Array<{ rawValue?: string }>>;
}

interface BarcodeDetectorCtor {
  new (opts?: { formats: string[] }): BarcodeDetectorInstance;
}

export function normalizeScannedQrCode(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  const idx = trimmed.indexOf("/v/");
  if (idx >= 0) {
    const tail = trimmed.slice(idx + 3).split("?")[0]?.split("#")[0]?.trim() ?? "";
    if (/^[1-9A-Za-z][0-9A-Za-z]{0,7}\.[0-9A-Za-z]{18,32}\.[0-9A-Za-z]{18,32}$/.test(tail)) {
      return tail;
    }
  }
  return trimmed;
}

export interface ScannerInputProps {
  id?: string;
  label?: string;
  placeholder?: string;
  codes?: string[];
  onChange?: (nextCodes: string[]) => void;
  singleMode?: boolean;
  singleActionLabel?: string;
  onSingleScan?: (normalizedCode: string) => void;
  disabled?: boolean;
  maxCodes?: number;
}

export function ScannerInput({
  id = "qr-scan-input",
  label = "Scan or Paste QR Codes",
  placeholder = "Scan via USB/camera or paste URLs / compact codes (one per line)...",
  codes = [],
  onChange = () => {},
  singleMode = false,
  singleActionLabel = "Complete Sale",
  onSingleScan,
  disabled = false,
  maxCodes = 5000,
}: ScannerInputProps) {
  const [entry, setEntry] = useState("");
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const onSingleScanRef = useRef(onSingleScan);
  onSingleScanRef.current = onSingleScan;
  const codesRef = useRef(codes);
  codesRef.current = codes;
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;

  const hasCameraApi =
    typeof window !== "undefined" &&
    "BarcodeDetector" in window &&
    typeof navigator !== "undefined" &&
    Boolean(navigator.mediaDevices?.getUserMedia);

  function appendRawCodes(rawText: string) {
    const tokens = rawText
      .split(/[\r\n,;\s]+/)
      .map(normalizeScannedQrCode)
      .filter(Boolean);
    if (tokens.length === 0) return;

    const current = codesRef.current;
    const existing = new Set(current);
    const merged = [...current];
    for (const tok of tokens) {
      if (merged.length >= maxCodes) break;
      if (!existing.has(tok)) {
        existing.add(tok);
        merged.push(tok);
      }
    }
    codesRef.current = merged;
    onChangeRef.current(merged);
  }

  function handleCommitEntry() {
    if (singleMode && onSingleScanRef.current) {
      const first = entry
        .split(/[\r\n,;\s]+/)
        .map(normalizeScannedQrCode)
        .find(Boolean);
      if (!first) return;
      setEntry("");
      onSingleScanRef.current(first);
      return;
    }
    appendRawCodes(entry);
    setEntry("");
  }

  function handleKeyDown(ev: KeyboardEvent<HTMLTextAreaElement>) {
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      handleCommitEntry();
    }
  }

  useEffect(() => {
    if (!cameraActive || !hasCameraApi) return;
    let cancelled = false;
    let stream: MediaStream | null = null;
    let rafId = 0;

    async function startCamera() {
      try {
        setCameraError(null);
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
        });
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }
        const Ctor = (window as unknown as { BarcodeDetector: BarcodeDetectorCtor })
          .BarcodeDetector;
        const detector = new Ctor({ formats: ["qr_code"] });

        const tick = async () => {
          if (cancelled) return;
          if (!disabledRef.current && videoRef.current && videoRef.current.readyState >= 2) {
            try {
              const found = await detector.detect(videoRef.current);
              const vals = found.map((f) => f.rawValue ?? "").filter(Boolean);
              if (vals.length > 0) {
                if (singleMode && onSingleScanRef.current) {
                  const norm = normalizeScannedQrCode(vals[0] ?? "");
                  if (norm) {
                    setCameraActive(false);
                    onSingleScanRef.current(norm);
                    return;
                  }
                } else {
                  appendRawCodes(vals.join("\n"));
                }
              }
            } catch {
              // Ignore single-frame detection failures
            }
          }
          rafId = window.requestAnimationFrame(() => void tick());
        };
        rafId = window.requestAnimationFrame(() => void tick());
      } catch {
        if (!cancelled) {
          setCameraError("Camera access unavailable or denied. Use USB/HID or manual paste.");
          setCameraActive(false);
        }
      }
    }

    void startCamera();
    return () => {
      cancelled = true;
      if (rafId) window.cancelAnimationFrame(rafId);
      if (videoRef.current) {
        videoRef.current.srcObject = null;
      }
      if (stream) {
        stream.getTracks().forEach((t) => t.stop());
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cameraActive]);

  return (
    <div>
      <div className="field">
        <label htmlFor={id}>{label}</label>
        <textarea
          id={id}
          rows={singleMode ? 2 : 3}
          value={entry}
          onChange={(e) => setEntry(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          disabled={disabled}
        />
      </div>

      <div className="row-actions" style={{ marginBottom: 12 }}>
        <Button
          variant={singleMode ? "pri" : "line"}
          size="sm"
          onClick={handleCommitEntry}
          disabled={disabled || !entry.trim()}
        >
          {singleMode ? singleActionLabel : "Add Scanned Code(s)"}
        </Button>
        {hasCameraApi && (
          <Button
            variant="line"
            size="sm"
            onClick={() => setCameraActive((v) => !v)}
            disabled={disabled}
          >
            {cameraActive ? "Stop Camera" : "Scan with Camera"}
          </Button>
        )}
        {!singleMode && codes.length > 0 && (
          <Button variant="line" size="sm" onClick={() => onChange([])} disabled={disabled}>
            Clear ({codes.length})
          </Button>
        )}
      </div>

      {cameraError && (
        <div className="field-error" style={{ marginBottom: 10 }}>
          {cameraError}
        </div>
      )}

      {cameraActive && (
        <div style={{ marginBottom: 12 }}>
          <video
            ref={videoRef}
            muted
            playsInline
            style={{ width: "100%", maxWidth: 340, borderRadius: 8, border: "1px solid var(--ln)" }}
          />
        </div>
      )}

      {!singleMode && codes.length > 0 && (
        <div
          style={{
            border: "1px solid var(--ln)",
            borderRadius: 8,
            padding: 10,
            background: "var(--panel-2)",
            maxHeight: 170,
            overflowY: "auto",
          }}
        >
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            Buffered QR Codes ({codes.length})
          </div>
          <div className="row-actions">
            {codes.map((c, idx) => (
              <span
                key={`${c}-${idx}`}
                className="badge b-neutral mono"
                style={{ gap: 6, fontSize: 11.5 }}
              >
                {c.length > 26 ? `${c.slice(0, 24)}…` : c}
                {!disabled && (
                  <button
                    type="button"
                    aria-label={`Remove scanned code ${idx + 1}`}
                    onClick={() => onChange(codes.filter((_, i) => i !== idx))}
                    style={{
                      background: "none",
                      border: "none",
                      cursor: "pointer",
                      padding: 0,
                      fontWeight: 700,
                    }}
                  >
                    ×
                  </button>
                )}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
