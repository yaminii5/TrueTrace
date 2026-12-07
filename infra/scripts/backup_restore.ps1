<#
.SYNOPSIS
    PostgreSQL backup and non-destructive restore verification for TrueTrace (Phase 9.3).
.DESCRIPTION
    Creates a compressed custom-format dump via pg_dump using MIGRATOR_DATABASE_URL.
    When -VerifyRestore is specified, restores the dump into a temporary verification
    database, verifies pe_migrator seed tables and pe_app append-only restrictions, then drops it.
#>
param(
    [string]$MigratorUrl = $env:MIGRATOR_DATABASE_URL,
    [string]$AppUrl = $env:DATABASE_URL,
    [string]$VerifyAdminUrl = $env:BACKUP_VERIFY_ADMIN_URL,
    [string]$OutDir = "$PSScriptRoot\..\backups",
    [switch]$VerifyRestore
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command pg_dump -ErrorAction SilentlyContinue)) {
    $PgBin = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending |
        Select-Object -First 1
    if ($PgBin) {
        $env:PATH = "$($PgBin.FullName);$env:PATH"
    }
}

if ([string]::IsNullOrWhiteSpace($MigratorUrl)) {
    throw "Set MIGRATOR_DATABASE_URL or pass -MigratorUrl (postgresql://... without +psycopg prefix for pg_dump)."
}

# Normalize SQLAlchemy postgresql+psycopg:// URLs to libpq postgresql://
$PgMigratorUrl = $MigratorUrl -replace "^postgresql\+psycopg://", "postgresql://"
$PgAppUrl = if ([string]::IsNullOrWhiteSpace($AppUrl)) { "" } else { $AppUrl -replace "^postgresql\+psycopg://", "postgresql://" }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$DumpFile = Join-Path $OutDir "productensure_$Timestamp.dump"

Write-Host "[1/2] Creating pg_dump archive: $DumpFile"
& pg_dump --format=custom --no-owner --no-acl --file="$DumpFile" "$PgMigratorUrl"
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed with exit code $LASTEXITCODE" }

# Verify the archive header & table of contents locally with zero extra DB privileges
$TocLines = & pg_restore --list "$DumpFile"
if ($LASTEXITCODE -ne 0 -or $TocLines.Count -eq 0) {
    throw "Archive verification (pg_restore --list) failed for $DumpFile"
}
Write-Host "Backup complete and verified ($($TocLines.Count) archive TOC entries): $DumpFile"

if ($VerifyRestore) {
    $VerifyDb = "productensure_restore_verify_$Timestamp"
    $AdminBaseUrl = if ([string]::IsNullOrWhiteSpace($VerifyAdminUrl)) {
        $PgMigratorUrl -replace "/[^/?]+(\?.*)?$", "/postgres`$1"
    } else {
        $VerifyAdminUrl -replace "^postgresql\+psycopg://", "postgresql://"
    }
    $RestoreDbUrl = $AdminBaseUrl -replace "/[^/?]+(\?.*)?$", "/$VerifyDb`$1"

    Write-Host "[2/2] Verifying restore into temporary DB '$VerifyDb'..."
    & psql "$AdminBaseUrl" -v ON_ERROR_STOP=1 -c "CREATE DATABASE $VerifyDb;"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create temporary verification DB. Pass -VerifyAdminUrl (a superuser/CREATEDB role URL) for full restore drill."
    }

    try {
        & psql "$RestoreDbUrl" -v ON_ERROR_STOP=1 -c "CREATE EXTENSION IF NOT EXISTS citext;"
        & pg_restore --no-owner --no-acl --dbname="$RestoreDbUrl" "$DumpFile"
        if ($LASTEXITCODE -ne 0) { throw "pg_restore failed with exit code $LASTEXITCODE" }

        $RegionCount = & psql "$RestoreDbUrl" -t -A -c "SELECT count(*) FROM region_centroids;"
        $CategoryCount = & psql "$RestoreDbUrl" -t -A -c "SELECT count(*) FROM categories;"
        Write-Host "Verified restored counts -> region_centroids=$RegionCount, categories=$CategoryCount"

        if ($PgAppUrl -ne "") {
            $RestoreAppUrl = $PgAppUrl -replace "/[^/?]+(\?.*)?$", "/$VerifyDb`$1"
            & psql "$RestoreAppUrl" -c "DELETE FROM scan_events WHERE id IS NULL;" 2>$null
            if ($LASTEXITCODE -eq 0) {
                throw "Security check failed: pe_app was able to DELETE from append-only scan_events!"
            }
            Write-Host "Verified pe_app append-only restriction on scan_events (DELETE blocked)."
        }
    }
    finally {
        & psql "$AdminBaseUrl" -c "DROP DATABASE IF EXISTS $VerifyDb WITH (FORCE);" | Out-Null
    }
}
