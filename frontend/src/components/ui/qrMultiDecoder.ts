import {
  BarcodeFormat,
  BinaryBitmap,
  BitMatrix,
  DecodeHintType,
  GlobalHistogramBinarizer,
  HybridBinarizer,
  LuminanceSource,
  QRCodeReader,
  RGBLuminanceSource,
} from "@zxing/library";

interface BarcodeDetectorBox {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
}

interface BarcodeDetectorLike {
  detect: (
    source: CanvasImageSource,
  ) => Promise<Array<{ rawValue?: string; boundingBox?: BarcodeDetectorBox }>>;
}

type BarcodeDetectorCtor = new (opts?: { formats: string[] }) => BarcodeDetectorLike;

interface FinderCandidate {
  x: number;
  y: number;
  moduleSize: number;
  count: number;
  diagonalOk: boolean;
}

interface Point2D {
  x: number;
  y: number;
}

interface QrTriple {
  bottomLeft: FinderCandidate;
  topLeft: FinderCandidate;
  topRight: FinderCandidate;
  moduleSize: number;
  score: number;
  indices: [number, number, number];
}

interface DecodedRegion {
  cx: number;
  cy: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  quad?: {
    tl: Point2D;
    u: Point2D;
    v: Point2D;
    det: number;
    marginS: number;
    marginT: number;
  };
}

export function createQrHints(): Map<DecodeHintType, unknown> {
  return new Map<DecodeHintType, unknown>([
    [DecodeHintType.TRY_HARDER, true],
    [DecodeHintType.POSSIBLE_FORMATS, [BarcodeFormat.QR_CODE]],
  ]);
}

export function computePdfRenderScale(pageWidthPt: number, pageHeightPt: number): number {
  const safeW = Math.max(pageWidthPt, 1);
  const safeH = Math.max(pageHeightPt, 1);
  // Target ~2200px width on A4 (~270 DPI) so even dense/15mm labels decode reliably across A0/A1/A2
  const targetScale = Math.max(3.8, 2200 / safeW);
  const maxDimScale = 3400 / Math.max(safeW, safeH);
  const maxAreaScale = Math.sqrt(8_500_000 / (safeW * safeH));
  return Math.max(1.0, Math.min(6.0, targetScale, maxDimScale, maxAreaScale));
}

