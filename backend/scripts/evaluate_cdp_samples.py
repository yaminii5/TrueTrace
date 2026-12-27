"""Phase 3.5 Gate G1 calibration CLI: evaluate genuine vs. copied captures.

Usage (from backend/):
    python -m scripts.evaluate_cdp_samples \
        --manifest .local_storage/cdp_lab/lab_sheet_LASER_600DPI_20MM.manifest.json \
        --cdp-secret <HEX_SECRET> \
        --genuine-dir ./lab_photos/genuine \
        --copy-dir ./lab_photos/copies

Image filenames should start with `<profile>_<sample_index>` (e.g. `A1_1_phone1.jpg`).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from productensure.services.cdp_generator import EmbeddingProfile
from productensure.services.cdp_verifier import assess_captured_label

IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})


@dataclass
class CohortStats:
    total: int = 0
    passed: int = 0
    suspected_copy: int = 0
    inconclusive: int = 0

    def record(self, verdict: str) -> None:
        self.total += 1
        if verdict == "LABEL_CHECK_PASSED":
            self.passed += 1
        elif verdict == "SUSPECTED_COPY":
            self.suspected_copy += 1
        else:
            self.inconclusive += 1


def evaluate_directory(
    *,
    image_dir: Path,
    samples_by_key: dict[str, dict[str, Any]],
    cdp_secret: str,
    key_version: int,
) -> CohortStats:
    stats = CohortStats()
    if not image_dir.is_dir():
        return stats

    for path in sorted(image_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTS:
            continue
        parts = path.stem.split("_")
        if len(parts) < 2:
            continue
        key = f"{parts[0]}_{parts[1]}"
        sample = samples_by_key.get(key)
        if sample is None:
            continue
        profile: EmbeddingProfile = sample["profile"]
        assessment = assess_captured_label(
            capture_bytes=path.read_bytes(),
            verify_url=str(sample["verify_url"]),
            unit_id=str(sample["unit_id"]),
            embedding_profile=profile,
            printer_profile_id=str(sample["printer_profile_id"]),
            cdp_secret=cdp_secret,
            key_version=key_version,
        )
        stats.record(assessment.verdict)
        print(
            f"  {path.name:<32} {profile} -> {assessment.verdict:<18} "
            f"ncc={assessment.ncc} hf={assessment.hf_energy_ratio} ber={assessment.interior_ber} "
            f"({assessment.reason_code})"
        )
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate NeuralQR genuine vs copy captures.")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--cdp-secret", required=True)
    parser.add_argument("--genuine-dir", type=Path, required=True)
    parser.add_argument("--copy-dir", type=Path, required=True)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    key_version = int(manifest.get("key_version", 1))
    samples_by_key = {
        f"{s['profile']}_{s['sample_index']}": s for s in manifest.get("samples", [])
    }

    print("=== Genuine Captures ===")
    g = evaluate_directory(
        image_dir=args.genuine_dir,
        samples_by_key=samples_by_key,
        cdp_secret=args.cdp_secret,
        key_version=key_version,
    )
    print("\n=== Reproduced / Copy Captures ===")
    c = evaluate_directory(
        image_dir=args.copy_dir,
        samples_by_key=samples_by_key,
        cdp_secret=args.cdp_secret,
        key_version=key_version,
    )

    frr = (g.suspected_copy / g.total * 100.0) if g.total else 0.0
    far = (c.passed / c.total * 100.0) if c.total else 0.0
    print("\n=== Summary (Gate G1) ===")
    print(
        f"Genuine: total={g.total} passed={g.passed} "
        f"rejected={g.suspected_copy} inconclusive={g.inconclusive} FRR={frr:.2f}%"
    )
    print(
        f"Copies:  total={c.total} passed={c.passed} "
        f"caught={c.suspected_copy} inconclusive={c.inconclusive} FAR={far:.2f}%"
    )


if __name__ == "__main__":
    main()
