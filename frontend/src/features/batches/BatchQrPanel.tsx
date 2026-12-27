import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Badge, Button, Callout, Card, DataTable, type TableColumn } from "../../components/ui";
import { apiRequest, downloadFileWithAuth } from "../../lib/api";
import { ApiProblemError } from "../../lib/errors";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type {
  BatchItem,
  CreateQrJobResponse,
  EmbeddingProfile,
  LabelFormat,
  PageResponse,
  PrinterProfileId,
  ProductItem,
  QrJobItem,
  QrJobStatus,
} from "../../lib/types";

export interface BatchQrPanelProps {
  batch: BatchItem;
  product?: ProductItem;
  canManageQr: boolean;
  onClose: () => void;
  onBatchUpdated: () => Promise<void>;
  onCompanySuspended: (error: ApiProblemError) => void;
}

function statusBadgeTone(status: QrJobStatus): "ok" | "info" | "bad" | "neutral" {
  switch (status) {
    case "COMPLETED":
      return "ok";
    case "PROCESSING":
      return "info";
    case "FAILED":
      return "bad";
    default:
      return "neutral";
  }
}

export function BatchQrPanel({
  batch,
  product,
  canManageQr,
  onClose,
  onBatchUpdated,
  onCompanySuspended,
}: BatchQrPanelProps) {
  const remainingUnits = Math.max(0, batch.total_units - batch.generated_units);

  const [jobs, setJobs] = useState<QrJobItem[]>([]);
  const [loadingJobs, setLoadingJobs] = useState(true);
  const [requestedUnits, setRequestedUnits] = useState(() =>
    String(remainingUnits > 0 ? Math.min(10, remainingUnits) : 1),
  );
  const [labelFormat, setLabelFormat] = useState<LabelFormat>("A4_4x10");
  const [embeddingProfile, setEmbeddingProfile] = useState<EmbeddingProfile>("A0");
  const [printerProfileId, setPrinterProfileId] =
    useState<PrinterProfileId>("LASER_600DPI_20MM");
  const [showProductName, setShowProductName] = useState(false);
  const [enableAutoPack, setEnableAutoPack] = useState(false);
  const [unitsPerInnerBox, setUnitsPerInnerBox] = useState("50");
  const [boxesPerMasterCarton, setBoxesPerMasterCarton] = useState("");

  // Custom sheet dimensions (mm) & grid counts used only when labelFormat === "CUSTOM"
  const [pageWidthMm, setPageWidthMm] = useState("210");
  const [pageHeightMm, setPageHeightMm] = useState("297");
  const [labelWidthMm, setLabelWidthMm] = useState("50");
  const [labelHeightMm, setLabelHeightMm] = useState("30");
  const [columns, setColumns] = useState("3");
  const [rows, setRows] = useState("8");
  const [marginMm, setMarginMm] = useState("10");

  const [submitting, setSubmitting] = useState(false);
  const [latestJobId, setLatestJobId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [downloadTarget, setDownloadTarget] = useState<QrJobItem | null>(null);
  const [confirmTarget, setConfirmTarget] = useState<QrJobItem | null>(null);
  const [downloadedJobIds, setDownloadedJobIds] = useState<Set<string>>(() => new Set());
  const [downloading, setDownloading] = useState(false);
  const [confirmingJobId, setConfirmingJobId] = useState<string | null>(null);
  const prevActiveIdsRef = useRef<Set<string>>(new Set());
  const latestJobIdRef = useRef<string | null>(null);
  latestJobIdRef.current = latestJobId;
  const onBatchUpdatedRef = useRef(onBatchUpdated);
  onBatchUpdatedRef.current = onBatchUpdated;

  const loadJobs = useCallback(async () => {
    try {
      const res = await apiRequest<PageResponse<QrJobItem>>(
        `/api/v1/batches/${batch.id}/qr-jobs?limit=50`,
        { onCompanySuspended },
      );
      const nextActive = new Set(
        res.items
          .filter((j) => j.status === "PENDING" || j.status === "PROCESSING")
          .map((j) => j.job_id),
      );
      const finishedIds = [...prevActiveIdsRef.current].filter((id) => !nextActive.has(id));
      prevActiveIdsRef.current = nextActive;
      setJobs(res.items);

      const trackedId = latestJobIdRef.current;
      const trackedJob = trackedId ? res.items.find((j) => j.job_id === trackedId) : undefined;
      if (trackedJob?.status === "COMPLETED") {
        setSuccessMsg(
          `Generated ${trackedJob.requested_units} QR label(s) (${trackedJob.label_format}). Click Download PDF below to save or print.`,
        );
      } else if (trackedJob?.status === "FAILED") {
        setLatestJobId(null);
      }

      if (finishedIds.length > 0) {
        await onBatchUpdatedRef.current();
      }
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setLoadingJobs(false);
    }
  }, [batch.id, onCompanySuspended]);

  useEffect(() => {
    setFeedback(null);
    setSuccessMsg(null);
    setLatestJobId(null);
    setLoadingJobs(true);
    prevActiveIdsRef.current = new Set();
    const avail = Math.max(0, batch.total_units - batch.generated_units);
    setRequestedUnits(String(avail > 0 ? Math.min(10, avail) : 1));
    void loadJobs();
  }, [batch.id, loadJobs]); // eslint-disable-line react-hooks/exhaustive-deps

  const hasActiveJobs = jobs.some((j) => j.status === "PENDING" || j.status === "PROCESSING");
  const latestJob = latestJobId ? (jobs.find((j) => j.job_id === latestJobId) ?? null) : null;
  const isLatestGenerating =
    latestJob !== null && (latestJob.status === "PENDING" || latestJob.status === "PROCESSING");
  const isLatestGenerated = latestJob?.status === "COMPLETED";

  useEffect(() => {
    if (!hasActiveJobs) return;
    const timer = window.setInterval(() => {
      void loadJobs();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [hasActiveJobs, loadJobs]);

  async function handleReserveJob(ev: FormEvent) {
    ev.preventDefault();
    setSubmitting(true);
    setFeedback(null);
    setSuccessMsg(null);

    const payload: Record<string, unknown> = {
      requested_units: Number(requestedUnits),
      label_format: labelFormat,
      show_product_name: showProductName,
      embedding_profile: embeddingProfile,
    };
    if (embeddingProfile !== "A0") {
      payload.printer_profile_id = printerProfileId;
    }
    if (labelFormat === "CUSTOM") {
      payload.label_config = {
        page_width_mm: Number(pageWidthMm),
        page_height_mm: Number(pageHeightMm),
        label_width_mm: Number(labelWidthMm),
        label_height_mm: Number(labelHeightMm),
        columns: Number(columns),
        rows: Number(rows),
        margin_mm: Number(marginMm),
      };
    }
    if (enableAutoPack && Number(unitsPerInnerBox) > 0) {
      payload.packaging_config = {
        units_per_inner_box: Number(unitsPerInnerBox),
        inner_boxes_per_master_carton:
          boxesPerMasterCarton.trim() && Number(boxesPerMasterCarton) > 0
            ? Number(boxesPerMasterCarton)
            : null,
      };
    }

    try {
      const created = await apiRequest<CreateQrJobResponse>(`/api/v1/batches/${batch.id}/qr-jobs`, {
        method: "POST",
        body: payload,
        onCompanySuspended,
      });
      latestJobIdRef.current = created.job_id;
      setLatestJobId(created.job_id);
      setSuccessMsg(
        `Queued QR generation job (${created.requested_units} units, ${created.label_format}).`,
      );
      await Promise.all([loadJobs(), onBatchUpdated()]);
    } catch (err) {
      if (
        err instanceof ApiProblemError &&
        err.code === "UNITS_EXCEED_BATCH" &&
        err.problem.available !== undefined
      ) {
        setFeedback({
          banner: `${err.message} Available unreserved units: ${err.problem.available}.`,
          fields: { requested_units: `Max ${err.problem.available} units available.` },
        });
      } else {
        setFeedback(extractProblemFeedback(err));
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function executePdfDownload() {
    if (!downloadTarget) return;
    const targetId = downloadTarget.job_id;
    setDownloading(true);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const filename = `qr-labels-${batch.batch_number}-${targetId.slice(0, 8)}.pdf`;
      await downloadFileWithAuth(`/api/v1/qr-jobs/${targetId}/pdf`, filename, {
        onCompanySuspended,
      });
      setDownloadedJobIds((prev) => new Set(prev).add(targetId));
      setSuccessMsg(
        `Downloaded signed QR PDF for ${downloadTarget.requested_units} units. Confirm Printed once printing completes to purge it from storage.`,
      );
      setDownloadTarget(null);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
      setDownloadTarget(null);
      await loadJobs();
    } finally {
      setDownloading(false);
    }
  }

  async function executeConfirmPrinted(job: QrJobItem) {
    setConfirmingJobId(job.job_id);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      await apiRequest<{ pdf_available: boolean }>(
        `/api/v1/qr-jobs/${job.job_id}/confirm-printed`,
        {
          method: "POST",
          body: {},
          onCompanySuspended,
        },
      );
      setJobs((prev) =>
        prev.map((row) => (row.job_id === job.job_id ? { ...row, pdf_available: false } : row)),
      );
      setConfirmTarget(null);
      setSuccessMsg("Confirmed printed and purged QR PDF permanently from object storage.");
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
      setConfirmTarget(null);
    } finally {
      setConfirmingJobId(null);
    }
  }

  const jobColumns: TableColumn<QrJobItem>[] = [
    {
      key: "created",
      header: "Queued At",
      render: (row) => formatUtcTimestamp(row.created_at),
    },
    {
      key: "format",
      header: "Label Format",
      render: (row) => <span className="mono">{row.label_format}</span>,
    },
    {
      key: "progress",
      header: "Progress",
      render: (row) => (
        <div>
          <span className="mono">
            {row.progress} / {row.requested_units}
          </span>
          {row.failure_reason && (
            <div className="field-error" style={{ marginTop: 2 }}>
              {row.failure_reason}
            </div>
          )}
        </div>
      ),
    },
    {
      key: "status",
      header: "Job Status",
      render: (row) => (
        <Badge tone={statusBadgeTone(row.status)} dot>
          {row.status}
        </Badge>
      ),
    },
    {
      key: "retention",
      header: "PDF Retention",
      render: (row) => {
        if (row.pdf_available) {
          return row.pdf_expires_at
            ? `Available until ${formatUtcTimestamp(row.pdf_expires_at)}`
            : "Available";
        }
        if (row.status === "COMPLETED") {
          return <span className="muted">Deleted / Expired</span>;
        }
        return <span className="muted">—</span>;
      },
    },
    {
      key: "actions",
      header: "Print Actions",
      render: (row) => {
        if (!canManageQr || row.status !== "COMPLETED" || !row.pdf_available) {
          return <span className="muted">—</span>;
        }
        return (
          <div className="row-actions">
            <Button variant="pri" size="sm" onClick={() => setDownloadTarget(row)}>
              Download PDF
            </Button>
            <Button
              variant="line"
              size="sm"
              disabled={confirmingJobId === row.job_id}
              onClick={() => setConfirmTarget(row)}
            >
              {confirmingJobId === row.job_id ? "Purging..." : "Confirm Printed"}
            </Button>
          </div>
        );
      },
    },
  ];

  return (
    <Card className="mt-24">
      <div className="page-head" style={{ marginBottom: 12 }}>
        <div>
          <h3>QR Labels — {batch.batch_number}</h3>
          <p className="muted">
            {product ? `${product.sku} — ${product.name} · ` : ""}
            Remaining capacity: <strong>{remainingUnits}</strong> of {batch.total_units} units
          </p>
        </div>
        <div className="row-actions">
          <Button variant="line" size="sm" onClick={() => void loadJobs()}>
            Refresh Status
          </Button>
          <Button variant="line" size="sm" onClick={onClose}>
            Close Panel
          </Button>
        </div>
      </div>

      {feedback && (
        <Callout title="QR Generation Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="QR Job Updated" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      {batch.revoked_at ? (
        <Callout title="Batch Revoked" tone="warn">
          <p>This batch has been revoked. New QR label generation is blocked.</p>
        </Callout>
      ) : (
        canManageQr && (
          <form onSubmit={handleReserveJob} className="mb-20">
            <div className="form-grid">
              <div className={`field ${feedback?.fields.requested_units ? "has-error" : ""}`}>
                <label htmlFor="qr-units">
                  Units to Generate <span className="req">*</span>
                </label>
                <input
                  id="qr-units"
                  type="number"
                  min={1}
                  max={Math.max(1, remainingUnits)}
                  value={requestedUnits}
                  onChange={(e) => {
                    setRequestedUnits(e.target.value);
                    if (isLatestGenerated) setLatestJobId(null);
                  }}
                  disabled={remainingUnits <= 0}
                  required
                />
                {feedback?.fields.requested_units && (
                  <span className="field-error">{feedback.fields.requested_units}</span>
                )}
              </div>

              <div className={`field ${feedback?.fields.label_format ? "has-error" : ""}`}>
                <label htmlFor="qr-format">
                  Label Format <span className="req">*</span>
                </label>
                <select
                  id="qr-format"
                  value={labelFormat}
                  onChange={(e) => {
                    setLabelFormat(e.target.value as LabelFormat);
                    if (isLatestGenerated) setLatestJobId(null);
                  }}
                >
                  <option value="A4_4x10">A4 Sheet (4 × 10 Grid — Default)</option>
                  <option value="THERMAL_50x25">Thermal Roll (50mm × 25mm)</option>
                  <option value="THERMAL_38x25">Thermal Roll (38mm × 25mm)</option>
                  <option value="CUSTOM">Custom Dimensions (mm)</option>
                </select>
              </div>

              <div className="field">
                <label htmlFor="qr-embedding">Security Pattern (NeuralQR)</label>
                <select
                  id="qr-embedding"
                  value={embeddingProfile}
                  onChange={(e) => {
                    setEmbeddingProfile(e.target.value as EmbeddingProfile);
                    if (isLatestGenerated) setLatestJobId(null);
                  }}
                >
                  <option value="A0">A0 — Standard Control (Identity Only)</option>
                  <option value="A1">A1 — Sparse Microtexture (CDP)</option>
                  <option value="A2">A2 — Multiscale Microtexture (CDP)</option>
                </select>
              </div>

              {embeddingProfile !== "A0" && (
                <div className="field">
                  <label htmlFor="qr-printer-profile">Printer Profile</label>
                  <select
                    id="qr-printer-profile"
                    value={printerProfileId}
                    onChange={(e) => {
                      setPrinterProfileId(e.target.value as PrinterProfileId);
                      if (isLatestGenerated) setLatestJobId(null);
                    }}
                  >
                    <option value="LASER_600DPI_20MM">Laser 600 DPI · 20 mm (Recommended)</option>
                    <option value="PRESS_1200DPI_20MM">Press 1200 DPI · 20 mm</option>
                    <option value="EXPERIMENTAL_300DPI_20MM">
                      Thermal 300 DPI · 20 mm (Experimental)
                    </option>
                  </select>
                </div>
              )}
            </div>

            {labelFormat === "CUSTOM" && (
              <div className="form-grid">
                <div className={`field ${feedback?.fields.label_config ? "has-error" : ""}`}>
                  <label htmlFor="qr-pw">Page Width (mm)</label>
                  <input
                    id="qr-pw"
                    type="number"
                    step="0.5"
                    min={20}
                    max={1000}
                    value={pageWidthMm}
                    onChange={(e) => setPageWidthMm(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="qr-ph">Page Height (mm)</label>
                  <input
                    id="qr-ph"
                    type="number"
                    step="0.5"
                    min={20}
                    max={1000}
                    value={pageHeightMm}
                    onChange={(e) => setPageHeightMm(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="qr-lw">Label Width (mm)</label>
                  <input
                    id="qr-lw"
                    type="number"
                    step="0.5"
                    min={15}
                    max={500}
                    value={labelWidthMm}
                    onChange={(e) => setLabelWidthMm(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="qr-lh">Label Height (mm)</label>
                  <input
                    id="qr-lh"
                    type="number"
                    step="0.5"
                    min={15}
                    max={500}
                    value={labelHeightMm}
                    onChange={(e) => setLabelHeightMm(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="qr-cols">Columns</label>
                  <input
                    id="qr-cols"
                    type="number"
                    min={1}
                    max={20}
                    value={columns}
                    onChange={(e) => setColumns(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="qr-rows">Rows</label>
                  <input
                    id="qr-rows"
                    type="number"
                    min={1}
                    max={50}
                    value={rows}
                    onChange={(e) => setRows(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="qr-margin">Margin (mm)</label>
                  <input
                    id="qr-margin"
                    type="number"
                    step="0.5"
                    min={0}
                    max={100}
                    value={marginMm}
                    onChange={(e) => setMarginMm(e.target.value)}
                    required
                  />
                </div>
              </div>
            )}

            <div className="field" style={{ marginBottom: 14 }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <input
                  id="qr-show-name"
                  type="checkbox"
                  checked={showProductName}
                  onChange={(e) => {
                    setShowProductName(e.target.checked);
                    if (isLatestGenerated) setLatestJobId(null);
                  }}
                />
                Include short product name below mandatory SKU &amp; Batch Number
              </label>
            </div>

            <div className="field" style={{ marginBottom: 14 }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <input
                  id="qr-auto-pack"
                  type="checkbox"
                  checked={enableAutoPack}
                  onChange={(e) => {
                    setEnableAutoPack(e.target.checked);
                    if (isLatestGenerated) setLatestJobId(null);
                  }}
                />
                Auto-pack into Inner Boxes &amp; Master Cartons (Optional)
              </label>
            </div>

            {enableAutoPack && (
              <div className="form-grid" style={{ marginBottom: 14 }}>
                <div className="field">
                  <label htmlFor="qr-units-per-box">Units per Inner Box</label>
                  <input
                    id="qr-units-per-box"
                    type="number"
                    min={1}
                    max={10000}
                    value={unitsPerInnerBox}
                    onChange={(e) => setUnitsPerInnerBox(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="qr-boxes-per-carton">Inner Boxes per Master Carton (Optional)</label>
                  <input
                    id="qr-boxes-per-carton"
                    type="number"
                    min={1}
                    max={1000}
                    placeholder="Leave blank to skip cartons"
                    value={boxesPerMasterCarton}
                    onChange={(e) => setBoxesPerMasterCarton(e.target.value)}
                  />
                </div>
              </div>
            )}

            <div className="row-actions">
              <Button
                type="submit"
                variant="pri"
                disabled={submitting || isLatestGenerating || isLatestGenerated || remainingUnits <= 0}
              >
                {submitting
                  ? "Reserving Units..."
                  : isLatestGenerating
                    ? "Generating QR Labels..."
                    : isLatestGenerated
                      ? "Generated"
                      : "Generate QR Labels"}
              </Button>
              {isLatestGenerated && remainingUnits > 0 && (
                <Button variant="line" onClick={() => setLatestJobId(null)}>
                  Generate More
                </Button>
              )}
            </div>
          </form>
        )
      )}

      <DataTable
        columns={jobColumns}
        rows={jobs}
        rowKey={(row) => row.job_id}
        emptyText={loadingJobs ? "Loading QR jobs..." : "No QR label jobs created for this batch."}
      />

      {downloadTarget && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Non-Reprint Security Warning"
        >
          <div className="modal-card">
            <h3>No Reprints — Security Warning</h3>
            <p className="muted" style={{ marginBottom: 10 }}>
              Raw cryptographic QR tokens are never stored after PDF rendering. Once this PDF
              expires (30 days) or you confirm printing, <strong>these labels cannot be reprinted</strong>.
            </p>
            <p className="muted" style={{ marginBottom: 16 }}>
              If any label is damaged during printing, revoke that individual unit and generate a new
              replacement unit. The signed download link stays valid for up to 5 minutes and is
              recorded in your audit log.
            </p>
            <div className="row-actions" style={{ justifyContent: "flex-end" }}>
              <Button variant="line" onClick={() => setDownloadTarget(null)} disabled={downloading}>
                Cancel
              </Button>
              <Button variant="pri" onClick={() => void executePdfDownload()} disabled={downloading}>
                {downloading ? "Downloading PDF..." : "Acknowledge & Download PDF"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {confirmTarget && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Confirm Printed Warning"
          onClick={(e) => {
            if (e.target === e.currentTarget && confirmingJobId === null) {
              setConfirmTarget(null);
            }
          }}
        >
          <div className="modal-card">
            <h3>Warning — Download Before Confirming Printed</h3>
            {!downloadedJobIds.has(confirmTarget.job_id) && (
              <Callout title="You Have Not Downloaded This PDF Yet" tone="warn">
                <p>
                  Download and verify the QR label PDF first before confirming. Raw QR tokens are
                  not saved in the database and cannot be reprinted once deleted.
                </p>
              </Callout>
            )}
            <p className="muted" style={{ marginBottom: 16 }}>
              Confirming deletes the QR PDF for{" "}
              <strong>{confirmTarget.requested_units} unit(s)</strong> permanently from object
              storage. Make sure you have already downloaded and printed it.
            </p>
            <div className="row-actions" style={{ justifyContent: "flex-end" }}>
              <Button
                variant="line"
                onClick={() => setConfirmTarget(null)}
                disabled={confirmingJobId === confirmTarget.job_id}
              >
                Cancel
              </Button>
              <Button
                variant="pri"
                onClick={() => {
                  const target = confirmTarget;
                  setConfirmTarget(null);
                  setDownloadTarget(target);
                }}
                disabled={confirmingJobId === confirmTarget.job_id}
              >
                Download PDF Instead
              </Button>
              <Button
                variant="danger"
                onClick={() => void executeConfirmPrinted(confirmTarget)}
                disabled={confirmingJobId === confirmTarget.job_id}
              >
                {confirmingJobId === confirmTarget.job_id
                  ? "Purging..."
                  : "Confirm & Delete PDF"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