export function rgbaToLuminances(
  rgba: Uint8ClampedArray,
  width: number,
  height: number,
): Uint8ClampedArray {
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

function boxBlurLuminance(
  lum: Uint8ClampedArray,
  w: number,
  h: number,
  radius: number,
): Uint8ClampedArray {
  const size = w * h;
  const tmp = new Uint8ClampedArray(size);
  const out = new Uint8ClampedArray(size);
  const win = 2 * radius + 1;

  for (let y = 0; y < h; y++) {
    const rowOff = y * w;
    let sum = 0;
    for (let dx = -radius; dx <= radius; dx++) {
      const cx = dx < 0 ? 0 : dx >= w ? w - 1 : dx;
      sum += lum[rowOff + cx] ?? 0;
    }
    tmp[rowOff] = Math.round(sum / win);
    for (let x = 1; x < w; x++) {
      const addX = x + radius < w ? x + radius : w - 1;
      const remX = x - radius - 1 >= 0 ? x - radius - 1 : 0;
      sum += (lum[rowOff + addX] ?? 0) - (lum[rowOff + remX] ?? 0);
      tmp[rowOff + x] = Math.round(sum / win);
    }
  }

  for (let x = 0; x < w; x++) {
    let sum = 0;
    for (let dy = -radius; dy <= radius; dy++) {
      const cy = dy < 0 ? 0 : dy >= h ? h - 1 : dy;
      sum += tmp[cy * w + x] ?? 0;
    }
    out[x] = Math.round(sum / win);
    for (let y = 1; y < h; y++) {
      const addY = y + radius < h ? y + radius : h - 1;
      const remY = y - radius - 1 >= 0 ? y - radius - 1 : 0;
      sum += (tmp[addY * w + x] ?? 0) - (tmp[remY * w + x] ?? 0);
      out[y * w + x] = Math.round(sum / win);
    }
  }

  return out;
}

function morphFilter1D(
  src: Uint8ClampedArray,
  w: number,
  h: number,
  radius: number,
  takeMin: boolean,
): Uint8ClampedArray {
  const tmp = new Uint8ClampedArray(w * h);
  const out = new Uint8ClampedArray(w * h);

  for (let y = 0; y < h; y++) {
    const rowOff = y * w;
    for (let x = 0; x < w; x++) {
      const xStart = x - radius > 0 ? x - radius : 0;
      const xEnd = x + radius < w - 1 ? x + radius : w - 1;
      let best = src[rowOff + xStart] ?? 0;
      for (let k = xStart + 1; k <= xEnd; k++) {
        const v = src[rowOff + k] ?? 0;
        if (takeMin ? v < best : v > best) best = v;
      }
      tmp[rowOff + x] = best;
    }
  }

  for (let y = 0; y < h; y++) {
    const yStart = y - radius > 0 ? y - radius : 0;
    const yEnd = y + radius < h - 1 ? y + radius : h - 1;
    const outOff = y * w;
    for (let x = 0; x < w; x++) {
      let best = tmp[yStart * w + x] ?? 0;
      for (let k = yStart + 1; k <= yEnd; k++) {
        const v = tmp[k * w + x] ?? 0;
        if (takeMin ? v < best : v > best) best = v;
      }
      out[outOff + x] = best;
    }
  }

  return out;
}

// Morphological closing on dark pixels (min then max) eliminates A1/A2 interior white micro-voids
// inside dark data modules while preserving white modules >= (2*radius + 1) pixels wide.
function morphCloseDarkLuminance(
  lum: Uint8ClampedArray,
  w: number,
  h: number,
  radius: number,
): Uint8ClampedArray {
  const dilatedDark = morphFilter1D(lum, w, h, radius, true);
  return morphFilter1D(dilatedDark, w, h, radius, false);
}

function downsampleArea(
  lum: Uint8ClampedArray,
  w: number,
  h: number,
  targetShortSide: number,
): { data: Uint8ClampedArray; width: number; height: number } {
  const shortSide = Math.min(w, h);
  if (shortSide <= targetShortSide) {
    return { data: lum, width: w, height: h };
  }
  const scale = targetShortSide / shortSide;
  const newW = Math.max(16, Math.round(w * scale));
  const newH = Math.max(16, Math.round(h * scale));
  const out = new Uint8ClampedArray(newW * newH);

  for (let ny = 0; ny < newH; ny++) {
    const sy0 = Math.floor((ny * h) / newH);
    const sy1 = Math.max(sy0 + 1, Math.min(h, Math.ceil(((ny + 1) * h) / newH)));
    for (let nx = 0; nx < newW; nx++) {
      const sx0 = Math.floor((nx * w) / newW);
      const sx1 = Math.max(sx0 + 1, Math.min(w, Math.ceil(((nx + 1) * w) / newW)));
      let sum = 0;
      let count = 0;
      for (let sy = sy0; sy < sy1; sy++) {
        const off = sy * w;
        for (let sx = sx0; sx < sx1; sx++) {
          sum += lum[off + sx] ?? 0;
          count++;
        }
      }
      out[ny * newW + nx] = Math.round(sum / count);
    }
  }
  return { data: out, width: newW, height: newH };
}

function upscaleBilinear(
  lum: Uint8ClampedArray,
  w: number,
  h: number,
  factor: number,
): { data: Uint8ClampedArray; width: number; height: number } {
  const newW = Math.round(w * factor);
  const newH = Math.round(h * factor);
  const out = new Uint8ClampedArray(newW * newH);

  for (let ny = 0; ny < newH; ny++) {
    const fy = (ny + 0.5) / factor - 0.5;
    const y0 = Math.max(0, Math.min(h - 1, Math.floor(fy)));
    const y1 = Math.min(h - 1, y0 + 1);
    const wy = Math.max(0, Math.min(1, fy - y0));
    const row0 = y0 * w;
    const row1 = y1 * w;

    for (let nx = 0; nx < newW; nx++) {
      const fx = (nx + 0.5) / factor - 0.5;
      const x0 = Math.max(0, Math.min(w - 1, Math.floor(fx)));
      const x1 = Math.min(w - 1, x0 + 1);
      const wx = Math.max(0, Math.min(1, fx - x0));

      const top = (lum[row0 + x0] ?? 0) * (1 - wx) + (lum[row0 + x1] ?? 0) * wx;
      const bot = (lum[row1 + x0] ?? 0) * (1 - wx) + (lum[row1 + x1] ?? 0) * wx;
      out[ny * newW + nx] = Math.round(top * (1 - wy) + bot * wy);
    }
  }
  return { data: out, width: newW, height: newH };
}

function tryDecodeSource(
  source: LuminanceSource,
  reader: QRCodeReader,
  hints: Map<DecodeHintType, unknown>,
): string | null {
  try {
    const hybrid = new BinaryBitmap(new HybridBinarizer(source));
    const txt = reader.decode(hybrid, hints).getText().trim();
    if (txt) return txt;
  } catch {
    // Fall through to GlobalHistogramBinarizer
  }
  try {
    const global = new BinaryBitmap(new GlobalHistogramBinarizer(source));
    const txt = reader.decode(global, hints).getText().trim();
    if (txt) return txt;
  } catch {
    // No decode on this representation
  }
  return null;
}

function tryDecodeLuminanceBuffer(
  lum: Uint8ClampedArray,
  w: number,
  h: number,
  reader: QRCodeReader,
  hints: Map<DecodeHintType, unknown>,
): string | null {
  if (w < 16 || h < 16) return null;
  return tryDecodeSource(new RGBLuminanceSource(lum, w, h, w, h, 0, 0), reader, hints);
}

function decodeSingleQrCrop(
  lum: Uint8ClampedArray,
  w: number,
  h: number,
  reader: QRCodeReader,
  hints: Map<DecodeHintType, unknown>,
): string | null {
  if (w < 16 || h < 16) return null;

  // 1. Raw luminance fast-path (immediately decodes crisp A0 and clean blurred inputs)
  const rawHit = tryDecodeLuminanceBuffer(lum, w, h, reader, hints);
  if (rawHit) return rawHit;

  // 2. 3x3 box blur: smooths sparse A1/A2 micro-voids at PDF/camera module sizes (2.5-6 px/mod)
  const blur1 = boxBlurLuminance(lum, w, h, 1);
  const blur1Hit = tryDecodeLuminanceBuffer(blur1, w, h, reader, hints);
  if (blur1Hit) return blur1Hit;

  // 3. 3x3 morphological black-closing: closes 1x1 & 2x2 white voids in native 300/600 DPI A1/A2 PNGs
  const close1 = morphCloseDarkLuminance(lum, w, h, 1);
  const close1Hit = tryDecodeLuminanceBuffer(close1, w, h, reader, hints);
  if (close1Hit) return close1Hit;

  const shortSide = Math.min(w, h);
  const longSide = Math.max(w, h);

  // 4. 5x5 box blur for medium/large A1/A2 labels
  if (shortSide >= 160) {
    const blur2 = boxBlurLuminance(lum, w, h, 2);
    const blur2Hit = tryDecodeLuminanceBuffer(blur2, w, h, reader, hints);
    if (blur2Hit) return blur2Hit;
  }

  // 5. 5x5 morphological black-closing for high-DPI (1200 DPI) A2 clusters
  if (shortSide >= 220) {
    const close2 = morphCloseDarkLuminance(lum, w, h, 2);
    const close2Hit = tryDecodeLuminanceBuffer(close2, w, h, reader, hints);
    if (close2Hit) return close2Hit;
  }

  // 6. Area-averaged downsampling for very high-DPI PNGs or close-up camera photos
  if (shortSide >= 260) {
    const ds = downsampleArea(lum, w, h, 180);
    const dsHit = tryDecodeLuminanceBuffer(ds.data, ds.width, ds.height, reader, hints);
    if (dsHit) return dsHit;
    const dsBlur = boxBlurLuminance(ds.data, ds.width, ds.height, 1);
    const dsBlurHit = tryDecodeLuminanceBuffer(dsBlur, ds.width, ds.height, reader, hints);
    if (dsBlurHit) return dsBlurHit;
  }

  // 7. 2x bilinear upscaling for very small/dense QRs (<2.2 px/mod)
  if (longSide <= 280) {
    const up = upscaleBilinear(lum, w, h, 2);
    const upHit = tryDecodeLuminanceBuffer(up.data, up.width, up.height, reader, hints);
    if (upHit) return upHit;
    const upBlur = boxBlurLuminance(up.data, up.width, up.height, 1);
    const upBlurHit = tryDecodeLuminanceBuffer(upBlur, up.width, up.height, reader, hints);
    if (upBlurHit) return upBlurHit;
  }

  // 8. Inverted contrast fallback (white-on-dark labels)
  const rawInv = tryDecodeSource(
    new RGBLuminanceSource(lum, w, h, w, h, 0, 0).invert(),
    reader,
    hints,
  );
  if (rawInv) return rawInv;
  const blurInv = tryDecodeSource(
    new RGBLuminanceSource(blur1, w, h, w, h, 0, 0).invert(),
    reader,
    hints,
  );
  if (blurInv) return blurInv;

  return null;
}

function foundPatternCross(stateCount: Int32Array): boolean {
  let totalModuleSize = 0;
  for (let i = 0; i < 5; i++) {
    const count = stateCount[i] ?? 0;
    if (count === 0) return false;
    totalModuleSize += count;
  }
  if (totalModuleSize < 7) return false;
  const moduleSize = totalModuleSize / 7.0;
  const maxVariance = moduleSize / 2.0;
  return (
    Math.abs(moduleSize - (stateCount[0] ?? 0)) < maxVariance &&
    Math.abs(moduleSize - (stateCount[1] ?? 0)) < maxVariance &&
    Math.abs(3.0 * moduleSize - (stateCount[2] ?? 0)) < 3.0 * maxVariance &&
    Math.abs(moduleSize - (stateCount[3] ?? 0)) < maxVariance &&
    Math.abs(moduleSize - (stateCount[4] ?? 0)) < maxVariance
  );
}

function centerFromEnd(stateCount: Int32Array, end: number): number {
  return end - (stateCount[4] ?? 0) - (stateCount[3] ?? 0) - (stateCount[2] ?? 0) / 2.0;
}

function crossCheckAxis(
  matrix: BitMatrix,
  startPos: number,
  fixedCoord: number,
  maxCount: number,
  originalTotal: number,
  crossState: Int32Array,
  vertical: boolean,
  maxDeltaNumerator: number,
): number {
  const limit = vertical ? matrix.getHeight() : matrix.getWidth();
  const isDark = (pos: number): boolean =>
    vertical ? matrix.get(fixedCoord, pos) : matrix.get(pos, fixedCoord);

  crossState.fill(0);
  let pos = startPos;
  while (pos >= 0 && isDark(pos)) {
    crossState[2] = (crossState[2] ?? 0) + 1;
    pos--;
  }
  if (pos < 0) return NaN;
  while (pos >= 0 && !isDark(pos) && (crossState[1] ?? 0) <= maxCount) {
    crossState[1] = (crossState[1] ?? 0) + 1;
    pos--;
  }
  if (pos < 0 || (crossState[1] ?? 0) > maxCount) return NaN;
  while (pos >= 0 && isDark(pos) && (crossState[0] ?? 0) <= maxCount) {
    crossState[0] = (crossState[0] ?? 0) + 1;
    pos--;
  }
  if ((crossState[0] ?? 0) > maxCount) return NaN;

  pos = startPos + 1;
  while (pos < limit && isDark(pos)) {
    crossState[2] = (crossState[2] ?? 0) + 1;
    pos++;
  }
  if (pos === limit) return NaN;
  while (pos < limit && !isDark(pos) && (crossState[3] ?? 0) < maxCount) {
    crossState[3] = (crossState[3] ?? 0) + 1;
    pos++;
  }
  if (pos === limit || (crossState[3] ?? 0) >= maxCount) return NaN;
  while (pos < limit && isDark(pos) && (crossState[4] ?? 0) < maxCount) {
    crossState[4] = (crossState[4] ?? 0) + 1;
    pos++;
  }
  if ((crossState[4] ?? 0) >= maxCount) return NaN;

  const total =
    (crossState[0] ?? 0) +
    (crossState[1] ?? 0) +
    (crossState[2] ?? 0) +
    (crossState[3] ?? 0) +
    (crossState[4] ?? 0);
  if (5 * Math.abs(total - originalTotal) >= maxDeltaNumerator * originalTotal) return NaN;
  return foundPatternCross(crossState) ? centerFromEnd(crossState, pos) : NaN;
}

function crossCheckDiagonal(
  matrix: BitMatrix,
  startI: number,
  centerJ: number,
  maxCount: number,
  originalTotal: number,
  crossState: Int32Array,
): boolean {
  const maxI = matrix.getHeight();
  const maxJ = matrix.getWidth();
  crossState.fill(0);

  let step = 0;
  while (startI >= step && centerJ >= step && matrix.get(centerJ - step, startI - step)) {
    crossState[2] = (crossState[2] ?? 0) + 1;
    step++;
  }
  if (startI < step || centerJ < step) return false;
  while (
    startI >= step &&
    centerJ >= step &&
    !matrix.get(centerJ - step, startI - step) &&
    (crossState[1] ?? 0) <= maxCount
  ) {
    crossState[1] = (crossState[1] ?? 0) + 1;
    step++;
  }
  if (startI < step || centerJ < step || (crossState[1] ?? 0) > maxCount) return false;
  while (
    startI >= step &&
    centerJ >= step &&
    matrix.get(centerJ - step, startI - step) &&
    (crossState[0] ?? 0) <= maxCount
  ) {
    crossState[0] = (crossState[0] ?? 0) + 1;
    step++;
  }
  if ((crossState[0] ?? 0) > maxCount) return false;

  step = 1;
  while (
    startI + step < maxI &&
    centerJ + step < maxJ &&
    matrix.get(centerJ + step, startI + step)
  ) {
    crossState[2] = (crossState[2] ?? 0) + 1;
    step++;
  }
  if (startI + step >= maxI || centerJ + step >= maxJ) return false;
  while (
    startI + step < maxI &&
    centerJ + step < maxJ &&
    !matrix.get(centerJ + step, startI + step) &&
    (crossState[3] ?? 0) < maxCount
  ) {
    crossState[3] = (crossState[3] ?? 0) + 1;
    step++;
  }
  if (startI + step >= maxI || centerJ + step >= maxJ || (crossState[3] ?? 0) >= maxCount) {
    return false;
  }
  while (
    startI + step < maxI &&
    centerJ + step < maxJ &&
    matrix.get(centerJ + step, startI + step) &&
    (crossState[4] ?? 0) < maxCount
  ) {
    crossState[4] = (crossState[4] ?? 0) + 1;
    step++;
  }
  if ((crossState[4] ?? 0) >= maxCount) return false;

  const total =
    (crossState[0] ?? 0) +
    (crossState[1] ?? 0) +
    (crossState[2] ?? 0) +
    (crossState[3] ?? 0) +
    (crossState[4] ?? 0);
  return Math.abs(total - originalTotal) < 2 * originalTotal && foundPatternCross(crossState);
}

function findAllFinderPatterns(matrix: BitMatrix): FinderCandidate[] {
  const maxI = matrix.getHeight();
  const maxJ = matrix.getWidth();
  const iSkip = maxI > 700 ? 2 : 1;
  const stateCount = new Int32Array(5);
  const crossState = new Int32Array(5);
  const centers: FinderCandidate[] = [];

  const handleCandidate = (i: number, j: number): boolean => {
    const s2 = stateCount[2] ?? 0;
    const total =
      (stateCount[0] ?? 0) + (stateCount[1] ?? 0) + s2 + (stateCount[3] ?? 0) + (stateCount[4] ?? 0);
    let centerJ = centerFromEnd(stateCount, j);
    const centerI = crossCheckAxis(
      matrix,
      i,
      Math.floor(centerJ),
      s2,
      total,
      crossState,
      true,
      2,
    );
    if (Number.isNaN(centerI)) return false;

    centerJ = crossCheckAxis(
      matrix,
      Math.floor(centerJ),
      Math.floor(centerI),
      s2,
      total,
      crossState,
      false,
      1,
    );
    if (Number.isNaN(centerJ)) return false;

    const diagOk = crossCheckDiagonal(
      matrix,
      Math.floor(centerI),
      Math.floor(centerJ),
      s2,
      total,
      crossState,
    );
    const estMod = total / 7.0;
    for (const c of centers) {
      if (Math.abs(centerI - c.y) <= estMod && Math.abs(centerJ - c.x) <= estMod) {
        const diff = Math.abs(estMod - c.moduleSize);
        if (diff <= 1.0 || diff <= c.moduleSize) {
          const nextCount = c.count + 1;
          c.x = (c.count * c.x + centerJ) / nextCount;
          c.y = (c.count * c.y + centerI) / nextCount;
          c.moduleSize = (c.count * c.moduleSize + estMod) / nextCount;
          c.count = nextCount;
          c.diagonalOk = c.diagonalOk || diagOk;
          return true;
        }
      }
    }
    centers.push({
      x: centerJ,
      y: centerI,
      moduleSize: estMod,
      count: 1,
      diagonalOk: diagOk,
    });
    return true;
  };

  for (let i = iSkip - 1; i < maxI; i += iSkip) {
    stateCount.fill(0);
    let currentState = 0;
    for (let j = 0; j < maxJ; j++) {
      if (matrix.get(j, i)) {
        if ((currentState & 1) === 1) currentState++;
        stateCount[currentState] = (stateCount[currentState] ?? 0) + 1;
      } else if ((currentState & 1) === 0) {
        if (currentState === 4) {
          if (foundPatternCross(stateCount) && handleCandidate(i, j)) {
            currentState = 0;
            stateCount.fill(0);
            continue;
          }
          stateCount[0] = stateCount[2] ?? 0;
          stateCount[1] = stateCount[3] ?? 0;
          stateCount[2] = stateCount[4] ?? 0;
          stateCount[3] = 1;
          stateCount[4] = 0;
          currentState = 3;
        } else {
          currentState++;
          stateCount[currentState] = (stateCount[currentState] ?? 0) + 1;
        }
      } else {
        stateCount[currentState] = (stateCount[currentState] ?? 0) + 1;
      }
    }
    if (foundPatternCross(stateCount)) {
      handleCandidate(i, maxJ);
    }
  }

  return centers;
}

function buildCandidateTriples(centers: FinderCandidate[]): QrTriple[] {
  const n = centers.length;
  if (n < 3) return [];

  const triples: QrTriple[] = [];
  for (let aIdx = 0; aIdx < n; aIdx++) {
    const a = centers[aIdx];
    if (!a) continue;
    const neighbors: Array<{ idx: number; candidate: FinderCandidate; dist: number }> = [];
    for (let bIdx = 0; bIdx < n; bIdx++) {
      if (bIdx === aIdx) continue;
      const b = centers[bIdx];
      if (!b) continue;
      const maxM = Math.max(a.moduleSize, b.moduleSize);
      const minM = Math.min(a.moduleSize, b.moduleSize);
      if (maxM / minM > 1.6) continue;
      const d = Math.hypot(b.x - a.x, b.y - a.y);
      if (d >= 10.0 * minM && d <= 195.0 * maxM) {
        neighbors.push({ idx: bIdx, candidate: b, dist: d });
      }
    }

    for (let i = 0; i < neighbors.length; i++) {
      const nb1 = neighbors[i];
      if (!nb1) continue;
      const b = nb1.candidate;
      for (let j = i + 1; j < neighbors.length; j++) {
        const nb2 = neighbors[j];
        if (!nb2) continue;
        const c = nb2.candidate;
        const minLeg = Math.min(nb1.dist, nb2.dist);
        const maxLeg = Math.max(nb1.dist, nb2.dist);
        if (minLeg / maxLeg < 0.58) continue;

        const maxM = Math.max(a.moduleSize, b.moduleSize, c.moduleSize);
        const minM = Math.min(a.moduleSize, b.moduleSize, c.moduleSize);
        if (maxM / minM > 1.6) continue;
        const mAvg = (a.moduleSize + b.moduleSize + c.moduleSize) / 3.0;

        const vx1 = b.x - a.x;
        const vy1 = b.y - a.y;
        const vx2 = c.x - a.x;
        const vy2 = c.y - a.y;
        const dot = vx1 * vx2 + vy1 * vy2;
        const cosTheta = Math.abs(dot) / (nb1.dist * nb2.dist);
        if (cosTheta > 0.45) continue;

        const cross = vx1 * vy2 - vy1 * vx2;
        if (Math.abs(cross) < 1e-3) continue;

        const impliedDim = Math.round((nb1.dist + nb2.dist) / (2.0 * mAvg)) + 7;
        if (impliedDim < 19 || impliedDim > 185) continue;

        const topRight = cross > 0 ? b : c;
        const bottomLeft = cross > 0 ? c : b;
        const trIdx = cross > 0 ? nb1.idx : nb2.idx;
        const blIdx = cross > 0 ? nb2.idx : nb1.idx;

        const sizeSpread = (maxM - minM) / mAvg;
        const legErr = 1.0 - minLeg / maxLeg;
        const diagPenalty = a.diagonalOk && b.diagonalOk && c.diagonalOk ? 0.0 : 0.35;
        const countBonus = Math.min(12, a.count + b.count + c.count) * 0.015;
        const score = sizeSpread * 2.0 + legErr * 2.0 + cosTheta * 3.0 + diagPenalty - countBonus;

        triples.push({
          topLeft: a,
          topRight,
          bottomLeft,
          moduleSize: mAvg,
          score,
          indices: [aIdx, trIdx, blIdx],
        });
      }
    }
  }

  triples.sort((t1, t2) => t1.score - t2.score);
  return triples;
}

function buildQuadSpec(triple: QrTriple, padModules: number) {
  const tl = triple.topLeft;
  const tr = triple.topRight;
  const bl = triple.bottomLeft;
  const u = { x: tr.x - tl.x, y: tr.y - tl.y };
  const v = { x: bl.x - tl.x, y: bl.y - tl.y };
  const uLen = Math.hypot(u.x, u.y);
  const vLen = Math.hypot(v.x, v.y);
  const det = u.x * v.y - u.y * v.x;
  return {
    tl: { x: tl.x, y: tl.y },
    u,
    v,
    det,
    marginS: (padModules * triple.moduleSize) / Math.max(uLen, 1),
    marginT: (padModules * triple.moduleSize) / Math.max(vLen, 1),
  };
}

function extractQuadMaskedCrop(
  lum: Uint8ClampedArray,
  imgW: number,
  imgH: number,
  triple: QrTriple,
): { data: Uint8ClampedArray; width: number; height: number; region: DecodedRegion } | null {
  const m = triple.moduleSize;
  const tl = triple.topLeft;
  const tr = triple.topRight;
  const bl = triple.bottomLeft;
  const brX = tr.x + bl.x - tl.x;
  const brY = tr.y + bl.y - tl.y;

  const pad = Math.ceil(6.2 * m);
  const x0 = Math.max(0, Math.floor(Math.min(tl.x, tr.x, bl.x, brX) - pad));
  const y0 = Math.max(0, Math.floor(Math.min(tl.y, tr.y, bl.y, brY) - pad));
  const x1 = Math.min(imgW, Math.ceil(Math.max(tl.x, tr.x, bl.x, brX) + pad));
  const y1 = Math.min(imgH, Math.ceil(Math.max(tl.y, tr.y, bl.y, brY) + pad));
  const cw = x1 - x0;
  const ch = y1 - y0;
  if (cw < 16 || ch < 16) return null;

  // Add a clean white border around the crop so edge-hugging QRs still have a full quiet zone
  const border = Math.max(6, Math.ceil(2.0 * m));
  const outW = cw + border * 2;
  const outH = ch + border * 2;
  const out = new Uint8ClampedArray(outW * outH);
  out.fill(255);

  const quad = buildQuadSpec(triple, 5.4);
  const useMask = Math.abs(quad.det) > 1e-3;
  const sMin = -quad.marginS;
  const sMax = 1.08 + quad.marginS;
  const tMin = -quad.marginT;
  const tMax = 1.08 + quad.marginT;

  for (let dy = 0; dy < ch; dy++) {
    const sy = y0 + dy;
    const srcOff = sy * imgW;
    const dstOff = (dy + border) * outW + border;
    const relY = sy - quad.tl.y;
    for (let dx = 0; dx < cw; dx++) {
      const sx = x0 + dx;
      if (useMask) {
        const relX = sx - quad.tl.x;
        const s = (relX * quad.v.y - relY * quad.v.x) / quad.det;
        const t = (quad.u.x * relY - quad.u.y * relX) / quad.det;
        if (s < sMin || s > sMax || t < tMin || t > tMax) {
          continue;
        }
      }
      out[dstOff + dx] = lum[srcOff + sx] ?? 255;
    }
  }

  const maskQuad = buildQuadSpec(triple, 4.1);
  return {
    data: out,
    width: outW,
    height: outH,
    region: {
      cx: (tl.x + brX) / 2.0,
      cy: (tl.y + brY) / 2.0,
      x0,
      y0,
      x1,
      y1,
      quad: Math.abs(maskQuad.det) > 1e-3 ? maskQuad : undefined,
    },
  };
}

function isPointInsideRegions(x: number, y: number, regions: DecodedRegion[]): boolean {
  for (const r of regions) {
    if (x < r.x0 || x > r.x1 || y < r.y0 || y > r.y1) continue;
    if (r.quad) {
      const relX = x - r.quad.tl.x;
      const relY = y - r.quad.tl.y;
      const s = (relX * r.quad.v.y - relY * r.quad.v.x) / r.quad.det;
      const t = (r.quad.u.x * relY - r.quad.u.y * relX) / r.quad.det;
      if (
        s >= -r.quad.marginS &&
        s <= 1.05 + r.quad.marginS &&
        t >= -r.quad.marginT &&
        t <= 1.05 + r.quad.marginT
      ) {
        return true;
      }
    } else {
      return true;
    }
  }
  return false;
}

function whiteOutRegion(
  lum: Uint8ClampedArray,
  imgW: number,
  imgH: number,
  region: DecodedRegion,
): void {
  const xStart = Math.max(0, Math.floor(region.x0));
  const yStart = Math.max(0, Math.floor(region.y0));
  const xEnd = Math.min(imgW, Math.ceil(region.x1));
  const yEnd = Math.min(imgH, Math.ceil(region.y1));

  if (!region.quad) {
    for (let y = yStart; y < yEnd; y++) {
      lum.fill(255, y * imgW + xStart, y * imgW + xEnd);
    }
    return;
  }

  const q = region.quad;
  const sMin = -q.marginS;
  const sMax = 1.05 + q.marginS;
  const tMin = -q.marginT;
  const tMax = 1.05 + q.marginT;

  for (let y = yStart; y < yEnd; y++) {
    const off = y * imgW;
    const relY = y - q.tl.y;
    for (let x = xStart; x < xEnd; x++) {
      const relX = x - q.tl.x;
      const s = (relX * q.v.y - relY * q.v.x) / q.det;
      const t = (q.u.x * relY - q.u.y * relX) / q.det;
      if (s >= sMin && s <= sMax && t >= tMin && t <= tMax) {
        lum[off + x] = 255;
      }
    }
  }
}

function extractCropWithWhiteBorder(
  lum: Uint8ClampedArray,
  imgW: number,
  x0: number,
  y0: number,
  cw: number,
  ch: number,
  border = 8,
): { data: Uint8ClampedArray; width: number; height: number } {
  const outW = cw + border * 2;
  const outH = ch + border * 2;
  const out = new Uint8ClampedArray(outW * outH);
  out.fill(255);
  for (let dy = 0; dy < ch; dy++) {
    const srcOff = (y0 + dy) * imgW + x0;
    const dstOff = (dy + border) * outW + border;
    out.set(lum.subarray(srcOff, srcOff + cw), dstOff);
  }
  return { data: out, width: outW, height: outH };
}

function decodeFinderPass(
  lum: Uint8ClampedArray,
  width: number,
  height: number,
  useGlobalBinarizer: boolean,
  reader: QRCodeReader,
  hints: Map<DecodeHintType, unknown>,
  found: Set<string>,
  decodedRegions: DecodedRegion[],
): { unconsumedCenters: FinderCandidate[]; newlyDecoded: DecodedRegion[] } {
  const source = new RGBLuminanceSource(lum, width, height, width, height, 0, 0);
  const binarizer = useGlobalBinarizer
    ? new GlobalHistogramBinarizer(source)
    : new HybridBinarizer(source);
  const matrix = binarizer.getBlackMatrix();
  const centers = findAllFinderPatterns(matrix);
  const triples = buildCandidateTriples(centers);

  const consumed = new Uint8Array(centers.length);
  const newlyDecoded: DecodedRegion[] = [];

  for (const triple of triples) {
    const [aIdx, trIdx, blIdx] = triple.indices;
    if ((consumed[aIdx] ?? 0) || (consumed[trIdx] ?? 0) || (consumed[blIdx] ?? 0)) continue;

    const brX = triple.topRight.x + triple.bottomLeft.x - triple.topLeft.x;
    const brY = triple.topRight.y + triple.bottomLeft.y - triple.topLeft.y;
    const cx = (triple.topLeft.x + brX) / 2.0;
    const cy = (triple.topLeft.y + brY) / 2.0;
    if (isPointInsideRegions(cx, cy, decodedRegions)) {
      consumed[aIdx] = 1;
      consumed[trIdx] = 1;
      consumed[blIdx] = 1;
      continue;
    }

    const cropped = extractQuadMaskedCrop(lum, width, height, triple);
    if (!cropped) continue;

    const text = decodeSingleQrCrop(cropped.data, cropped.width, cropped.height, reader, hints);
    if (text) {
      found.add(text);
      consumed[aIdx] = 1;
      consumed[trIdx] = 1;
      consumed[blIdx] = 1;
      decodedRegions.push(cropped.region);
      newlyDecoded.push(cropped.region);
    }
  }

  const unconsumedCenters: FinderCandidate[] = [];
  for (let i = 0; i < centers.length; i++) {
    const c = centers[i];
    if (c && !(consumed[i] ?? 0) && !isPointInsideRegions(c.x, c.y, decodedRegions)) {
      unconsumedCenters.push(c);
    }
  }
  return { unconsumedCenters, newlyDecoded };
}

function estimatePaperDarkThreshold(lum: Uint8ClampedArray, width: number, height: number): number {
  const stepX = Math.max(1, Math.floor(width / 32));
  const stepY = Math.max(1, Math.floor(height / 32));
  const hist = new Int32Array(256);
  let total = 0;
  for (let y = 0; y < height; y += stepY) {
    const off = y * width;
    for (let x = 0; x < width; x += stepX) {
      const v = lum[off + x] ?? 255;
      hist[v] = (hist[v] ?? 0) + 1;
      total++;
    }
  }
  const targetRank = Math.floor(total * 0.75);
  let acc = 0;
  let paperLuma = 240;
  for (let v = 0; v < 256; v++) {
    acc += hist[v] ?? 0;
    if (acc >= targetRank) {
      paperLuma = v;
      break;
    }
  }
  return Math.max(64, Math.min(180, Math.round(paperLuma * 0.72)));
}

function findResidualDarkBlobs(
  lum: Uint8ClampedArray,
  width: number,
  height: number,
): Array<{ x0: number; y0: number; x1: number; y1: number }> {
  const block = 8;
  const gw = Math.ceil(width / block);
  const gh = Math.ceil(height / block);
  const rawGrid = new Uint8Array(gw * gh);
  const darkThresh = estimatePaperDarkThreshold(lum, width, height);

  for (let gy = 0; gy < gh; gy++) {
    const y0 = gy * block;
    const y1 = Math.min(height, y0 + block);
    for (let gx = 0; gx < gw; gx++) {
      const x0 = gx * block;
      const x1 = Math.min(width, x0 + block);
      let darkCount = 0;
      for (let y = y0; y < y1; y += 2) {
        const off = y * width;
        for (let x = x0; x < x1; x += 2) {
          if ((lum[off + x] ?? 255) < darkThresh) darkCount++;
        }
      }
      if (darkCount >= 2) {
        rawGrid[gy * gw + gx] = 1;
      }
    }
  }

  // 1-block dilation bridges 1-module white gaps inside a QR into one connected blob
  const grid = new Uint8Array(gw * gh);
  for (let gy = 0; gy < gh; gy++) {
    for (let gx = 0; gx < gw; gx++) {
      if (!(rawGrid[gy * gw + gx] ?? 0)) continue;
      for (let dy = -1; dy <= 1; dy++) {
        const ny = gy + dy;
        if (ny < 0 || ny >= gh) continue;
        for (let dx = -1; dx <= 1; dx++) {
          const nx = gx + dx;
          if (nx >= 0 && nx < gw) grid[ny * gw + nx] = 1;
        }
      }
    }
  }

  const visited = new Uint8Array(gw * gh);
  const queueX = new Int32Array(gw * gh);
  const queueY = new Int32Array(gw * gh);
  const boxes: Array<{ x0: number; y0: number; x1: number; y1: number }> = [];

  for (let gy = 0; gy < gh; gy++) {
    for (let gx = 0; gx < gw; gx++) {
      const startIdx = gy * gw + gx;
      if (!(grid[startIdx] ?? 0) || (visited[startIdx] ?? 0)) continue;
      visited[startIdx] = 1;
      let head = 0;
      let tail = 0;
      queueX[tail] = gx;
      queueY[tail] = gy;
      tail++;

      let minGx = gx;
      let maxGx = gx;
      let minGy = gy;
      let maxGy = gy;

      while (head < tail) {
        const cx = queueX[head] ?? 0;
        const cy = queueY[head] ?? 0;
        head++;
        if (cx < minGx) minGx = cx;
        if (cx > maxGx) maxGx = cx;
        if (cy < minGy) minGy = cy;
        if (cy > maxGy) maxGy = cy;

        for (let dy = -1; dy <= 1; dy++) {
          const ny = cy + dy;
          if (ny < 0 || ny >= gh) continue;
          for (let dx = -1; dx <= 1; dx++) {
            const nx = cx + dx;
            if (nx < 0 || nx >= gw) continue;
            const nIdx = ny * gw + nx;
            if ((grid[nIdx] ?? 0) && !(visited[nIdx] ?? 0)) {
              visited[nIdx] = 1;
              queueX[tail] = nx;
              queueY[tail] = ny;
              tail++;
            }
          }
        }
      }

      const pxW = (maxGx - minGx + 1) * block;
      const pxH = (maxGy - minGy + 1) * block;
      if (pxW >= 36 && pxH >= 36) {
        const pad = 12;
        boxes.push({
          x0: Math.max(0, minGx * block - pad),
          y0: Math.max(0, minGy * block - pad),
          x1: Math.min(width, (maxGx + 1) * block + pad),
          y1: Math.min(height, (maxGy + 1) * block + pad),
        });
      }
    }
  }

  return boxes;
}

export function decodeLuminancesMultiQr(
  luminances: Uint8ClampedArray,
  width: number,
  height: number,
  initialRegions: DecodedRegion[] = [],
  initialValues: string[] = [],
): string[] {
  if (width < 16 || height < 16) return initialValues;

  const found = new Set<string>(initialValues);
  const decodedRegions: DecodedRegion[] = [...initialRegions];
  const reader = new QRCodeReader();
  const hints = createQrHints();

  // Tier 1: Full-page Multi-QR Finder Pattern detection + tight quad-masked A0/A1/A2 decoding
  const pass1 = decodeFinderPass(
    luminances,
    width,
    height,
    false,
    reader,
    hints,
    found,
    decodedRegions,
  );

  // Build masked residual luminance buffer with already-decoded QR boxes whited out
  const maskedLum = new Uint8ClampedArray(luminances);
  for (const reg of decodedRegions) {
    whiteOutRegion(maskedLum, width, height, reg);
  }

  const residualBlobs = findResidualDarkBlobs(maskedLum, width, height);
  if (pass1.unconsumedCenters.length > 0 || residualBlobs.length > 0) {
    // Tier 2a: Re-run multi-finder on GlobalHistogramBinarizer + 3x3 smoothed HybridBinarizer
    const passGlobal = decodeFinderPass(
      maskedLum,
      width,
      height,
      true,
      reader,
      hints,
      found,
      decodedRegions,
    );
    for (const reg of passGlobal.newlyDecoded) {
      whiteOutRegion(maskedLum, width, height, reg);
    }

    const blurredMasked = boxBlurLuminance(maskedLum, width, height, 1);
    const passBlur = decodeFinderPass(
      blurredMasked,
      width,
      height,
      false,
      reader,
      hints,
      found,
      decodedRegions,
    );
    for (const reg of passBlur.newlyDecoded) {
      whiteOutRegion(maskedLum, width, height, reg);
    }

    // Tier 2b: Local search windows around any unpaired finder centers
    const remainingCenters = [...pass1.unconsumedCenters, ...passGlobal.unconsumedCenters];
    for (const c of remainingCenters) {
      if (isPointInsideRegions(c.x, c.y, decodedRegions)) continue;
      const radius = Math.max(80, Math.round(55 * c.moduleSize));
      const x0 = Math.max(0, Math.floor(c.x - radius));
      const y0 = Math.max(0, Math.floor(c.y - radius));
      const x1 = Math.min(width, Math.ceil(c.x + radius));
      const y1 = Math.min(height, Math.ceil(c.y + radius));
      const crop = extractCropWithWhiteBorder(maskedLum, width, x0, y0, x1 - x0, y1 - y0);
      const text = decodeSingleQrCrop(crop.data, crop.width, crop.height, reader, hints);
      if (text) {
        found.add(text);
        const reg: DecodedRegion = { cx: c.x, cy: c.y, x0, y0, x1, y1 };
        decodedRegions.push(reg);
        whiteOutRegion(maskedLum, width, height, reg);
      }
    }

    // Tier 2c: Connected-component residual dark-ink blobs (catches skewed/rotated/partial QRs)
    const remainingBlobs = findResidualDarkBlobs(maskedLum, width, height);
    for (const box of remainingBlobs) {
      const bw = box.x1 - box.x0;
      const bh = box.y1 - box.y0;
      const crop = extractCropWithWhiteBorder(maskedLum, width, box.x0, box.y0, bw, bh);
      const text = decodeSingleQrCrop(crop.data, crop.width, crop.height, reader, hints);
      if (text) {
        found.add(text);
        const reg: DecodedRegion = {
          cx: (box.x0 + box.x1) / 2,
          cy: (box.y0 + box.y1) / 2,
          x0: box.x0,
          y0: box.y0,
          x1: box.x1,
          y1: box.y1,
        };
        decodedRegions.push(reg);
        whiteOutRegion(maskedLum, width, height, reg);
      }
    }
  }

  // Final full-frame fallback if nothing decoded yet
  if (found.size === 0) {
    const fallback = decodeSingleQrCrop(luminances, width, height, reader, hints);
    if (fallback) found.add(fallback);
  }

  return Array.from(found);
}

export async function decodeCanvasMultiQr(canvas: HTMLCanvasElement): Promise<string[]> {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return [];
  const { width, height } = canvas;
  if (width === 0 || height === 0) return [];

  const initialValues: string[] = [];
  const initialRegions: DecodedRegion[] = [];

  if (typeof window !== "undefined" && "BarcodeDetector" in window) {
    try {
      const Detector = (window as unknown as { BarcodeDetector: BarcodeDetectorCtor })
        .BarcodeDetector;
      const detector = new Detector({ formats: ["qr_code"] });
      const detected = await detector.detect(canvas);
      for (const item of detected) {
        const val = item.rawValue?.trim();
        if (!val) continue;
        initialValues.push(val);
        const bb = item.boundingBox;
        if (
          bb &&
          typeof bb.x === "number" &&
          typeof bb.y === "number" &&
          typeof bb.width === "number" &&
          typeof bb.height === "number" &&
          bb.width > 8 &&
          bb.height > 8
        ) {
          const pad = Math.max(4, Math.round(Math.min(bb.width, bb.height) * 0.08));
          const x0 = Math.max(0, Math.floor(bb.x - pad));
          const y0 = Math.max(0, Math.floor(bb.y - pad));
          const x1 = Math.min(width, Math.ceil(bb.x + bb.width + pad));
          const y1 = Math.min(height, Math.ceil(bb.y + bb.height + pad));
          initialRegions.push({
            cx: (x0 + x1) / 2,
            cy: (y0 + y1) / 2,
            x0,
            y0,
            x1,
            y1,
          });
        }
      }
    } catch {
      // Native BarcodeDetector unavailable or failed for this canvas; continue with ZXing
    }
  }

  const rgba = ctx.getImageData(0, 0, width, height).data;
  const luminances = rgbaToLuminances(rgba, width, height);
  return decodeLuminancesMultiQr(luminances, width, height, initialRegions, initialValues);
}
