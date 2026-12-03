import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Button, Callout, PubShell } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);

  async function handleSubmit(ev: FormEvent) {
    ev.preventDefault();
    setBusy(true);
    setFeedback(null);
    try {
      await apiRequest("/api/v1/auth/password/forgot", {
        method: "POST",
        skipAuth: true,
        body: { email: email.trim() },
      });
      setSubmitted(true);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PubShell
      asideTitle="Reset Your Access"
      asideBody="Request a single-use password reset token delivered through the configured mail provider."
    >
      <div>
        <h2>Forgot Password</h2>
        <p className="muted" style={{ marginBottom: 18 }}>
          Enter your work email address to receive password reset instructions.
        </p>

        {feedback && (
          <Callout title="Request Failed" tone="bad">
            <p>{feedback.banner}</p>
          </Callout>
        )}

        {submitted ? (
          <Callout title="Check Your Email" tone="ok">
            <p>
              If an account exists for <strong>{email}</strong>, a password reset link has been
              issued. In local dev mode, check the backend console log for the link.
            </p>
          </Callout>
        ) : (
          <form onSubmit={handleSubmit}>
            <div className={`field ${feedback?.fields.email ? "has-error" : ""}`}>
              <label htmlFor="forgot-email">
                Work Email <span className="req">*</span>
              </label>
              <input
                id="forgot-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.example"
                required
              />
              {feedback?.fields.email && <span className="field-error">{feedback.fields.email}</span>}
            </div>

            <Button type="submit" variant="pri" className="btn-full" disabled={busy}>
              {busy ? "Submitting..." : "Send Reset Link"}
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
