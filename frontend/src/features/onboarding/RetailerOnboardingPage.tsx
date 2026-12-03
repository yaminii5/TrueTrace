import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Button, Callout, DevOtpBanner, PubShell } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { OnboardingRetailerResponse, OtpRequestResponse } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";

export function RetailerOnboardingPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { handleSessionOnly } = useAuth();

  const [inviteToken, setInviteToken] = useState(searchParams.get("invite") ?? "");
  const [phone, setPhone] = useState("+91");
  const [otpMeta, setOtpMeta] = useState<OtpRequestResponse | null>(null);
  const [resendSeconds, setResendSeconds] = useState(0);

  const [otp, setOtp] = useState("");
  const [shopName, setShopName] = useState("");
  const [gstin, setGstin] = useState("");
  const [city, setCity] = useState("");
  const [stateName, setStateName] = useState("");

  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);

  useEffect(() => {
    if (resendSeconds <= 0) return;
    const timer = window.setTimeout(() => setResendSeconds((prev) => Math.max(0, prev - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [resendSeconds]);

  async function handleRequestOtp(ev?: FormEvent) {
    if (ev) ev.preventDefault();
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await apiRequest<OtpRequestResponse>("/api/v1/onboarding/otp", {
        method: "POST",
        skipAuth: true,
        body: {
          invite_token: inviteToken.trim(),
          phone: phone.trim(),
        },
      });
      setOtpMeta(resp);
      setResendSeconds(resp.resend_after);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleCompleteOnboarding(ev: FormEvent) {
    ev.preventDefault();
    if (!otpMeta) return;
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await apiRequest<OnboardingRetailerResponse>("/api/v1/onboarding/retailer", {
        method: "POST",
        skipAuth: true,
        body: {
          invite_token: inviteToken.trim(),
          otp_request_id: otpMeta.otp_request_id,
          otp: otp.trim(),
          shop_name: shopName.trim(),
          gstin: gstin.trim() ? gstin.trim().toUpperCase() : null,
          city: city.trim(),
          state: stateName.trim(),
        },
      });
      const target = await handleSessionOnly(resp.session);
      navigate(target, { replace: true });
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PubShell
      asideTitle="Partner Shop Onboarding"
      asideBody="Verify your shop mobile number with OTP to activate or link your Retailer account with the inviting brand."
    >
      <div>
        <h2>Retailer Self-Onboarding</h2>
        <p className="muted" style={{ marginBottom: 18 }}>
          Onboard a new retail outlet or link an existing shop account to another brand.
        </p>

        {feedback && (
          <Callout title="Onboarding Error" tone="bad">
            <p>{feedback.banner}</p>
          </Callout>
        )}

        {!otpMeta ? (
          <form onSubmit={handleRequestOtp}>
            <div className={`field ${feedback?.fields.invite_token ? "has-error" : ""}`}>
              <label htmlFor="onb-invite-token">
                Invite Token <span className="req">*</span>
              </label>
              <input
                id="onb-invite-token"
                type="text"
                value={inviteToken}
                onChange={(e) => setInviteToken(e.target.value)}
                placeholder="Paste invite token from URL"
                required
              />
              {feedback?.fields.invite_token && (
                <span className="field-error">{feedback.fields.invite_token}</span>
              )}
            </div>

            <div className={`field ${feedback?.fields.phone ? "has-error" : ""}`}>
              <label htmlFor="onb-phone">
                Owner Mobile Number (E.164) <span className="req">*</span>
              </label>
              <input
                id="onb-phone"
                type="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+919820001234"
                required
              />
              {feedback?.fields.phone && (
                <span className="field-error">{feedback.fields.phone}</span>
              )}
            </div>

            <Button type="submit" variant="pri" className="btn-full" disabled={busy}>
              {busy ? "Sending OTP..." : "Send Verification OTP"}
            </Button>
          </form>
        ) : (
          <form onSubmit={handleCompleteOnboarding}>
            <DevOtpBanner devOtp={otpMeta.dev_otp} onUseOtp={(code) => setOtp(code)} />

            <div className={`field ${feedback?.fields.otp ? "has-error" : ""}`}>
              <label htmlFor="onb-otp">
                6-Digit OTP <span className="req">*</span>
              </label>
              <input
                id="onb-otp"
                type="text"
                inputMode="numeric"
                value={otp}
                onChange={(e) => setOtp(e.target.value)}
                placeholder="123456"
                required
              />
              {feedback?.fields.otp && <span className="field-error">{feedback.fields.otp}</span>}
            </div>

            <div className={`field ${feedback?.fields.shop_name ? "has-error" : ""}`}>
              <label htmlFor="onb-shop-name">
                Shop / Business Name <span className="req">*</span>
              </label>
              <input
                id="onb-shop-name"
                type="text"
                value={shopName}
                onChange={(e) => setShopName(e.target.value)}
                placeholder="Metro Pharmacy & Store"
                required
              />
              {feedback?.fields.shop_name && (
                <span className="field-error">{feedback.fields.shop_name}</span>
              )}
            </div>

            <div className={`field ${feedback?.fields.gstin ? "has-error" : ""}`}>
              <label htmlFor="onb-gstin">GSTIN (Optional for sole proprietors)</label>
              <input
                id="onb-gstin"
                type="text"
                value={gstin}
                onChange={(e) => setGstin(e.target.value.toUpperCase())}
                placeholder="27ABCDE1234F1Z5"
              />
              {feedback?.fields.gstin && (
                <span className="field-error">{feedback.fields.gstin}</span>
              )}
            </div>

            <div className="form-grid">
              <div className={`field ${feedback?.fields.city ? "has-error" : ""}`}>
                <label htmlFor="onb-city">
                  City <span className="req">*</span>
                </label>
                <input
                  id="onb-city"
                  type="text"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  placeholder="Pune"
                  required
                />
                {feedback?.fields.city && <span className="field-error">{feedback.fields.city}</span>}
              </div>

              <div className={`field ${feedback?.fields.state ? "has-error" : ""}`}>
                <label htmlFor="onb-state">
                  State <span className="req">*</span>
                </label>
                <input
                  id="onb-state"
                  type="text"
                  value={stateName}
                  onChange={(e) => setStateName(e.target.value)}
                  placeholder="Maharashtra"
                  required
                />
                {feedback?.fields.state && (
                  <span className="field-error">{feedback.fields.state}</span>
                )}
              </div>
            </div>

            <div className="stack">
              <Button type="submit" variant="pri" className="btn-full" disabled={busy}>
                {busy ? "Activating..." : "Verify & Activate Shop"}
              </Button>
              <Button
                type="button"
                variant="line"
                className="btn-full"
                disabled={busy || resendSeconds > 0}
                onClick={() => handleRequestOtp()}
              >
                {resendSeconds > 0 ? `Resend OTP in ${resendSeconds}s` : "Resend OTP"}
              </Button>
            </div>
          </form>
        )}

        <div className="mt-16">
          <Link to="/login" className="muted" style={{ fontSize: 12.5 }}>
            ← Already onboarded? Sign in
          </Link>
        </div>
      </div>
    </PubShell>
  );
}
