"""ReportLab + segno QR label PDF renderer supporting presets and custom grids (PRD §4.6)."""

import math
from dataclasses import dataclass
from io import BytesIO
from typing import Any

import segno
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from productensure.core.errors import AppError
from productensure.services.cdp_generator import EmbeddingProfile, generate_embedded_qr


@dataclass(frozen=True, slots=True)
class LabelLayout:
    """Resolved physical dimensions (in mm) and grid counts for QR label printing."""

    label_format: str
    page_width_mm: float
    page_height_mm: float
    label_width_mm: float
    label_height_mm: float
    columns: int
    rows: int
    margin_mm: float
    show_product_name: bool = False


LABEL_PRESETS: dict[str, dict[str, float | int]] = {
    "A4_4x10": {
        "page_width_mm": 210.0,
        "page_height_mm": 297.0,
        "label_width_mm": 48.5,
        "label_height_mm": 27.5,
        "columns": 4,
        "rows": 10,
        "margin_mm": 8.0,
    },
    "THERMAL_50x25": {
        "page_width_mm": 50.0,
        "page_height_mm": 25.0,
        "label_width_mm": 46.0,
        "label_height_mm": 21.0,
        "columns": 1,
        "rows": 1,
        "margin_mm": 2.0,
    },
    "THERMAL_38x25": {
        "page_width_mm": 38.0,
        "page_height_mm": 25.0,
        "label_width_mm": 34.0,
        "label_height_mm": 21.0,
        "columns": 1,
        "rows": 1,
        "margin_mm": 2.0,
    },
    "THERMAL_100x75": {
        "page_width_mm": 100.0,
        "page_height_mm": 75.0,
        "label_width_mm": 94.0,
        "label_height_mm": 69.0,
        "columns": 1,
        "rows": 1,
        "margin_mm": 3.0,
    },
    "A4_2x4": {
        "page_width_mm": 210.0,
        "page_height_mm": 297.0,
        "label_width_mm": 92.0,
        "label_height_mm": 66.0,
        "columns": 2,
        "rows": 4,
        "margin_mm": 8.0,
    },
}


@dataclass(frozen=True, slots=True)
class QrLabelItem:
    """Single unit label data (URL encoded into QR; raw token is never printed as text)."""

    verify_url: str
    unit_id: str | None = None
    embedding_profile: EmbeddingProfile = "A0"
    printer_profile_id: str = "LASER_600DPI_20MM"
    cdp_secret: str | None = None
    cdp_key_version: int | None = None


def resolve_label_layout(
    *,
    label_format: str,
    label_config: dict[str, Any] | None,
    show_product_name: bool,
) -> LabelLayout:
    """Validate preset vs CUSTOM geometry and return resolved LabelLayout."""
    if label_format in LABEL_PRESETS:
        if label_config is not None:
            # Allow persisted dict containing only show_product_name when replayed from DB
            extra_keys = set(label_config.keys()) - {"show_product_name"}
            if extra_keys:
                raise AppError(
                    "VALIDATION_FAILED",
                    detail="label_config is allowed only when label_format is CUSTOM.",
                    errors=[
                        {
                            "field": "label_config",
                            "message": "Provide label_config only for CUSTOM format.",
                        }
                    ],
                )
        p = LABEL_PRESETS[label_format]
        return LabelLayout(
            label_format=label_format,
            page_width_mm=float(p["page_width_mm"]),
            page_height_mm=float(p["page_height_mm"]),
            label_width_mm=float(p["label_width_mm"]),
            label_height_mm=float(p["label_height_mm"]),
            columns=int(p["columns"]),
            rows=int(p["rows"]),
            margin_mm=float(p["margin_mm"]),
            show_product_name=show_product_name,
        )

    if label_format != "CUSTOM":
        raise AppError(
            "VALIDATION_FAILED",
            errors=[{"field": "label_format", "message": "Unsupported label_format."}],
        )
    if label_config is None:
        raise AppError(
            "VALIDATION_FAILED",
            detail="label_config is required when label_format is CUSTOM.",
            errors=[{"field": "label_config", "message": "Required for CUSTOM format."}],
        )

    pw = float(label_config["page_width_mm"])
    ph = float(label_config["page_height_mm"])
    lw = float(label_config["label_width_mm"])
    lh = float(label_config["label_height_mm"])
    cols = int(label_config["columns"])
    rows = int(label_config["rows"])
    margin = float(label_config["margin_mm"])

    if not all(math.isfinite(v) for v in (pw, ph, lw, lh, margin)):
        raise AppError(
            "VALIDATION_FAILED",
            detail="Custom label dimensions must be finite numbers.",
            errors=[{"field": "label_config", "message": "Dimensions must be finite."}],
        )

    if (
        cols < 1
        or rows < 1
        or cols > 100
        or rows > 100
        or margin < 0
        or pw <= 0
        or ph <= 0
        or pw > 2000
        or ph > 2000
        or margin * 2 + cols * lw > pw + 0.5
        or margin * 2 + rows * lh > ph + 0.5
        or lw < 15.0
        or lh < 15.0
    ):
        raise AppError(
            "VALIDATION_FAILED",
            detail="Custom label dimensions and grid exceed page size or are below 15mm.",
            errors=[
                {
                    "field": "label_config",
                    "message": "Grid must fit page bounds and labels must be >= 15mm.",
                }
            ],
        )

    return LabelLayout(
        label_format="CUSTOM",
        page_width_mm=pw,
        page_height_mm=ph,
        label_width_mm=lw,
        label_height_mm=lh,
        columns=cols,
        rows=rows,
        margin_mm=margin,
        show_product_name=show_product_name,
    )


