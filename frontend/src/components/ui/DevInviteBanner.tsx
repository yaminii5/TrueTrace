import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "./primitives";

export function DevInviteBanner({
  inviteUrl,
  label = "Dev Mode Activation Link",
  onDismiss,
}: {
  inviteUrl: string | null | undefined;
  label?: string;
  onDismiss?: () => void;
}) {
  const [copied, setCopied] = useState(false);

  if (!inviteUrl) {
    return null;
  }

  let relativePath: string | null = null;
  try {
    const parsed = new URL(inviteUrl);
    relativePath = `${parsed.pathname}${parsed.search}`;
  } catch {
    if (inviteUrl.startsWith("/")) {
      relativePath = inviteUrl;
    }
  }

  async function handleCopy() {
    if (!inviteUrl) return;
    try {
      await navigator.clipboard.writeText(inviteUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="dev-otp-box" data-testid="dev-invite-banner">
      <div style={{ minWidth: 0, flex: 1 }}>
        <div className="dev-otp-label">{label}</div>
        <div className="mono" style={{ fontSize: 12.5, wordBreak: "break-all", marginTop: 4 }}>
          {inviteUrl}
        </div>
      </div>
      <div className="row-actions">
        <Button variant="gold" size="sm" onClick={() => void handleCopy()}>
          {copied ? "Copied!" : "Copy Invite URL"}
        </Button>
        {relativePath && (
          <Link to={relativePath} className="btn btn-line btn-sm">
            Open Activation Page
          </Link>
        )}
        {onDismiss && (
          <Button variant="line" size="sm" onClick={onDismiss}>
            Dismiss
          </Button>
        )}
      </div>
    </div>
  );
}
