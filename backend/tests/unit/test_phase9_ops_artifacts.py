"""Unit checks for Phase 9.3 ops artifacts (Prometheus rules & prod bootstrap guards)."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from scripts.seed import bootstrap_prod_super_admin

from productensure.core.config import BACKEND_DIR, Settings
from productensure.core.errors import AppError

REPO_ROOT = BACKEND_DIR.parent


def test_prometheus_alert_rules_and_scrape_config_valid() -> None:
    alerts_path = REPO_ROOT / "infra" / "prometheus" / "alerts.yml"
    prom_path = REPO_ROOT / "infra" / "prometheus" / "prometheus.yml"

    alerts_doc = yaml.safe_load(alerts_path.read_text(encoding="utf-8"))
    prom_doc = yaml.safe_load(prom_path.read_text(encoding="utf-8"))

    assert prom_doc["scrape_configs"][0]["metrics_path"] == "/metrics"
    assert "alerts.yml" in prom_doc["rule_files"]

    groups = alerts_doc["groups"]
    all_rules = [rule for g in groups for rule in g["rules"]]
    by_name = {rule["alert"]: rule for rule in all_rules}

    assert (
        "productensure_verify_invalid_alarm_total"
        in by_name["ProductEnsureInvalidQrBurst"]["expr"]
    )
    assert (
        "productensure_verify_beacon_replay_alarm_total"
        in by_name["ProductEnsureBeaconReplayBurst"]["expr"]
    )
    assert 'job="productensure-backend"' in by_name["ProductEnsureBackendScrapeDown"]["expr"]


def test_prod_super_admin_bootstrap_rejects_local_and_weak_passwords() -> None:
    prod_settings = Settings(environment="prod")
    fake_session = MagicMock()

    with pytest.raises(ValueError, match="\\.local"):
        bootstrap_prod_super_admin(
            fake_session,
            email="admin@productensure.local",
            password="StrongProdAdminPassword#2026",
            settings=prod_settings,
        )

    with pytest.raises(AppError, match="12"):
        bootstrap_prod_super_admin(
            fake_session,
            email="opsadmin@example.com",
            password="short",
            settings=prod_settings,
        )

    assert Path(REPO_ROOT / "infra" / "main.tf").read_text(encoding="utf-8").strip() != ""
    assert Path(REPO_ROOT / "infra" / "variables.tf").read_text(encoding="utf-8").strip() != ""
