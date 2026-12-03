import { Button } from "./primitives";

export function DevOtpBanner({
  devOtp,
  onUseOtp,
}: {
  devOtp: string | null | undefined;
  onUseOtp: (code: string) => void;
}) {
  if (!devOtp) {
    return null;
  }
  return (
    <div className="dev-otp-box" data-testid="dev-otp-banner">
      <div>
        <div className="dev-otp-label">Dev Mode OTP Preview</div>
        <div className="dev-otp-code">{devOtp}</div>
      </div>
      <Button variant="gold" size="sm" onClick={() => onUseOtp(devOtp)}>
        Fill OTP
      </Button>
    </div>
  );
}
