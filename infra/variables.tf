# TrueTrace / ProductEnsure — Terraform Variables (Phase 9.3 Blueprint)
# Zero-card production architecture:
#   - Cloudflare Free Plan (DNS + SSL + Free Custom WAF + 1 Free Rate-Limit rule; no card required)
#   - Backblaze B2 (Private S3-compatible bucket + 90-day lifecycle + CORS)
#   - External Managed PostgreSQL 15+ & Redis (Neon / Supabase / RDS + Redis Cloud / Upstash)

variable "environment" {
  type        = string
  description = "Deployment environment name (staging or prod)."
  default     = "prod"

  validation {
    condition     = contains(["staging", "prod"], var.environment)
    error_message = "environment must be either 'staging' or 'prod'."
  }
}

# --- Cloudflare Free Plan (DNS & Edge WAF) ---

variable "enable_cloudflare" {
  type        = bool
  description = "Set true to provision Cloudflare DNS records, WAF blocks, and rate limits."
  default     = true
}

variable "cloudflare_api_token" {
  type        = string
  description = "Cloudflare scoped API token (Zone:DNS:Edit, Zone:Firewall Services:Edit)."
  sensitive   = true
  default     = ""
}

variable "cloudflare_zone_id" {
  type        = string
  description = "Cloudflare Zone ID for root_domain."
  default     = ""
}

variable "root_domain" {
  type        = string
  description = "Apex domain managed in Cloudflare (e.g. productensure.com)."
  default     = "productensure.example"
}

variable "origin_target" {
  type        = string
  description = "Origin host CNAME target (e.g. your PaaS hostname) or IPv4 address for Nginx/reverse proxy."
  default     = "origin.example.com"
}

variable "verify_subdomain" {
  type        = string
  description = "Public customer QR verification origin subdomain (PRD two-origin isolation)."
  default     = "verify"
}

variable "app_subdomain" {
  type        = string
  description = "B2B portal & admin SPA origin subdomain."
  default     = "app"
}

variable "api_subdomain" {
  type        = string
  description = "B2B API origin subdomain."
  default     = "api"
}

# --- Backblaze B2 Private Object Storage (S3-compatible) ---

variable "enable_b2" {
  type        = bool
  description = "Set true to provision the Backblaze B2 private bucket, CORS, and lifecycle policy."
  default     = true
}

variable "b2_application_key_id" {
  type        = string
  description = "Backblaze B2 applicationKeyId with bucket management capabilities."
  sensitive   = true
  default     = ""
}

variable "b2_application_key" {
  type        = string
  description = "Backblaze B2 applicationKey."
  sensitive   = true
  default     = ""
}

variable "b2_bucket_name" {
  type        = string
  description = "Globally unique private bucket name for QR PDF label archives."
  default     = "productensure-pdfs"
}

variable "pdf_retention_days" {
  type        = number
  description = "Number of days before generated QR PDFs are hidden and purged (matches backend PDF_RETENTION_DAYS)."
  default     = 90

  validation {
    condition     = var.pdf_retention_days >= 1 && var.pdf_retention_days <= 3650
    error_message = "pdf_retention_days must be between 1 and 3650."
  }
}

# --- Managed PostgreSQL 15+ & Redis Connection Inputs ---

variable "database_app_url" {
  type        = string
  description = "Managed PostgreSQL runtime URL for pe_app (SELECT/INSERT/UPDATE least-privilege role)."
  sensitive   = true
  default     = ""
}

variable "database_migrator_url" {
  type        = string
  description = "Managed PostgreSQL migration/DDL URL for pe_migrator."
  sensitive   = true
  default     = ""
}

variable "redis_url" {
  type        = string
  description = "Managed Redis TLS URL (rediss://...) for cache, rate-limits, and Celery broker."
  sensitive   = true
  default     = ""
}
