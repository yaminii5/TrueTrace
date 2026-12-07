import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Badge, Button, Callout, Card, KPICard } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { ApiProblemError } from "../../lib/errors";
import { TIER_LABELS, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { AcceptShipmentResponse, ShipmentDetailRecord } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";
import { ScannerInput } from "../scanner/ScannerInput";
import {
  clearAcceptDraft,
  loadAcceptDraft,
  rotateDraftIdempotencyKey,
  saveAcceptDraft,
} from "../scanner/scanBuffer";

export function AcceptPage() {
  const { shipmentId = "" } = useParams();
  const { me, notifyCompanySuspended } = useAuth();
  const company = me?.active_company;
  const backRoute = company?.type === "RETAILER" ? "/retailer/shipments" : "/custody/shipments";

  const [shipment, setShipment] = useState<ShipmentDetailRecord | null>(null);
  const [scannedCodes, setScannedCodes] = useState<string[]>([]);
  const [idemKey, setIdemKey] = useState<string>("");

  const [submitting, setSubmitting] = useState(false);
  const [missingCountPrompt, setMissingCountPrompt] = useState<number | null>(null);
  const [result, setResult] = useState<AcceptShipmentResponse | null>(null);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [brandBlockedMsg, setBrandBlockedMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!shipmentId) return;
    const draft = loadAcceptDraft(shipmentId);
    setScannedCodes(draft.codes);
    setIdemKey(draft.idempotencyKey);
  }, [shipmentId]);

  useEffect(() => {
    if (!shipmentId) return;
    let active = true;
    (async () => {
      try {
        const res = await apiRequest<ShipmentDetailRecord>(`/api/v1/shipments/${shipmentId}`, {
          onCompanySuspended: notifyCompanySuspended,
        });
        if (active) setShipment(res);
      } catch (err) {
        if (active) setFeedback(extractProblemFeedback(err));
      }
    })();
    return () => {
      active = false;
    };
  }, [notifyCompanySuspended, shipmentId]);

  function handleCodesChange(nextCodes: string[]) {
    setScannedCodes(nextCodes);
    setMissingCountPrompt(null);
    if (shipmentId) {
      saveAcceptDraft(shipmentId, { codes: nextCodes, idempotencyKey: idemKey });
    }
  }

  async function submitAcceptance(confirmMissing: boolean) {
    if (!shipmentId) return;
    setSubmitting(true);
    setFeedback(null);
    setBrandBlockedMsg(null);

    const activeKey = idemKey || rotateDraftIdempotencyKey(shipmentId, scannedCodes).idempotencyKey;

    try {
      const res = await apiRequest<AcceptShipmentResponse>(
        `/api/v1/shipments/${shipmentId}/accept`,
        {
          method: "POST",
          idempotencyKey: activeKey,
          body: {
            qr_codes: scannedCodes,
            confirm_missing: confirmMissing,
          },
          onCompanySuspended: notifyCompanySuspended,
          onBrandLinkBlocked: (err) => setBrandBlockedMsg(err.message),
        },
      );
      clearAcceptDraft(shipmentId);
      setResult(res);
      setMissingCountPrompt(null);
    } catch (err) {
      // Rotate Idempotency-Key after any 4xx response so corrected resubmission uses a fresh key
      if (err instanceof ApiProblemError && err.status >= 400 && err.status < 500) {
        const rotated = rotateDraftIdempotencyKey(shipmentId, scannedCodes);
        setIdemKey(rotated.idempotencyKey);
        if (err.code === "MISSING_NOT_CONFIRMED") {
          setMissingCountPrompt(err.problem.missing_count ?? 1);
          return;
        }
      }
      setFeedback(extractProblemFeedback(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <PortalLayout title="Accept Shipment" crumb="Custody / Accept Delivery">
      <div className="page-head">
        <div>
          <h1>Accept Incoming Shipment</h1>
          <p>
            Scan received QR labels before confirming delivery. Scans remain buffered locally in
            your browser session until submission succeeds.
          </p>
        </div>
        <Link to={backRoute} className="btn btn-line">
          Back to Shipments
        </Link>
      </div>

      {brandBlockedMsg && (
        <Callout title="Brand Authorization Blocked" tone="bad">
          <p>{brandBlockedMsg}</p>
        </Callout>
      )}
      {feedback && (
        <Callout title="Acceptance Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}

      {shipment && (
        <Card className="mb-16">
          <div className="flex-between" style={{ flexWrap: "wrap", gap: 10 }}>
            <div>
              <h3>
                {shipment.brand.name} — from {shipment.sender.name} (
                {TIER_LABELS[shipment.sender.type]})
              </h3>
              <div className="muted mono" style={{ fontSize: 12 }}>
                Shipment {shipment.id} · Dispatched {formatUtcTimestamp(shipment.dispatched_at)}
              </div>
            </div>
            <div className="row-actions">
              <Badge tone={shipment.status === "DISPATCHED" ? "warn" : "ok"} dot>
                {shipment.status}
              </Badge>
              <span className="badge b-neutral mono">Expected: {shipment.expected_qty}</span>
            </div>
          </div>
        </Card>
      )}

      {shipment && shipment.status !== "DISPATCHED" && !result && (
        <Callout title="Shipment Already Finalized" tone="warn">
          <p>
            This shipment currently has status <strong>{shipment.status}</strong> and cannot be
            accepted again.
          </p>
        </Callout>
      )}

      {result ? (
        <Card>
          <Callout
            title={
              result.summary.missing === 0
                ? "Shipment Accepted Completely"
                : "Shipment Accepted with Discrepancy"
            }
            tone={result.summary.missing === 0 && result.summary.rejected === 0 ? "ok" : "warn"}
          >
            <p>
              Reconciliation saved atomically. Inventory has been updated for accepted units.
            </p>
          </Callout>

          <div className="grid g-3 mb-16">
            <KPICard label="Accepted" value={result.summary.accepted} accent="green" />
            <KPICard label="Marked Missing" value={result.summary.missing} accent="red" />
            <KPICard label="Rejected Scans" value={result.summary.rejected} accent="gold" />
          </div>

          {result.rejected.length > 0 && (
            <div className="mb-16">
              <h4>Rejected Scans</h4>
              <ul>
                {result.rejected.map((rej) => (
                  <li key={`${rej.index}-${rej.reason}`} className="mono">
                    Scan #{rej.index + 1}: {rej.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <Link to={backRoute} className="btn btn-pri">
            Return to Shipments
          </Link>
        </Card>
      ) : (
        <Card>
          <ScannerInput
            id="accept-qr-scan"
            label={`Scan Received Labels (${scannedCodes.length} buffered / ${
              shipment?.expected_qty ?? "?"
            } expected)`}
            codes={scannedCodes}
            onChange={handleCodesChange}
            disabled={submitting || (shipment !== null && shipment.status !== "DISPATCHED")}
          />

          {missingCountPrompt !== null && (
            <div className="mt-24">
              <Callout title="Unscanned Units Detected" tone="warn">
                <p>
                  <strong>{missingCountPrompt}</strong> expected unit(s) were not scanned. If you
                  confirm now, those unscanned items will be marked <strong>MISSING</strong> and
                  held pending brand or admin resolution.
                </p>
                <div className="row-actions" style={{ marginTop: 10 }}>
                  <Button
                    variant="gold"
                    disabled={submitting}
                    onClick={() => void submitAcceptance(true)}
                  >
                    {submitting
                      ? "Submitting..."
                      : `Confirm & Accept With ${missingCountPrompt} Missing`}
                  </Button>
                  <Button variant="line" onClick={() => setMissingCountPrompt(null)}>
                    Keep Scanning
                  </Button>
                </div>
              </Callout>
            </div>
          )}

          <div className="row-actions mt-24">
            <Button
              variant="pri"
              disabled={submitting || (shipment !== null && shipment.status !== "DISPATCHED")}
              onClick={() => void submitAcceptance(false)}
            >
              {submitting ? "Reconciling..." : "Submit Acceptance"}
            </Button>
          </div>
        </Card>
      )}
    </PortalLayout>
  );
}