def _draw_qr_matrix(
    c: Canvas,
    *,
    verify_url: str,
    x_pt: float,
    y_pt: float,
    size_pt: float,
) -> None:
    """Draw a vector QR code from segno matrix directly onto ReportLab Canvas."""
    qr = segno.make_qr(verify_url, error="m")
    matrix = qr.matrix
    dim = len(matrix)
    module_size = size_pt / float(dim)

    c.setFillColorRGB(0.04, 0.09, 0.16)
    for row_idx, row in enumerate(matrix):
        # Flip Y axis because ReportLab origin is bottom-left
        draw_y = y_pt + (dim - 1 - row_idx) * module_size
        for col_idx, cell in enumerate(row):
            if cell:
                c.rect(
                    x_pt + col_idx * module_size,
                    draw_y,
                    module_size,
                    module_size,
                    stroke=0,
                    fill=1,
                )


def _draw_single_label(
    c: Canvas,
    *,
    item: QrLabelItem,
    sku: str,
    batch_number: str,
    product_name: str,
    layout: LabelLayout,
    cell_x_pt: float,
    cell_y_pt: float,
) -> None:
    """Render one QR label with mandatory SKU + Batch Number and optional Product Name."""
    lw_pt = layout.label_width_mm * mm
    lh_pt = layout.label_height_mm * mm
    pad_pt = 1.5 * mm

    text_lines = 3 if layout.show_product_name else 2
    text_band_pt = min(lh_pt * 0.42, (text_lines * 2.8 + 2.0) * mm)
    qr_area_h = max(8.0 * mm, lh_pt - pad_pt * 2 - text_band_pt)
    qr_size_pt = min(lw_pt - pad_pt * 2, qr_area_h)

    qr_x_pt = cell_x_pt + (lw_pt - qr_size_pt) / 2.0
    qr_y_pt = cell_y_pt + text_band_pt + pad_pt
    if item.embedding_profile in ("A1", "A2") and item.unit_id is not None:
        artifact = generate_embedded_qr(
            verify_url=item.verify_url,
            unit_id=item.unit_id,
            profile=item.embedding_profile,
            printer_profile_id=item.printer_profile_id,
            cdp_secret=item.cdp_secret,
            key_version=item.cdp_key_version,
        )
        # Render exact native-DPI size in points (72 pt/in) with zero resampling
        native_size_pt = (artifact.image_width_px / float(artifact.dpi)) * 72.0
        draw_size_pt = min(qr_size_pt, native_size_pt)
        offset_x = qr_x_pt + (qr_size_pt - draw_size_pt) / 2.0
        offset_y = qr_y_pt + (qr_size_pt - draw_size_pt) / 2.0
        c.drawImage(
            ImageReader(BytesIO(artifact.png_bytes)),
            offset_x,
            offset_y,
            width=draw_size_pt,
            height=draw_size_pt,
            preserveAspectRatio=True,
            mask=None,
        )
    else:
        _draw_qr_matrix(
            c,
            verify_url=item.verify_url,
            x_pt=qr_x_pt,
            y_pt=qr_y_pt,
            size_pt=qr_size_pt,
        )

    # Print SKU + Batch Number (and optional product name) centered below QR.
    # Raw token text / URL is intentionally NEVER printed separately (PRD §4.6).
    c.setFillColorRGB(0.06, 0.09, 0.16)
    center_x = cell_x_pt + lw_pt / 2.0
    font_size = 5.5 if layout.label_width_mm <= 40.0 else 6.5

    sku_label = f"SKU: {sku[:22]}"
    batch_label = f"BATCH: {batch_number[:20]}"

    line_y = cell_y_pt + text_band_pt - 1.5 * mm
    c.setFont("Helvetica-Bold", font_size)
    c.drawCentredString(center_x, line_y, sku_label)
    c.setFont("Helvetica", font_size - 0.5)
    c.drawCentredString(center_x, line_y - 2.6 * mm, batch_label)
    if layout.show_product_name:
        c.drawCentredString(center_x, line_y - 5.1 * mm, product_name[:26])


