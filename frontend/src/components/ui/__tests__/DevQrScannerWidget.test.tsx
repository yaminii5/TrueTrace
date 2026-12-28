import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BarcodeFormat, QRCodeWriter } from "@zxing/library";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DevQrScannerWidget } from "../DevQrScannerWidget";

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

  it("decodes microtextured A2-style QR codes via smoothed fallback pass", async () => {
    const qrPayload = "https://verify.productensure.com/v/1.MICROTEXT1234567.SIG9876543210ABC";
    const { data, width, height } = renderQrRgba(qrPayload, 450);

    // Punch deterministic white sub-dots inside dark center regions (simulating A2 CDP texture)
    for (let y = 100; y < height - 100; y++) {
      for (let x = 100; x < width - 100; x++) {
        const idx = (y * width + x) * 4;
        if (data[idx + 3] === 255 && x % 4 <= 1 && y % 4 <= 1) {
          data[idx] = 255;
          data[idx + 1] = 255;
          data[idx + 2] = 255;
        }
      }
    }

    Object.defineProperty(URL, "createObjectURL", {
      value: vi.fn().mockReturnValue("blob:mock-a2-photo"),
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

    render(<DevQrScannerWidget />);
    fireEvent.click(screen.getByRole("button", { name: "Open QR Scanner" }));

    const fileInput = document.querySelector('input[accept="image/*"]') as HTMLInputElement;
    const file = new File(["fake-a2"], "a2-label.png", { type: "image/png" });
    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByText(qrPayload)).toBeTruthy();
    });
  });
});
