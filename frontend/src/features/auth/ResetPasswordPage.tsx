import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Button, Callout, PubShell } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const initialToken = searchParams.get("token") ?? "";

  const [token, setToken] = useState(initialToken);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);

  async function handleSubmit(ev: FormEvent) {
    ev.preventDefault();
    setFeedback(null);

    if (newPassword.length < 12) {
      setFeedback({
        banner: "Password must be at least 12 characters long.",
        fields: { new_password: "Minimum 12 characters required." },
      });
      return;
    }
    if (newPassword !== confirmPassword) {
      setFeedback({
        banner: "Passwords do not match.",
        fields: { confirm_password: "Must match new password." },
      });
      return;
    }

    setBusy(true);
    try {
      await apiRequest<void>("/api/v1/auth/password/reset", {
        method: "POST",
        skipAuth: true,
        body: { token: token.trim(), new_password: newPassword },
      });
      setDone(true);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PubShell
      asideTitle="Set Strong Password"
      asideBody="Passwords must be at least 12 characters and avoid common breached credentials."
    >
      <div>
        <h2>Set Password &amp; Activate Account</h2>
        <p className="muted" style={{ marginBottom: 18 }}>
          Use your single-use invite or password reset token to set a new password.
        </p>

        {feedback && (
          <Callout title="Unable to Set Password" tone="bad">
            <p>{feedback.banner}</p>
          </Callout>
        )}

        {done ? (
          <div className="stack">
            <Callout title="Password Updated" tone="ok">
              <p>Your account credentials are active. Sign in with your email and new password.</p>
            </Callout>
            <Link to="/login" className="btn btn-pri btn-full">
              Go to Sign in
            </Link>
          </div>
        ) : (
          <form onSubmit={handleSubmit}>
            <div className={`field ${feedback?.fields.token ? "has-error" : ""}`}>
              <label htmlFor="reset-token">
                Invite / Reset Token <span className="req">*</span>
              </label>
              <input
                id="reset-token"
                type="text"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste token from invite URL"
                required
              />
              {feedback?.fields.token && <span className="field-error">{feedback.fields.token}</span>}
            </div>

            <div className={`field ${feedback?.fields.new_password ? "has-error" : ""}`}>
              <label htmlFor="reset-new-password">
                New Password <span className="req">*</span>
              </label>
              <input
                id="reset-new-password"
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Minimum 12 characters"
                required
              />
              {feedback?.fields.new_password && (
                <span className="field-error">{feedback.fields.new_password}</span>
              )}
            </div>

            <div className={`field ${feedback?.fields.confirm_password ? "has-error" : ""}`}>
              <label htmlFor="reset-confirm-password">
                Confirm Password <span className="req">*</span>
              </label>
              <input
                id="reset-confirm-password"
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Repeat new password"
                required
              />
              {feedback?.fields.confirm_password && (
                <span className="field-error">{feedback.fields.confirm_password}</span>
              )}
            </div>

            <Button type="submit" variant="pri" className="btn-full" disabled={busy}>
              {busy ? "Saving..." : "Set Password"}
            </Button>
          </form>
        )}

        <div className="mt-16">
          <Link to="/login" className="muted" style={{ fontSize: 12.5 }}>
            ← Back to Sign in
          </Link>
        </div>
      </div>
    </PubShell>
  );
}