def render_qr_labels_pdf(
    *,
    items: list[QrLabelItem],
    sku: str,
    batch_number: str,
    product_name: str,
    layout: LabelLayout,
) -> bytes:
    """Render deterministic multi-page PDF containing all QR labels for one job."""
    buf = BytesIO()
    pw_pt = layout.page_width_mm * mm
    ph_pt = layout.page_height_mm * mm
    lw_pt = layout.label_width_mm * mm
    lh_pt = layout.label_height_mm * mm
    margin_pt = layout.margin_mm * mm

    usable_w = pw_pt - 2 * margin_pt
    usable_h = ph_pt - 2 * margin_pt
    col_gap = (
        (usable_w - layout.columns * lw_pt) / (layout.columns - 1) if layout.columns > 1 else 0.0
    )
    row_gap = (
        (usable_h - layout.rows * lh_pt) / (layout.rows - 1) if layout.rows > 1 else 0.0
    )

    c = Canvas(buf, pagesize=(pw_pt, ph_pt), pageCompression=1)
    c.setTitle(f"ProductEnsure QR Labels — {sku} / {batch_number}")
    c.setAuthor("ProductEnsure")

    per_page = layout.columns * layout.rows
    for idx, item in enumerate(items):
        slot = idx % per_page
        if idx > 0 and slot == 0:
            c.showPage()
        col_idx = slot % layout.columns
        row_idx = slot // layout.columns

        x_pt = margin_pt + col_idx * (lw_pt + max(0.0, col_gap))
        y_pt = ph_pt - margin_pt - (row_idx + 1) * lh_pt - row_idx * max(0.0, row_gap)
        _draw_single_label(
            c,
            item=item,
            sku=sku,
            batch_number=batch_number,
            product_name=product_name,
            layout=layout,
            cell_x_pt=x_pt,
            cell_y_pt=y_pt,
        )

    c.save()
    return buf.getvalue()


def render_single_package_label_pdf(detail: Any, *, settings: Any) -> bytes:
    """Render a 100x75mm thermal shipping label PDF for a Package container."""
    buf = BytesIO()
    pw_pt = 100.0 * mm
    ph_pt = 75.0 * mm
    c = Canvas(buf, pagesize=(pw_pt, ph_pt), pageCompression=1)
    c.setTitle(f"TrueTrace Packaging Label — {detail.package_code}")
    c.setAuthor("TrueTrace")

    if not getattr(detail, "qr_url", None):
        raise AppError(
            "VALIDATION_FAILED",
            detail="Signed packaging QR URL is required to render label PDF.",
        )
    qr_payload = detail.qr_url
    del settings
    qr = segno.make(qr_payload, error="M")
    qr_size_pt = 42.0 * mm
    qr_x_pt = 5.0 * mm
    qr_y_pt = (ph_pt - qr_size_pt) / 2.0

    matrix = qr.matrix
    dim = len(matrix)
    module_pt = qr_size_pt / dim
    c.setFillColorRGB(0, 0, 0)
    for r_idx, row in enumerate(matrix):
        for c_idx, cell in enumerate(row):
            if cell:
                mx = qr_x_pt + c_idx * module_pt
                my = qr_y_pt + (dim - 1 - r_idx) * module_pt
                c.rect(mx, my, module_pt, module_pt, stroke=0, fill=1)

    text_x = qr_x_pt + qr_size_pt + 4.0 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(text_x, ph_pt - 14.0 * mm, str(detail.package_type).replace("_", " "))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(text_x, ph_pt - 21.0 * mm, detail.package_code)

    c.setFont("Helvetica", 8.5)
    if getattr(detail, "product_name", None):
        c.drawString(text_x, ph_pt - 30.0 * mm, f"Product: {detail.product_name[:22]}")
        if getattr(detail, "batch_number", None):
            c.drawString(text_x, ph_pt - 36.0 * mm, f"Batch: {detail.batch_number[:20]}")
        if getattr(detail, "exp_date", None):
            c.drawString(text_x, ph_pt - 42.0 * mm, f"Exp: {detail.exp_date}")
    else:
        c.drawString(text_x, ph_pt - 30.0 * mm, "MIXED MANIFEST")
        c.drawString(text_x, ph_pt - 36.0 * mm, f"Child Packages: {detail.children_count}")

    c.setFont("Helvetica-Bold", 9)
    c.drawString(text_x, ph_pt - 52.0 * mm, f"Total Units: {detail.unit_count}")

    c.save()
    return buf.getvalue()
