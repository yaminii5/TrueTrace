"""Generate a printable A4 NeuralQR print-lab test sheet (A0 vs A1 vs A2) + JSON manifest.

Usage (from backend/):
    python -m scripts.generate_cdp_lab_sheet --out-dir .local_storage/cdp_lab
"""

from __future__ import annotations

import argparse
import io
import json
import secrets
import uuid
from pathlib import Path

from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from productensure.services.cdp_generator import (
    EmbeddingProfile,
    generate_embedded_qr,
    resolve_printer_profile,
)


def build_lab_sheet(
    *,
    printer_profile_id: str = "LASER_600DPI_20MM",
    samples_per_profile: int = 3,
    cdp_secret: str | None = None,
    key_version: int = 1,
    base_url: str = "https://verify.productensure.com",
) -> tuple[bytes, dict[str, object]]:
    """Build side-by-side A0/A1/A2 print-lab test PDF and reproducibility manifest."""
    p_profile = resolve_printer_profile(printer_profile_id)
    secret = cdp_secret or secrets.token_hex(32)
    profiles: tuple[EmbeddingProfile, ...] = ("A0", "A1", "A2")

    # A4 portrait (210 x 297 mm)
    pw_pt = 210.0 * mm
    ph_pt = 297.0 * mm
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(pw_pt, ph_pt), pageCompression=1)
    c.setTitle(f"NeuralQR Lab Sheet — {printer_profile_id}")
    c.setAuthor("ProductEnsure NeuralQR Lab")

    c.setFont("Helvetica-Bold", 13)
    c.drawString(16 * mm, ph_pt - 16 * mm, f"NeuralQR Print-Lab Sheet: {printer_profile_id}")
    c.setFont("Helvetica", 9)
    c.drawString(
        16 * mm,
        ph_pt - 22 * mm,
        (
            f"DPI: {p_profile.dpi} | Label: {p_profile.label_size_mm:.0f} mm | "
            "Print at 100% actual size (DO NOT 'Fit to Page')."
        ),
    )

    col_w = 58.0 * mm
    row_h = 44.0 * mm
    start_x = 18.0 * mm
    start_y = ph_pt - 34.0 * mm

    manifest_entries: list[dict[str, object]] = []
    for col_idx, emb in enumerate(profiles):
        header_x = start_x + col_idx * col_w
        c.setFont("Helvetica-Bold", 10)
        c.drawString(header_x, start_y, f"Profile {emb}")

        for row_idx in range(samples_per_profile):
            unit_id = uuid.uuid4()
            fake_tok = secrets.token_hex(11)
            fake_sig = secrets.token_hex(11)
            verify_url = f"{base_url.rstrip('/')}/v/1.{fake_tok}.{fake_sig}"

            artifact = generate_embedded_qr(
                verify_url=verify_url,
                unit_id=unit_id,
                profile=emb,
                printer_profile_id=printer_profile_id,
                cdp_secret=secret if emb in ("A1", "A2") else None,
                key_version=key_version if emb in ("A1", "A2") else None,
            )

            native_pt = (artifact.image_width_px / float(artifact.dpi)) * 72.0
            cell_y = start_y - 6.0 * mm - (row_idx + 1) * row_h
            img_y = cell_y + 10.0 * mm
            c.drawImage(
                ImageReader(io.BytesIO(artifact.png_bytes)),
                header_x,
                img_y,
                width=native_pt,
                height=native_pt,
                preserveAspectRatio=True,
                mask=None,
            )
            c.setFont("Helvetica", 6.5)
            c.drawString(
                header_x,
                cell_y + 6.0 * mm,
                f"{emb} #{row_idx + 1} · {artifact.dots_per_module} dpm",
            )
            c.drawString(header_x, cell_y + 3.0 * mm, f"ID: {str(unit_id)[:13]}...")

            manifest_entries.append(
                {
                    "profile": emb,
                    "sample_index": row_idx + 1,
                    "unit_id": str(unit_id),
                    "verify_url": verify_url,
                    "printer_profile_id": printer_profile_id,
                    "dpi": artifact.dpi,
                    "dots_per_module": artifact.dots_per_module,
                    "image_width_px": artifact.image_width_px,
                    "template_hash": artifact.template_hash,
                }
            )

    c.save()
    manifest: dict[str, object] = {
        "printer_profile_id": printer_profile_id,
        "dpi": p_profile.dpi,
        "label_size_mm": p_profile.label_size_mm,
        "key_version": key_version,
        "samples": manifest_entries,
    }
    return buf.getvalue(), manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate NeuralQR A0/A1/A2 lab test sheet.")
    parser.add_argument("--printer-profile", default="LASER_600DPI_20MM")
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--out-dir", type=Path, default=Path(".local_storage/cdp_lab"))
    args = parser.parse_args()

    pdf_bytes, manifest = build_lab_sheet(
        printer_profile_id=args.printer_profile,
        samples_per_profile=max(1, min(5, args.samples)),
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = args.out_dir / f"lab_sheet_{args.printer_profile}.pdf"
    manifest_path = args.out_dir / f"lab_sheet_{args.printer_profile}.manifest.json"
    pdf_path.write_bytes(pdf_bytes)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {pdf_path} ({len(pdf_bytes)} bytes) and {manifest_path}")


if __name__ == "__main__":
    main()
