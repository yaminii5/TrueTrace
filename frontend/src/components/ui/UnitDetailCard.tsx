import { TIER_LABELS, formatUtcTimestamp } from "../../lib/format";
import type { UnitDetailItem, UnitStatus } from "../../lib/types";
import { Badge, Button, Card, Timeline, type BadgeTone } from "./primitives";

export const UNIT_STATUS_TONE: Record<UnitStatus, BadgeTone> = {
  MANUFACTURED: "info",
  IN_TRANSIT: "warn",
  IN_CUSTODY: "ok",
  AT_RETAILER: "ok",
  SOLD: "neutral",
  MISSING: "bad",
  REVOKED: "bad",
};

export function UnitDetailCard({
  unit,
  canRevoke = false,
  onRevoke,
  onClose,
}: {
  unit: UnitDetailItem;
  canRevoke?: boolean;
  onRevoke?: () => void;
  onClose?: () => void;
}) {
  const formatActorLabel = (ev: UnitDetailItem["history"][number]): string => {
    if (ev.company_name) {
      const role = ev.company_type ? ` (${TIER_LABELS[ev.company_type]})` : "";
      const user = ev.actor_email ? ` · ${ev.actor_email}` : "";
      return `Actor: ${ev.company_name}${role}${user}`;
    }
    return `Actor: ${ev.actor_email ?? ev.actor_type}`;
  };

  const timelineItems = unit.history.map((ev) => ({
    id: ev.id,
    timestamp: formatUtcTimestamp(ev.created_at),
    title: `${ev.action} — ${ev.previous_status ?? "INIT"} → ${ev.new_status}`,
    subtitle: [
      formatActorLabel(ev),
      ev.reason ? `Reason: ${ev.reason}` : null,
      ev.shipment_id ? `Shipment: ${ev.shipment_id.slice(0, 8)}…` : null,
    ]
      .filter(Boolean)
      .join(" · "),
    flagged: ev.new_status === "REVOKED" || ev.new_status === "MISSING",
  }));

  return (
    <Card className="mb-16">
      <div className="flex-between" style={{ marginBottom: 14, flexWrap: "wrap", gap: 10 }}>
        <div>
          <h3>Unit Inspection</h3>
          <div className="mono muted" style={{ fontSize: 12 }}>
            {unit.id}
          </div>
        </div>
        <div className="row-actions">
          <Badge tone={UNIT_STATUS_TONE[unit.effective_status]} dot>
            {unit.effective_status}
          </Badge>
          {unit.expired && <Badge tone="warn">EXPIRED</Badge>}
          {canRevoke && unit.effective_status !== "REVOKED" && onRevoke && (
            <Button variant="danger" size="sm" onClick={onRevoke}>
              Revoke Unit
            </Button>
          )}
          {onClose && (
            <Button
              variant="line"
              size="sm"
              className="btn-close-x"
              aria-label="Close"
              onClick={onClose}
            >
              ✕
            </Button>
          )}
        </div>
      </div>

      <div className="form-grid" style={{ marginBottom: 18 }}>
        <div>
          <div className="muted" style={{ fontSize: 12 }}>
            Stored Status
          </div>
          <div>{unit.status}</div>
        </div>
        <div>
          <div className="muted" style={{ fontSize: 12 }}>
            Key Version
          </div>
          <div className="mono">v{unit.key_version}</div>
        </div>
        <div>
          <div className="muted" style={{ fontSize: 12 }}>
            Batch ID
          </div>
          <div className="mono">{unit.batch_id}</div>
        </div>
        <div>
          <div className="muted" style={{ fontSize: 12 }}>
            Current Holder
          </div>
          <div className={unit.current_holder_name ? undefined : "mono"}>
            {unit.current_holder_name ?? unit.current_holder_id}
          </div>
        </div>
        {unit.current_shipment_id && (
          <div>
            <div className="muted" style={{ fontSize: 12 }}>
              Current Shipment
            </div>
            <div className="mono">{unit.current_shipment_id}</div>
          </div>
        )}
        <div>
          <div className="muted" style={{ fontSize: 12 }}>
            Created At
          </div>
          <div>{formatUtcTimestamp(unit.created_at)}</div>
        </div>
      </div>

      <h4 style={{ marginBottom: 10 }}>Lifecycle History ({unit.history.length})</h4>
      {timelineItems.length > 0 ? (
        <Timeline items={timelineItems} />
      ) : (
        <p className="muted">No visible lifecycle events recorded yet for {TIER_LABELS.MANUFACTURER}.</p>
      )}
    </Card>
  );
}
