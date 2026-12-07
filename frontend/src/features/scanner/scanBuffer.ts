import { createIdempotencyKey } from "../../lib/api";

export interface AcceptScanDraft {
  codes: string[];
  idempotencyKey: string;
}

function draftKey(shipmentId: string): string {
  return `pe_accept_draft_${shipmentId}`;
}

export function loadAcceptDraft(shipmentId: string): AcceptScanDraft {
  try {
    const raw = window.sessionStorage.getItem(draftKey(shipmentId));
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<AcceptScanDraft>;
      if (Array.isArray(parsed.codes) && typeof parsed.idempotencyKey === "string") {
        return {
          codes: parsed.codes.filter((c): c is string => typeof c === "string" && c.trim().length > 0),
          idempotencyKey: parsed.idempotencyKey,
        };
      }
    }
  } catch {
    // Ignore storage unavailability
  }
  return { codes: [], idempotencyKey: createIdempotencyKey() };
}

export function saveAcceptDraft(shipmentId: string, draft: AcceptScanDraft): void {
  try {
    window.sessionStorage.setItem(draftKey(shipmentId), JSON.stringify(draft));
  } catch {
    // Ignore storage unavailability
  }
}

export function rotateDraftIdempotencyKey(shipmentId: string, codes: string[]): AcceptScanDraft {
  const next: AcceptScanDraft = { codes, idempotencyKey: createIdempotencyKey() };
  saveAcceptDraft(shipmentId, next);
  return next;
}

export function clearAcceptDraft(shipmentId: string): void {
  try {
    window.sessionStorage.removeItem(draftKey(shipmentId));
  } catch {
    // Ignore storage unavailability
  }
}
