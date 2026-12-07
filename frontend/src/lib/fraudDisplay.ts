import type { BadgeTone } from "../components/ui";
import type {
  AlertConfidence,
  AlertDisposition,
  AlertSeverity,
  AlertStatus,
  AlertType,
  PlatformRole,
  ReportStatus,
  ScanResult,
} from "./types";

export const ALERT_TYPE_LABELS: Record<AlertType, string> = {
  MULTI_DEVICE: "Multi-Device Cloning",
  IMPOSSIBLE_TRAVEL: "Impossible Travel",
  SCANNED_MISSING_UNIT: "Scanned Missing Unit",
  SCANNED_PRE_RETAIL_UNIT: "Scanned Pre-Retail Unit",
};

export const DISPOSITION_LABELS: Record<AlertDisposition, string> = {
  GENUINE_ISSUE: "Genuine Issue (Warning Kept)",
  FALSE_POSITIVE: "False Positive (Clear Warning)",
  ATTACK_MANUFACTURED: "Manufactured Attack (Block Devices & Clear)",
};

export const SEVERITY_TONES: Record<AlertSeverity, BadgeTone> = {
  HIGH: "bad",
  MEDIUM: "warn",
  LOW: "info",
};

export const CONFIDENCE_TONES: Record<AlertConfidence, BadgeTone> = {
  HIGH: "ok",
  MEDIUM: "info",
  LOW: "warn",
};

export const ALERT_STATUS_TONES: Record<AlertStatus, BadgeTone> = {
  DETECTED: "warn",
  INVESTIGATING: "info",
  RESOLVED: "ok",
};

export const REPORT_STATUS_TONES: Record<ReportStatus, BadgeTone> = {
  OPEN: "warn",
  RESOLVED: "ok",
};

export const SCAN_RESULT_TONES: Record<ScanResult, BadgeTone> = {
  VERIFIED: "ok",
  VERIFIED_WARNING: "warn",
  EXPIRED: "warn",
  REVOKED: "bad",
  INVALID: "bad",
};

export function canManageFraudRole(role: PlatformRole | undefined): boolean {
  return role === "SUPER_ADMIN" || role === "FRAUD_ANALYST";
}

export function shortHash(hash: string | null | undefined): string {
  if (!hash) return "—";
  if (hash.length <= 16) return hash;
  return `${hash.slice(0, 10)}…${hash.slice(-6)}`;
}
