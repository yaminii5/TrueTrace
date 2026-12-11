import type { CompanyType } from "./format";

export type PlatformRole = "SUPER_ADMIN" | "PLATFORM_OPS" | "FRAUD_ANALYST" | "SUPPORT" | "NONE";
export type CompanyRole = "COMPANY_ADMIN" | "MANAGER" | "STAFF";
export type CompanyStatus = "ACTIVE" | "SUSPENDED";
export type UserStatus = "INVITED" | "ACTIVE" | "SUSPENDED";
export type PartnerLinkStatus = "PENDING_APPROVAL" | "ACTIVE" | "SUSPENDED" | "REJECTED";

export interface PageResponse<T> {
  items: T[];
  next_cursor: string | null;
}

export interface UserSummary {
  id: string;
  email: string | null;
  phone: string | null;
  platform_role: PlatformRole;
}

export interface MembershipItem {
  company_id: string;
  company_name: string;
  company_type: CompanyType;
  role: CompanyRole;
}

export type SessionPayload =
  | {
      type: "TOKENS";
      access_token: string;
      expires_in: number;
    }
  | {
      type: "SELECT_COMPANY";
      login_ticket: string;
      ticket_expires_in: number;
    };

export interface LoginResponse {
  user: UserSummary;
  memberships: MembershipItem[];
  session: SessionPayload;
}

export interface OtpRequestResponse {
  otp_request_id: string;
  expires_in: number;
  resend_after: number;
  dev_otp?: string | null;
}

export interface AccessTokenResponse {
  access_token: string;
  expires_in: number;
}

export interface ActiveCompanySummary {
  id: string;
  name: string;
  type: CompanyType;
  status: CompanyStatus;
  role: CompanyRole;
}

export interface MeResponse {
  user: UserSummary;
  active_company: ActiveCompanySummary | null;
  memberships?: MembershipItem[];
}

export interface MemberItem {
  user_id: string;
  email: string | null;
  phone: string | null;
  role: CompanyRole;
  status: UserStatus;
  created_at: string;
}

export interface PartnerSummary {
  id: string;
  name: string;
  type: CompanyType;
  city: string | null;
  state: string | null;
  country?: string | null;
  status: CompanyStatus;
}

export interface PartnerLinkItem {
  id: string;
  brand_company_id: string;
  partner: PartnerSummary;
  status: PartnerLinkStatus;
  invited_by_company_id: string | null;
  approved_at: string | null;
  suspended_at: string | null;
  created_at: string;
  dev_invite_url?: string | null;
}

export interface AuthorizedBrandItem {
  brand_company_id: string;
  brand_name: string;
}

export interface PartnerInviteResponse {
  id: string;
  invite_url: string;
  target_type: CompanyType;
  max_uses: number;
  expires_at: string;
}

export interface OnboardingRetailerResponse {
  company_id: string;
  brand_company_id: string;
  link_status: PartnerLinkStatus;
  session: SessionPayload;
}

export interface AdminCompanyItem {
  id: string;
  name: string;
  type: CompanyType;
  gstin: string | null;
  primary_category_id: string | null;
  city: string | null;
  state: string | null;
  country?: string | null;
  status: CompanyStatus;
  created_at: string;
  updated_at: string;
  dev_invite_url?: string | null;
}

export interface AdminStaffItem {
  id: string;
  email: string | null;
  phone: string | null;
  platform_role: PlatformRole;
  status: UserStatus;
  created_at: string;
  dev_invite_url?: string | null;
}

export interface AuditLogItem {
  id: string;
  actor_user_id: string | null;
  actor_type: string;
  company_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  previous_value: dictLike | null;
  new_value: dictLike | null;
  reason: string | null;
  created_at: string;
}

type dictLike = Record<string, unknown> | unknown[];

export type UnitStatus =
  | "MANUFACTURED"
  | "IN_TRANSIT"
  | "IN_CUSTODY"
  | "AT_RETAILER"
  | "SOLD"
  | "MISSING"
  | "REVOKED";

export type UnitAction =
  | "GENERATE"
  | "DISPATCH"
  | "CANCEL_DISPATCH"
  | "ACCEPT"
  | "MARK_MISSING"
  | "RESOLVE_FOUND"
  | "RESOLVE_LOST"
  | "SELL"
  | "REVOKE";

export type ActorType = "USER" | "ADMIN" | "SYSTEM";

