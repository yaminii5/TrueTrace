import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Badge, Button, Callout, Card, DataTable, type TableColumn } from "../../components/ui";
import { apiRequest, downloadFileWithAuth } from "../../lib/api";
import { ApiProblemError } from "../../lib/errors";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type {
  BatchItem,
  CreateQrJobResponse,
  LabelFormat,
  PageResponse,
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
  const [showProductName, setShowProductName] = useState(false);

  // Custom sheet dimensions (mm) & grid counts used only when labelFormat === "CUSTOM"
  const [pageWidthMm, setPageWidthMm] = useState("210");
  const [pageHeightMm, setPageHeightMm] = useState("297");
  const [labelWidthMm, setLabelWidthMm] = useState("50");
  const [labelHeightMm, setLabelHeightMm] = useState("30");
  const [columns, setColumns] = useState("3");
  const [rows, setRows] = useState("8");
  const [marginMm, setMarginMm] = useState("10");

  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [downloadTarget, setDownloadTarget] = useState<QrJobItem | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [confirmingJobId, setConfirmingJobId] = useState<string | null>(null);
  const prevActiveIdsRef = useRef<Set<string>>(new Set());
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
    setLoadingJobs(true);
    prevActiveIdsRef.current = new Set();
    const avail = Math.max(0, batch.total_units - batch.generated_units);
    setRequestedUnits(String(avail > 0 ? Math.min(10, avail) : 1));
    void loadJobs();
  }, [batch.id, loadJobs]); // eslint-disable-line react-hooks/exhaustive-deps

  const hasActiveJobs = jobs.some((j) => j.status === "PENDING" || j.status === "PROCESSING");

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
    };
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

    try {
      const created = await apiRequest<CreateQrJobResponse>(`/api/v1/batches/${batch.id}/qr-jobs`, {
        method: "POST",
        body: payload,
        onCompanySuspended,
      });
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
    setDownloading(true);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const filename = `qr-labels-${batch.batch_number}-${downloadTarget.job_id.slice(0, 8)}.pdf`;
      await downloadFileWithAuth(`/api/v1/qr-jobs/${downloadTarget.job_id}/pdf`, filename, {
        onCompanySuspended,
      });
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

  async function handleConfirmPrinted(job: QrJobItem) {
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
      setSuccessMsg("Confirmed printed and purged QR PDF permanently from object storage.");
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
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
              onClick={() => void handleConfirmPrinted(row)}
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
                  onChange={(e) => setRequestedUnits(e.target.value)}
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
                  onChange={(e) => setLabelFormat(e.target.value as LabelFormat)}
                >
                  <option value="A4_4x10">A4 Sheet (4 × 10 Grid — Default)</option>
                  <option value="THERMAL_50x25">Thermal Roll (50mm × 25mm)</option>
                  <option value="THERMAL_38x25">Thermal Roll (38mm × 25mm)</option>
                  <option value="CUSTOM">Custom Dimensions (mm)</option>
                </select>
              </div>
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
                  onChange={(e) => setShowProductName(e.target.checked)}
                />
                Include short product name below mandatory SKU &amp; Batch Number
              </label>
            </div>

            <Button type="submit" variant="pri" disabled={submitting || remainingUnits <= 0}>
              {submitting ? "Reserving Units..." : "Generate QR Labels"}
            </Button>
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
    </Card>
  );
}
