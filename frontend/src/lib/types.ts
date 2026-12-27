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

export interface SalesCapabilities {
  sell_to_distributors: boolean;
  sell_to_suppliers: boolean;
  sell_to_dealers: boolean;
  sell_to_retailers: boolean;
  sell_to_consumers: boolean;
}

export interface TierToggleItem {
  tier: CompanyType;
  enabled: boolean;
  locked: boolean;
}

export interface EnabledTiersResponse {
  manufacturer_id: string;
  enabled_tiers: CompanyType[];
  tiers: TierToggleItem[];
}

export interface ActiveCompanySummary {
  id: string;
  name: string;
  type: CompanyType;
  status: CompanyStatus;
  role: CompanyRole;
  sales_capabilities?: SalesCapabilities | null;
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

export interface AdminCompanyBrandSummary {
  link_id: string;
  brand_company_id: string;
  brand_name: string;
  status: PartnerLinkStatus;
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
  member_count?: number;
  partner_link_count?: number;
  linked_brands?: AdminCompanyBrandSummary[];
}

export interface AdminCompanyDetail extends AdminCompanyItem {
  member_count: number;
  partner_link_count: number;
}

export interface AdminCompanyPartnerLinkItem {
  link_id: string;
  brand_company_id: string;
  brand_name: string;
  partner_company_id: string;
  partner_name: string;
  partner_type: CompanyType;
  partner_city: string | null;
  partner_state: string | null;
  partner_country?: string | null;
  partner_status: CompanyStatus;
  invited_by_company_id: string | null;
  invited_by_company_name: string | null;
  status: PartnerLinkStatus;
  approved_at: string | null;
  suspended_at: string | null;
  suspension_reason: string | null;
  rejected_at: string | null;
  rejection_reason: string | null;
  created_at: string;
}

export interface AdminCompanyMemberItem {
  user_id: string;
  email: string | null;
  phone: string | null;
  role: CompanyRole;
  status: UserStatus;
  created_at: string;
}

export interface AdminStaffAssigneeItem {
  id: string;
  email: string | null;
  platform_role: PlatformRole;
}

export interface AdminUnitDetailItem extends UnitDetailItem {
  brand_company_id: string;
  brand_name: string;
  current_holder_name: string;
  product_name: string;
  product_sku: string;
  batch_number: string;
}

export interface AdminOverviewResponse {
  companies: {
    total: number;
    active: number;
    suspended: number;
    by_tier: Record<string, number>;
  };
  partner_links: {
    active: number;
    pending_approval: number;
    suspended: number;
    rejected: number;
  };
  fraud_alerts: {
    detected: number;
    investigating: number;
    open_high_severity: number;
    resolved: number;
  };
  fraud_reports: {
    open: number;
    resolved: number;
  };
  blocked_devices: number;
}

export type SupportInviteStatus = "ACTIVE" | "EXPIRED" | "EXHAUSTED" | "REVOKED";
export type SupportEscalateTarget = "FRAUD_ANALYST" | "PLATFORM_OPS";
export type SupportEscalateEntityType = "fraud_report" | "fraud_alert" | "company" | "qr_unit";

export interface SupportSummaryResponse {
  active_partner_invites: number;
  expired_partner_invites: number;
  invited_members: number;
  open_escalations: number;
}

export interface SupportPartnerInviteItem {
  id: string;
  brand_company_id: string;
  brand_name: string;
  inviter_company_id: string;
  inviter_name: string;
  target_type: CompanyType;
  invited_email: string | null;
  invited_phone: string | null;
  max_uses: number;
  used_count: number;
  expires_at: string;
  revoked_at: string | null;
  created_at: string;
  invite_status: SupportInviteStatus;
}

export interface SupportMemberInviteItem {
  user_id: string;
  company_id: string;
  company_name: string;
  company_type: CompanyType;
  role: CompanyRole;
  email: string | null;
  phone: string | null;
  created_at: string;
}

export interface SupportInvitesResponse {
  partner_invites: SupportPartnerInviteItem[];
  member_invites: SupportMemberInviteItem[];
}

export interface SupportResendPartnerInviteResponse {
  id: string;
  brand_company_id: string;
  brand_name: string;
  target_type: CompanyType;
  expires_at: string;
  dev_invite_url?: string | null;
}

export interface SupportResendMemberInviteResponse {
  user_id: string;
  company_id: string;
  email: string;
  dev_invite_url?: string | null;
}

export interface SupportEscalationItem {
  id: string;
  target_team: SupportEscalateTarget;
  entity_type: SupportEscalateEntityType;
  entity_id: string;
  company_id: string | null;
  company_name: string | null;
  summary: string;
  reason: string | null;
  actor_email: string | null;
  live_status: "QUEUED" | "IN_REVIEW" | "RESOLVED";
  assigned_to_email?: string | null;
  created_at: string;
}

export interface OpsSummaryResponse {
  active_categories: number;
  inactive_categories: number;
  missing_shipment_items: number;
  ops_escalations: number;
  rejected_partner_links: number;
  pending_partner_links: number;
  suspended_companies: number;
}

export interface OpsSuspendedCompanyItem {
  id: string;
  name: string;
  type: CompanyType;
  gstin: string | null;
  city: string | null;
  state: string | null;
  country?: string | null;
  updated_at: string;
  suspension_reason?: string | null;
}

export interface OpsMissingShipmentItem {
  shipment_id: string;
  qr_unit_id: string;
  brand_company_id: string;
  brand_name: string;
  sender_company_id: string;
  sender_name: string;
  receiver_company_id: string;
  receiver_name: string;
  dispatched_at: string;
}

export interface OpsActionQueueResponse {
  rejected_links: AdminCompanyPartnerLinkItem[];
  suspended_companies: OpsSuspendedCompanyItem[];
  missing_items: OpsMissingShipmentItem[];
  ops_escalations: SupportEscalationItem[];
}

export interface FraudSummaryResponse {
  by_alert_type: Record<string, number>;
  open_critical: number;
  open_high: number;
  investigating: number;
  fraud_escalations: number;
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
  actor_email?: string | null;
  actor_type: string;
  company_id: string | null;
  company_name?: string | null;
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
  actor_email?: string | null;
  company_id: string;
  company_name?: string | null;
  company_type?: CompanyType | null;
  shipment_id: string | null;
  sale_id: string | null;
  reason: string | null;
  created_at: string;
}

export interface UnitDetailItem extends UnitItem {
  current_holder_name?: string | null;
  history: UnitStatusEventItem[];
}

export type QrJobStatus = "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED";
export type LabelFormat = "A4_4x10" | "THERMAL_50x25" | "THERMAL_38x25" | "CUSTOM";
export type EmbeddingProfile = "A0" | "A1" | "A2";
export type PrinterProfileId =
  | "LASER_600DPI_20MM"
  | "PRESS_1200DPI_20MM"
  | "EXPERIMENTAL_300DPI_20MM";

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
  embedding_profile?: EmbeddingProfile;
  printer_profile_id?: string | null;
}

