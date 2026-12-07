(function () {
  var otpForm = document.getElementById("report-otp-form");
  var submitForm = document.getElementById("report-submit-form");
  var phoneInput = document.getElementById("rp-phone");
  var otpReqInput = document.getElementById("rp-otp-request-id");
  var otpInput = document.getElementById("rp-otp");
  var qrInput = document.getElementById("rp-qr");
  var descInput = document.getElementById("rp-desc");
  var sendOtpBtn = document.getElementById("rp-send-otp-btn");
  var submitBtn = document.getElementById("rp-submit-btn");
  var statusBox = document.getElementById("rp-status");
  var devOtpBox = document.getElementById("rp-dev-otp");
  var cooldownLabel = document.getElementById("rp-cooldown");

  if (!otpForm || !submitForm) return;

  var cooldownTimer = null;

  function showStatus(msg, tone) {
    statusBox.className = "vf-banner " + (tone || "warn");
    statusBox.innerHTML = "";
    var p = document.createElement("p");
    p.className = "vf-banner-msg";
    p.textContent = msg;
    statusBox.appendChild(p);
    statusBox.classList.remove("hidden");
  }

  function startCooldown(seconds) {
    if (cooldownTimer !== null) clearInterval(cooldownTimer);
    var left = seconds;
    sendOtpBtn.disabled = true;
    cooldownLabel.textContent = "Resend available in " + left + "s";
    cooldownTimer = window.setInterval(function () {
      left -= 1;
      if (left <= 0) {
        clearInterval(cooldownTimer);
        cooldownTimer = null;
        sendOtpBtn.disabled = false;
        cooldownLabel.textContent = "";
      } else {
        cooldownLabel.textContent = "Resend available in " + left + "s";
      }
    }, 1000);
  }

  otpForm.addEventListener("submit", function (ev) {
    ev.preventDefault();
    statusBox.classList.add("hidden");
    sendOtpBtn.disabled = true;

    fetch("/api/v1/fraud-reports/otp", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone: phoneInput.value.trim() }),
    })
      .then(function (res) {
        return res.json().then(function (data) {
          return { ok: res.ok, data: data };
        });
      })
      .then(function (out) {
        if (!out.ok) {
          sendOtpBtn.disabled = false;
          showStatus(out.data.detail || "Unable to send OTP.", "bad");
          return;
        }
        otpReqInput.value = out.data.otp_request_id;
        submitForm.classList.remove("hidden");
        startCooldown(out.data.resend_after || 60);
        if (out.data.dev_otp) {
          devOtpBox.textContent = "Dev Mode OTP: " + out.data.dev_otp;
          devOtpBox.classList.remove("hidden");
          otpInput.value = out.data.dev_otp;
        }
        showStatus("6-digit verification OTP sent to your mobile number.", "ok");
      })
      .catch(function () {
        sendOtpBtn.disabled = false;
        showStatus("Network error while sending OTP.", "bad");
      });
  });

  submitForm.addEventListener("submit", function (ev) {
    ev.preventDefault();
    statusBox.classList.add("hidden");
    submitBtn.disabled = true;

    var payload = {
      otp_request_id: otpReqInput.value,
      otp: otpInput.value.trim(),
      description: descInput.value.trim(),
    };
    var qrVal = qrInput.value.trim();
    if (qrVal) payload.qr_code = qrVal;

    fetch("/api/v1/fraud-reports", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        return res.json().then(function (data) {
          return { ok: res.ok, data: data };
        });
      })
      .then(function (out) {
        submitBtn.disabled = false;
        if (!out.ok) {
          showStatus(out.data.detail || "Unable to submit fraud report.", "bad");
          return;
        }
        showStatus(
          "Report submitted (" + out.data.status + "). Reference ID: " + out.data.id,
          "ok",
        );
      })
      .catch(function () {
        submitBtn.disabled = false;
        showStatus("Network error while submitting report.", "bad");
      });
  });
})();