export interface CategoryItem {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProductItem {
  id: string;
  category_id: string;
  category_name: string;
  sku: string;
  name: string;
  pack_size: string | null;
  mrp: string;
  description: string | null;
  consumer_helpline: string | null;
  created_at: string;
  updated_at: string;
}

export interface BatchItem {
  id: string;
  product_id: string;
  batch_number: string;
  mfg_date: string;
  exp_date: string;
  total_units: number;
  generated_units: number;
  revoked_at: string | null;
  revoked_reason: string | null;
  created_at: string;
}

export interface UnitItem {
  id: string;
  batch_id: string;
  product_id: string;
  status: UnitStatus;
  effective_status: UnitStatus;
  expired: boolean;
  current_holder_id: string;
  current_shipment_id: string | null;
  key_version: number;
  created_at: string;
}

export interface UnitStatusEventItem {
  id: string;
  previous_status: UnitStatus | null;
  new_status: UnitStatus;
  action: UnitAction;
  actor_type: ActorType;
  actor_user_id: string | null;
  company_id: string;
  shipment_id: string | null;
  sale_id: string | null;
  reason: string | null;
  created_at: string;
}

export interface UnitDetailItem extends UnitItem {
  history: UnitStatusEventItem[];
}

export type QrJobStatus = "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED";
export type LabelFormat = "A4_4x10" | "THERMAL_50x25" | "THERMAL_38x25" | "CUSTOM";

export interface CustomLabelConfig {
  page_width_mm: number;
  page_height_mm: number;
  label_width_mm: number;
  label_height_mm: number;
  columns: number;
  rows: number;
  margin_mm: number;
}

export interface CreateQrJobResponse {
  job_id: string;
  status: QrJobStatus;
  requested_units: number;
  label_format: LabelFormat;
}

export interface QrJobItem {
  job_id: string;
  batch_id: string;
  status: QrJobStatus;
  label_format: LabelFormat;
  progress: number;
  requested_units: number;
  failure_reason: string | null;
  created_at: string;
  completed_at: string | null;
  pdf_available: boolean;
  pdf_expires_at: string | null;
}

export type ShipmentStatus =
  | "DISPATCHED"
  | "RECEIVED"
  | "RECEIVED_WITH_DISCREPANCY"
  | "CANCELLED";
export type ShipmentItemStatus = "PENDING" | "ACCEPTED" | "MISSING";
export type MissingResolution = "FOUND" | "LOST";
export type RejectionReason =
  | "INVALID_CODE"
  | "ALREADY_IN_SHIPMENT"
  | "WRONG_STATUS"
  | "FOREIGN_UNIT"
  | "ALREADY_HELD";
export type InventoryStatus = "ACTIVE" | "INACTIVE";

export interface InTransitLeg {
  from_tier: string;
  to_tier: string;
  quantity: number;
}

export interface StageBatchProgress {
  stage: string;
  batch_id: string;
  batch_number: string;
  dispatched_units: number;
  total_units: number;
}

export interface Stock360Response {
  brand_company_id: string;
  total_units: number;
  manufactured: number;
  in_transit: number;
  at_distributor: number;
  at_supplier: number;
  at_dealer: number;
  at_retailer: number;
  sold: number;
  missing: number;
  revoked: number;
  in_transit_legs?: InTransitLeg[];
  stage_batches?: StageBatchProgress[];
}

export interface CustodyBatchOption {
  batch_id: string;
  batch_number: string;
}

export interface CustodyTrackResponse {
  company_id: string;
  company_type: CompanyType;
  manufacturer: number;
  distributor: number;
  supplier: number;
  dealer: number;
  retailer: number;
  customer: number;
  in_transit: number;
  total_units: number;
  selected_batch_id?: string | null;
  batches?: CustodyBatchOption[];
  in_transit_legs?: InTransitLeg[];
  stage_batches?: StageBatchProgress[];
}

export interface ShipmentParty {
  id: string;
  name: string;
  type: CompanyType;
}

export interface ShipmentRecord {
  id: string;
  brand: ShipmentParty;
  sender: ShipmentParty;
  receiver: ShipmentParty;
  status: ShipmentStatus;
  expected_qty: number;
  accepted_qty: number;
  missing_qty: number;
  dispatched_at: string;
  dispatched_by: string;
  accepted_at: string | null;
  accepted_by: string | null;
  cancelled_at: string | null;
  created_at: string;
}

export interface ShipmentItemRow {
  qr_unit_id: string;
  status: ShipmentItemStatus;
  resolution?: MissingResolution | null;
  resolved_at?: string | null;
  resolved_by?: string | null;
}

export interface ShipmentDetailRecord extends ShipmentRecord {
  items: ShipmentItemRow[];
}

export interface AcceptShipmentResponse {
  shipment: ShipmentRecord;
  summary: {
    accepted: number;
    missing: number;
    rejected: number;
  };
  items: Array<{ qr_unit_id: string; status: ShipmentItemStatus }>;
  rejected: Array<{ index: number; reason: RejectionReason }>;
}

export interface ResolveMissingResponse {
  qr_unit_id: string;
  resolution: MissingResolution;
  unit_status: UnitStatus;
}

export interface ShipmentRejectionItem {
  id: string;
  reason: RejectionReason;
  scanned_by: string;
  qr_unit_id: string | null;
  created_at: string;
}

export interface InventoryItem {
  id: string;
  qr_unit_id: string;
  brand: { id: string; name: string };
  batch: { id: string; batch_number: string; exp_date: string };
  product: { id: string; name: string; sku: string; pack_size: string | null };
  status: InventoryStatus;
  created_at: string;
}

export interface InventorySummaryItem {
  brand_id: string;
  brand_name: string;
  batch_id: string;
  batch_number: string;
  product_id: string;
  product_sku: string;
  product_name: string;
  pack_size: string | null;
  exp_date: string;
  available_qty: number;
  reserved_qty: number;
  total_qty: number;
}

export interface SaleRecord {
  id: string;
  qr_unit_id: string;
  sold_by: string;
  sold_by_email: string | null;
  sold_at: string;
  brand: { id: string; name: string };
  batch: { id: string; batch_number: string; exp_date: string };
  product: {
    id: string;
    name: string;
    sku: string;
    pack_size: string | null;
    mrp: string;
  };
}

export type AlertType =
  | "MULTI_DEVICE"
  | "IMPOSSIBLE_TRAVEL"
  | "SCANNED_MISSING_UNIT"
  | "SCANNED_PRE_RETAIL_UNIT";

export type AlertSeverity = "LOW" | "MEDIUM" | "HIGH";
export type AlertConfidence = "LOW" | "MEDIUM" | "HIGH";
export type AlertStatus = "DETECTED" | "INVESTIGATING" | "RESOLVED";
export type AlertDisposition = "GENUINE_ISSUE" | "FALSE_POSITIVE" | "ATTACK_MANUFACTURED";
export type ReportStatus = "OPEN" | "RESOLVED";
export type ScanResult =
  | "VERIFIED"
  | "VERIFIED_WARNING"
  | "EXPIRED"
  | "REVOKED"
  | "INVALID";

export interface BrandAlertItem {
  id: string;
  alert_type: AlertType;
  severity: AlertSeverity;
  confidence: AlertConfidence;
  status: AlertStatus;
  qr_unit_id: string | null;
  shipment_id: string | null;
  detected_at: string;
  resolved_at: string | null;
}

export interface BrandScanEventItem {
  created_at: string;
  scan_result: ScanResult;
  counted: boolean;
  region_code: string | null;
}

export interface AdminAlertItem {
  id: string;
  company_id: string;
  company_name: string;
  qr_unit_id: string | null;
  shipment_id: string | null;
  alert_type: AlertType;
  severity: AlertSeverity;
  confidence: AlertConfidence;
  reason: string;
  status: AlertStatus;
  disposition: AlertDisposition | null;
  assigned_to: string | null;
  resolution_reason: string | null;
  detected_at: string;
  resolved_at: string | null;
  updated_at: string;
}

export interface AdminAlertScanItem {
  id: string;
  qr_unit_id: string | null;
  source: "WEB_BEACON" | "IN_APP";
  scan_result: ScanResult;
  device_id_hash: string | null;
  ip_prefix_hash: string;
  region_code: string | null;
  location_source: "IP" | null;
  counted: boolean;
  exclusion_reason: string | null;
  is_blocked: boolean;
  created_at: string;
}

export interface DeviceBlocklistItem {
  device_id_hash: string;
  reason: string;
  alert_id: string;
  created_by: string;
  created_at: string;
}

export interface AdminFraudReportItem {
  id: string;
  qr_unit_id: string | null;
  reported_code_present: boolean;
  description: string;
  status: ReportStatus;
  created_at: string;
  updated_at: string;
}