export interface QrJobItem {
  job_id: string;
  batch_id: string;
  status: QrJobStatus;
  label_format: LabelFormat;
  embedding_profile?: EmbeddingProfile;
  printer_profile_id?: string | null;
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

export type PackageType = "INNER_BOX" | "MASTER_CARTON" | "PALLET" | "CONTAINER";
export type PackageStatus =
  | "PACKED"
  | "IN_TRANSIT"
  | "IN_CUSTODY"
  | "AT_RETAILER"
  | "UNPACKED"
  | "REVOKED";

export interface PackageItem {
  id: string;
  company_id: string;
  package_type: PackageType;
  parent_package_id: string | null;
  parent_package_code?: string | null;
  product_id: string | null;
  product_name?: string | null;
  batch_id: string | null;
  batch_number?: string | null;
  exp_date?: string | null;
  package_code: string;
  status: PackageStatus;
  current_holder_id: string;
  unit_count: number;
  children_count: number;
  created_at: string;
  unpacked_at?: string | null;
  qr_url?: string | null;
}

export interface PackBatchResponse {
  packed_units: number;
  inner_boxes: PackageItem[];
  master_cartons: PackageItem[];
}

export interface PackageDetailItem extends PackageItem {
  children: PackageItem[];
  unit_ids: string[];
}

export interface DispatchContainerResponse {
  container: PackageItem;
  shipments: ShipmentRecord[];
}

export interface PackageScanAcceptResponse {
  package_id: string;
  package_code: string;
  package_type: PackageType;
  accepted_units: number;
  accepted_shipments: string[];
  skipped_other_receiver_units: number;
}

export interface PackagingSummary {
  inner_boxes: number;
  master_cartons: number;
  pallets: number;
  containers: number;
  loose_units: number;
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
  packaging_summary?: PackagingSummary;
  enabled_tiers?: CompanyType[] | null;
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
  enabled_tiers?: CompanyType[] | null;
  visible_stages?: string[] | null;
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
  | "SCANNED_PRE_RETAIL_UNIT"
  | "UNEXPECTED_UNIT_IN_DELIVERY";

export type AlertSeverity = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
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
  assigned_to_email?: string | null;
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
  brand_name?: string | null;
  created_by: string;
  created_by_email?: string | null;
  created_at: string;
}

export interface AdminFraudReportItem {
  id: string;
  qr_unit_id: string | null;
  brand_company_id?: string | null;
  brand_name?: string | null;
  reported_code_present: boolean;
  description: string;
  status: ReportStatus;
  created_at: string;
  updated_at: string;
}
