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
  reason: string | null;
  created_at: string;
}
