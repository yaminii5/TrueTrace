# TrueTrace / ProductEnsure — Phase 9.3 Infrastructure-as-Code Blueprint
#
# Ready-to-use Terraform configuration tailored to a zero-card production stack:
#   1. Cloudflare Free Plan (no card needed):
#        - Proxied HTTPS DNS records for verify.*, app.*, api.* (two-origin isolation)
#        - Custom WAF rule blocking public access to internal /metrics & /readyz endpoints
#        - Free-tier edge rate-limit rule on auth/OTP/fraud-report endpoints (never blocks /v/*)
#   2. Backblaze B2 (S3-compatible private bucket, 10 GB free):
#        - Private bucket (allPrivate; access strictly via short-TTL S3v4 presigned URLs)
#        - Lifecycle auto-purge matching PDF_RETENTION_DAYS (default 90 days)
#        - Strict CORS scoped exclusively to the B2B portal origin (https://app.<root_domain>)
#   3. Managed PostgreSQL 15+ & Redis wiring outputs for backend environment injection.
#
# Optional Cloudflare R2 alternative (requires card on Cloudflare even for 10 GB free tier):
#   Replace b2_bucket below with cloudflare_r2_bucket if migrating from Backblaze B2 to R2 later.

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 4.40"
    }
    b2 = {
      source  = "Backblaze/b2"
      version = "~> 0.10"
    }
  }
}

provider "cloudflare" {
  api_token = var.cloudflare_api_token != "" ? var.cloudflare_api_token : null
}

provider "b2" {
  application_key_id = var.b2_application_key_id != "" ? var.b2_application_key_id : null
  application_key    = var.b2_application_key != "" ? var.b2_application_key : null
}

locals {
  origin_record_type = can(regex("^\\d+\\.\\d+\\.\\d+\\.\\d+$", var.origin_target)) ? "A" : "CNAME"

  subdomains = toset([
    var.verify_subdomain,
    var.app_subdomain,
    var.api_subdomain,
  ])

  app_origin    = "https://${var.app_subdomain}.${var.root_domain}"
  verify_origin = "https://${var.verify_subdomain}.${var.root_domain}"
  api_origin    = "https://${var.api_subdomain}.${var.root_domain}"
}

# ------------------------------------------------------------------------------
# 1. Cloudflare DNS — Two-Origin Isolation (verify.* vs app.* / api.*)
# ------------------------------------------------------------------------------

resource "cloudflare_record" "origins" {
  for_each = var.enable_cloudflare ? local.subdomains : toset([])

  zone_id = var.cloudflare_zone_id
  name    = each.value
  content = var.origin_target
  type    = local.origin_record_type
  proxied = true
  ttl     = 1 # Automatic TTL when Cloudflare proxy is enabled
  comment = "TrueTrace ${var.environment} ${each.value} origin"
}

# Enforce Full (Strict) TLS and HTTPS redirect at Cloudflare edge
resource "cloudflare_zone_settings_override" "security_baseline" {
  count   = var.enable_cloudflare ? 1 : 0
  zone_id = var.cloudflare_zone_id

  settings {
    ssl                      = "strict"
    always_use_https         = "on"
    min_tls_version          = "1.2"
    automatic_https_rewrites = "on"
  }
}

# ------------------------------------------------------------------------------
# 2. Cloudflare Free WAF — Block External Probes to Internal Endpoints
# ------------------------------------------------------------------------------

resource "cloudflare_ruleset" "internal_endpoint_waf" {
  count       = var.enable_cloudflare ? 1 : 0
  zone_id     = var.cloudflare_zone_id
  name        = "TrueTrace Internal Endpoint Guard (${var.environment})"
  description = "Block external access to Prometheus /metrics and infrastructure /readyz."
  kind        = "zone"
  phase       = "http_request_firewall_custom"

  rules {
    description = "Block external access to /metrics and /readyz (PRD §12 / API §15)"
    expression  = "(http.request.uri.path in {\"/metrics\" \"/readyz\" \"/docs\" \"/redoc\" \"/openapi.json\"})"
    action      = "block"
    enabled     = true
  }
}

# ------------------------------------------------------------------------------
# 3. Cloudflare Free Rate Limit — Auth & OTP Protection Only
#    PRD §12 rule: NEVER return 429 on /v/* customer verification under CGNAT.
#    Cloudflare Free plan allows 1 edge rate-limiting rule (period = 10s).
# ------------------------------------------------------------------------------

resource "cloudflare_ruleset" "auth_edge_ratelimit" {
  count       = var.enable_cloudflare ? 1 : 0
  zone_id     = var.cloudflare_zone_id
  name        = "TrueTrace Edge Auth Rate Limit (${var.environment})"
  description = "Edge burst guard on B2B auth and public OTP fraud-report endpoints (never /v/*)."
  kind        = "zone"
  phase       = "http_ratelimit"

  rules {
    description = "Throttle auth login/OTP bursts at edge without blocking public /v/* verification"
    expression  = "(starts_with(http.request.uri.path, \"/api/v1/auth/\") or starts_with(http.request.uri.path, \"/api/v1/fraud-reports/\")) and (http.request.method eq \"POST\")"
    action      = "block"
    enabled     = true

    ratelimit {
      characteristics     = ["ip.src", "cf.colo.id"]
      period              = 10
      requests_per_period = 20
      mitigation_timeout  = 60
    }
  }
}

# ------------------------------------------------------------------------------
# 4. Backblaze B2 Private Bucket — QR PDF Storage + 90-Day Lifecycle + CORS
# ------------------------------------------------------------------------------

resource "b2_bucket" "qr_pdfs" {
  count = var.enable_b2 ? 1 : 0

  bucket_name = var.b2_bucket_name
  bucket_type = "allPrivate"

  # Auto-hide after pdf_retention_days (90d), then delete 1 day later
  lifecycle_rules {
    file_name_prefix             = "qr-jobs/"
    days_from_uploading_to_hiding  = var.pdf_retention_days
    days_from_hiding_to_deleting = 1
  }

  # Allow browser downloads via backend-issued presigned S3v4 URLs from app origin only
  cors_rules {
    cors_rule_name     = "truetrace-portal-pdf-downloads"
    allowed_origins    = [local.app_origin]
    allowed_operations = ["s3_get", "s3_head"]
    allowed_headers    = ["*"]
    expose_headers     = ["ETag", "Content-Disposition", "Content-Length"]
    max_age_seconds    = 3600
  }
}

# ------------------------------------------------------------------------------
# 5. Outputs (for CI / Deployment Secret Wiring)
# ------------------------------------------------------------------------------

output "public_origins" {
  description = "Configured two-origin public URLs matching PRD architecture."
  value = {
    verify_origin = local.verify_origin
    app_origin    = local.app_origin
    api_origin    = local.api_origin
  }
}

output "b2_bucket_info" {
  description = "Provisioned Backblaze B2 private bucket metadata."
  value = var.enable_b2 ? {
    bucket_id   = b2_bucket.qr_pdfs[0].bucket_id
    bucket_name = b2_bucket.qr_pdfs[0].bucket_name
    bucket_type = b2_bucket.qr_pdfs[0].bucket_type
  } : null
}

output "managed_datastores_configured" {
  description = "Boolean status showing whether external Postgres and Redis URLs were supplied."
  value = {
    has_app_db_url      = var.database_app_url != ""
    has_migrator_db_url = var.database_migrator_url != ""
    has_redis_url       = var.redis_url != ""
  }
}
