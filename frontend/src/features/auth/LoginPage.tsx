import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { Button, Callout, DevOtpBanner, PubShell } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { LoginResponse, OtpRequestResponse } from "../../lib/types";
import { resolveHomeRoute, useAuth } from "./AuthContext";

type LoginTab = "password" | "otp";

export function LoginPage() {
  const { me, handleLoginSuccess } = useAuth();
  const navigate = useNavigate();

  const [tab, setTab] = useState<LoginTab>("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [phone, setPhone] = useState("+91");
  const [otp, setOtp] = useState("");
  const [otpMeta, setOtpMeta] = useState<OtpRequestResponse | null>(null);
  const [resendSeconds, setResendSeconds] = useState(0);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);

  useEffect(() => {
    if (resendSeconds <= 0) return;
    const timer = window.setTimeout(() => setResendSeconds((prev) => Math.max(0, prev - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [resendSeconds]);

  if (me) {
    return <Navigate to={resolveHomeRoute(me)} replace />;
  }

  function switchTab(next: LoginTab) {
    setTab(next);
    setFeedback(null);
  }

  async function handlePasswordSubmit(ev: FormEvent) {
    ev.preventDefault();
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await apiRequest<LoginResponse>("/api/v1/auth/login", {
        method: "POST",
        skipAuth: true,
        body: { email: email.trim(), password },
      });
      const target = await handleLoginSuccess(resp);
      navigate(target, { replace: true });
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleOtpRequest(ev?: FormEvent) {
    if (ev) ev.preventDefault();
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await apiRequest<OtpRequestResponse>("/api/v1/auth/otp/request", {
        method: "POST",
        skipAuth: true,
        body: { phone: phone.trim() },
      });
      setOtpMeta(resp);
      setResendSeconds(resp.resend_after);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleOtpVerify(ev: FormEvent) {
    ev.preventDefault();
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await apiRequest<LoginResponse>("/api/v1/auth/otp/verify", {
        method: "POST",
        skipAuth: true,
        body: { phone: phone.trim(), otp: otp.trim() },
      });
      const target = await handleLoginSuccess(resp);
      navigate(target, { replace: true });
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PubShell
      asideTitle="ProductEnsure Custody & Verification"
      asideBody="Cryptographic unit traceability from Manufacturer production through Distributor, Supplier, Dealer, and Retailer POS to consumer verification."
    >
      <div>
        <h2>Sign in to ProductEnsure</h2>
        <p className="muted" style={{ marginBottom: 18 }}>
          Access your organization workspace or Platform Operations portal.
        </p>

        <div className="tabs" role="tablist" aria-label="Sign-in method">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "password"}
            className={`tab ${tab === "password" ? "active" : ""}`}
            onClick={() => switchTab("password")}
          >
            Email &amp; Password
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "otp"}
            className={`tab ${tab === "otp" ? "active" : ""}`}
            onClick={() => switchTab("otp")}
          >
            Mobile OTP
          </button>
        </div>

        {feedback && (
          <Callout title="Sign-in Error" tone="bad">
            <p>{feedback.banner}</p>
          </Callout>
        )}

        {tab === "password" ? (
          <form onSubmit={handlePasswordSubmit}>
            <div className={`field ${feedback?.fields.email ? "has-error" : ""}`}>
              <label htmlFor="login-email">
                Work Email <span className="req">*</span>
              </label>
              <input
                id="login-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.example"
                required
              />
              {feedback?.fields.email && <span className="field-error">{feedback.fields.email}</span>}
            </div>

            <div className={`field ${feedback?.fields.password ? "has-error" : ""}`}>
              <label htmlFor="login-password">
                Password <span className="req">*</span>
              </label>
              <input
                id="login-password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter your password"
                required
              />
              {feedback?.fields.password && (
                <span className="field-error">{feedback.fields.password}</span>
              )}
            </div>

            <div className="flex-between" style={{ marginBottom: 16 }}>
              <Link to="/forgot-password" className="muted" style={{ fontSize: 12.5 }}>
                Forgot password?
              </Link>
              <Link to="/onboarding" className="muted" style={{ fontSize: 12.5 }}>
                Retailer Invite?
              </Link>
            </div>

            <Button type="submit" variant="pri" className="btn-full" disabled={busy}>
              {busy ? "Signing in..." : "Sign in"}
            </Button>
          </form>
        ) : (
          <div>
            <form onSubmit={otpMeta ? handleOtpVerify : handleOtpRequest}>
              <div className={`field ${feedback?.fields.phone ? "has-error" : ""}`}>
                <label htmlFor="login-phone">
                  Mobile Number (E.164) <span className="req">*</span>
                </label>
                <input
                  id="login-phone"
                  type="tel"
                  autoComplete="tel"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+919820000001"
                  required
                />
                <span className="hint">Include country code, e.g. +919820000001</span>
                {feedback?.fields.phone && (
                  <span className="field-error">{feedback.fields.phone}</span>
                )}
              </div>

              {otpMeta && (
                <>
                  <DevOtpBanner devOtp={otpMeta.dev_otp} onUseOtp={(code) => setOtp(code)} />

                  <div className={`field ${feedback?.fields.otp ? "has-error" : ""}`}>
                    <label htmlFor="login-otp">
                      6-Digit OTP <span className="req">*</span>
                    </label>
                    <input
                      id="login-otp"
                      type="text"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      value={otp}
                      onChange={(e) => setOtp(e.target.value)}
                      placeholder="123456"
                      required
                    />
                    {feedback?.fields.otp && (
                      <span className="field-error">{feedback.fields.otp}</span>
                    )}
                  </div>
                </>
              )}

              <div className="stack">
                <Button type="submit" variant="pri" className="btn-full" disabled={busy}>
                  {busy
                    ? "Please wait..."
                    : otpMeta
                      ? "Verify & Sign in"
                      : "Send OTP"}
                </Button>
                {otpMeta && (
                  <Button
                    type="button"
                    variant="line"
                    className="btn-full"
                    disabled={busy || resendSeconds > 0}
                    onClick={() => handleOtpRequest()}
                  >
                    {resendSeconds > 0 ? `Resend OTP in ${resendSeconds}s` : "Resend OTP"}
                  </Button>
                )}
              </div>
            </form>
          </div>
        )}
      </div>
    </PubShell>
  );
}
