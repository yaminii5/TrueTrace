import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import {
  BarcodeFormat,
  QRCodeDecoderErrorCorrectionLevel,
  QRCodeEncoder,
  QRCodeWriter,
} from "@zxing/library";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DevQrScannerWidget } from "../DevQrScannerWidget";
import { decodeCanvasMultiQr, decodeLuminancesMultiQr } from "../qrMultiDecoder";

function renderQrRgba(text: string, size = 180): { data: Uint8ClampedArray; width: number; height: number } {
  const writer = new QRCodeWriter();
  const matrix = writer.encode(text, BarcodeFormat.QR_CODE, size, size, new Map());
  const w = matrix.getWidth();
  const h = matrix.getHeight();
  const data = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const dark = matrix.get(x, y);
      const idx = (y * w + x) * 4;
      // Use transparent background for light pixels to verify alpha-on-white blending
      if (dark) {
        data[idx] = 10;
        data[idx + 1] = 20;
        data[idx + 2] = 30;
        data[idx + 3] = 255;
      } else {
        data[idx] = 0;
        data[idx + 1] = 0;
        data[idx + 2] = 0;
        data[idx + 3] = 0;
      }
    }
  }
  return { data, width: w, height: h };
}

type CdpProfile = "A0" | "A1" | "A2";

function isFunctionModule(r: number, c: number, dim: number): boolean {
  if (r <= 7 && c <= 7) return true;
  if (r <= 7 && c >= dim - 8) return true;
  if (r >= dim - 8 && c <= 7) return true;
  if (r === 6 || c === 6) return true;
  if (r === 8 && c <= 8) return true;
  if (c === 8 && r <= 8) return true;
  if (r === 8 && c >= dim - 8) return true;
  if (c === 8 && r >= dim - 7) return true;
  // v2..v6 single alignment pattern at (dim - 7, dim - 7)
  if (dim >= 25 && r >= dim - 9 && r <= dim - 5 && c >= dim - 9 && c <= dim - 5) return true;
  return false;
}

function drawEmbeddedQrOntoLuminance(
  buf: Uint8ClampedArray,
  bufW: number,
  originX: number,
  originY: number,
  text: string,
  profile: CdpProfile,
  dpm: number,
  seedOffset = 0,
): { qrPixelSize: number } {
  const qr = QRCodeEncoder.encode(text, QRCodeDecoderErrorCorrectionLevel.M);
  const matrix = qr.getMatrix();
  const dim = matrix.getWidth();
  const qz = 4;
  const qrPixelSize = (dim + 2 * qz) * dpm;

  for (let mr = 0; mr < dim; mr++) {
    for (let mc = 0; mc < dim; mc++) {
      if (matrix.get(mc, mr) !== 1) continue;
      const px0 = originX + (mc + qz) * dpm;
      const py0 = originY + (mr + qz) * dpm;
      for (let dy = 0; dy < dpm; dy++) {
        const rowOff = (py0 + dy) * bufW;
        for (let dx = 0; dx < dpm; dx++) {
          buf[rowOff + px0 + dx] = 0;
        }
      }

      if (profile === "A0" || isFunctionModule(mr, mc, dim) || dpm < 5) continue;
      // Flip interior dots to white while preserving the 1-dot solid black rim
      const ratio = profile === "A2" ? 0.3 : 0.22;
      for (let dy = 1; dy < dpm - 1; dy++) {
        for (let dx = 1; dx < dpm - 1; dx++) {
          const hash = ((mr * 73856093) ^ (mc * 19349663) ^ (dy * 83492791) ^ (dx * 2971215073) ^ seedOffset) >>> 0;
          if ((hash % 100) / 100 < ratio) {
            buf[(py0 + dy) * bufW + px0 + dx] = 255;
            if (profile === "A2" && dx + 1 < dpm - 1 && dy + 1 < dpm - 1 && (hash & 3) === 0) {
              buf[(py0 + dy) * bufW + px0 + dx + 1] = 255;
              buf[(py0 + dy + 1) * bufW + px0 + dx] = 255;
            }
          }
        }
      }
    }
  }
  return { qrPixelSize };
}

