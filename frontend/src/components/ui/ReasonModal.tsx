import { useState, type FormEvent } from "react";
import { Button, Callout } from "./primitives";
import { extractProblemFeedback } from "../../lib/formErrors";

export interface ReasonModalProps {
  title: string;
  description: string;
  confirmLabel: string;
  confirmVariant?: "pri" | "danger" | "gold";
  placeholder?: string;
  onCancel: () => void;
  onConfirm: (reason: string) => Promise<void>;
}

export function ReasonModal({
  title,
  description,
  confirmLabel,
  confirmVariant = "pri",
  placeholder = "Enter an explicit audit reason...",
  onCancel,
  onConfirm,
}: ReasonModalProps) {
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleSubmit(ev: FormEvent) {
    ev.preventDefault();
    const trimmed = reason.trim();
    if (!trimmed) {
      setErrorMsg("An audit reason is required.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await onConfirm(trimmed);
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label={title}>
      <div className="modal-card">
        <h3>{title}</h3>
        <p className="muted" style={{ marginBottom: 14 }}>
          {description}
        </p>
        {errorMsg && <Callout title="Action Failed" tone="bad"><p>{errorMsg}</p></Callout>}
        <form onSubmit={handleSubmit}>
          <div className={`field ${errorMsg ? "has-error" : ""}`}>
            <label htmlFor="audit-reason-input">
              Audit Reason <span className="req">*</span>
            </label>
            <textarea
              id="audit-reason-input"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={placeholder}
              rows={3}
              required
            />
          </div>
          <div className="row-actions" style={{ justifyContent: "flex-end" }}>
            <Button variant="line" onClick={onCancel} disabled={submitting}>
              Cancel
            </Button>
            <Button variant={confirmVariant} type="submit" disabled={submitting}>
              {submitting ? "Saving..." : confirmLabel}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