describe("DevQrScannerWidget", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  afterEach(() => {
    cleanup();
  });

  it("opens, decodes transparent-background QR photos, and falls back to execCommand copy on HTTP", async () => {
    const qrPayload = "https://verify.productensure.com/v/1.ABCDEF1234567890.XYZ9876543210ABC";
    const { data, width, height } = renderQrRgba(qrPayload, 200);

    Object.defineProperty(URL, "createObjectURL", {
      value: vi.fn().mockReturnValue("blob:mock-qr-photo"),
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: vi.fn(),
      configurable: true,
    });

    class MockImage {
      naturalWidth = width;
      naturalHeight = height;
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_val: string) {
        queueMicrotask(() => this.onload?.());
      }
    }
    vi.stubGlobal("Image", MockImage);

    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(
      () =>
        ({
          fillStyle: "#ffffff",
          fillRect: vi.fn(),
          drawImage: vi.fn(),
          getImageData: () => ({ data, width, height }),
        }) as unknown as CanvasRenderingContext2D,
    );

    Object.defineProperty(navigator, "clipboard", {
      value: undefined,
      configurable: true,
    });
    const execMock = vi.fn().mockReturnValue(true);
    Object.defineProperty(document, "execCommand", {
      value: execMock,
      configurable: true,
    });

    render(<DevQrScannerWidget />);
    fireEvent.click(screen.getByRole("button", { name: "Open QR Scanner" }));
    expect(screen.getByText("QR Scanner Helper")).toBeTruthy();

    const fileInput = document.querySelector('input[accept="image/*"]') as HTMLInputElement;
    const file = new File(["fake-png"], "label.png", { type: "image/png" });
    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByText(qrPayload)).toBeTruthy();
    });
    expect(screen.getByText(/Decoded 1 QR code\(s\) from label\.png — copied to clipboard!/i)).toBeTruthy();
    expect(execMock).toHaveBeenCalledWith("copy");
  });

  it("reports clear non-HTTPS message when camera API is unavailable", () => {
    Object.defineProperty(navigator, "mediaDevices", {
      value: undefined,
      configurable: true,
    });

    render(<DevQrScannerWidget />);
    fireEvent.click(screen.getByRole("button", { name: "Open QR Scanner" }));
    fireEvent.click(screen.getByRole("button", { name: "Open Camera" }));

    expect(
      screen.getByText(/Camera requires HTTPS or localhost\. Use Upload Photo or Upload PDF\./i),
    ).toBeTruthy();
  });

  it("imports pdfjs-dist legacy build without ES2025 getOrInsertComputed errors", async () => {
    const pdfjsLib = await import("pdfjs-dist/legacy/build/pdf.mjs");
    expect(typeof pdfjsLib.getDocument).toBe("function");
    expect(pdfjsLib.GlobalWorkerOptions).toBeTruthy();
  });

  it("decodes single native-DPI A1 and A2 microtextured QR images", () => {
    for (const profile of ["A0", "A1", "A2"] as const) {
      const payload = `https://portal.productensure.com/v/1.ABCDEF1234567890${profile}.XYZ9876543210ABC12`;
      const size = 450;
      const lum = new Uint8ClampedArray(size * size).fill(255);
      drawEmbeddedQrOntoLuminance(lum, size, 20, 20, payload, profile, 9);
      const decoded = decodeLuminancesMultiQr(lum, size, size);
      expect(decoded).toEqual([payload]);
    }
  });

  it("decodes every single QR (10/10) on A4_4x10 sheets for A0, A1, and A2", () => {
    for (const profile of ["A0", "A1", "A2"] as const) {
      const sheetW = 1400;
      const sheetH = 1980;
      const lum = new Uint8ClampedArray(sheetW * sheetH).fill(255);
      const expected: string[] = [];

      for (let i = 0; i < 10; i++) {
        const col = i % 4;
        const row = Math.floor(i / 4);
        const payload = `https://portal.productensure.com/v/1.UNIT${profile}${String(i).padStart(16, "0")}.SIG${String(i).padStart(19, "0")}`;
        expected.push(payload);
        drawEmbeddedQrOntoLuminance(
          lum,
          sheetW,
          60 + col * 330,
          70 + row * 240,
          payload,
          profile,
          5,
          i * 97,
        );
      }

      const decoded = decodeLuminancesMultiQr(lum, sheetW, sheetH);
      expect(decoded).toHaveLength(10);
      for (const url of expected) {
        expect(decoded).toContain(url);
      }
    }
  });

  it("decodes every QR on non-4x10 custom grids (e.g. 3x3 mixed A0/A1/A2) and when BarcodeDetector returns partial results", async () => {
    const sheetW = 1200;
    const sheetH = 1350;
    const lum = new Uint8ClampedArray(sheetW * sheetH).fill(255);
    const profiles: CdpProfile[] = ["A0", "A1", "A2", "A1", "A2", "A0", "A2", "A1", "A0", "A2"];
    const expected: string[] = [];

    for (let i = 0; i < 10; i++) {
      const col = i % 3;
      const row = Math.floor(i / 3);
      const payload = `https://portal.productensure.com/v/1.MIX${String(i).padStart(19, "0")}.CHK${String(i).padStart(19, "0")}`;
      expected.push(payload);
      drawEmbeddedQrOntoLuminance(
        lum,
        sheetW,
        55 + col * 375,
        45 + row * 310,
        payload,
        profiles[i] ?? "A0",
        5,
        i * 131,
      );
    }

    const rgba = new Uint8ClampedArray(sheetW * sheetH * 4);
    for (let i = 0; i < lum.length; i++) {
      const v = lum[i] ?? 255;
      rgba[i * 4] = v;
      rgba[i * 4 + 1] = v;
      rgba[i * 4 + 2] = v;
      rgba[i * 4 + 3] = 255;
    }

    // Simulate browser BarcodeDetector returning only 3 of the 10 QRs
    vi.stubGlobal(
      "BarcodeDetector",
      class {
        async detect() {
          return [
            { rawValue: expected[0], boundingBox: { x: 55, y: 45, width: 210, height: 210 } },
            { rawValue: expected[5], boundingBox: { x: 805, y: 355, width: 210, height: 210 } },
            { rawValue: expected[8], boundingBox: { x: 805, y: 665, width: 210, height: 210 } },
          ];
        }
      },
    );

    const mockCanvas = {
      width: sheetW,
      height: sheetH,
      getContext: () => ({
        getImageData: () => ({ data: rgba, width: sheetW, height: sheetH }),
      }),
    } as unknown as HTMLCanvasElement;

    const decoded = await decodeCanvasMultiQr(mockCanvas);
    expect(decoded).toHaveLength(10);
    for (const url of expected) {
      expect(decoded).toContain(url);
    }
  });
});
