(function () {
  var card = document.getElementById("pe-cdp-capture-card");
  if (!card) return;

  var startBtn = document.getElementById("pe-cdp-start-btn");
  var snapBtn = document.getElementById("pe-cdp-snap-btn");
  var stopBtn = document.getElementById("pe-cdp-stop-btn");
  var stage = document.getElementById("pe-cdp-stage");
  var video = document.getElementById("pe-cdp-video");
  var qualityPill = document.getElementById("pe-cdp-quality");
  var statusBox = document.getElementById("pe-cdp-result");

  var unitId = card.getAttribute("data-unit-id") || "";
  var verifyUrl = card.getAttribute("data-verify-url") || window.location.href;
  var embeddingProfile = card.getAttribute("data-embedding-profile") || "A0";
  var printerProfileId = card.getAttribute("data-printer-profile") || "LASER_600DPI_20MM";

  var stream = null;
  var qualityTimer = null;
  var busy = false;

  function showStatus(tone, heading, text) {
    if (!statusBox) return;
    statusBox.className = "vf-cdp-result " + tone;
    statusBox.innerHTML = "";
    var strong = document.createElement("strong");
    strong.textContent = heading;
    var p = document.createElement("p");
    p.textContent = text;
    statusBox.appendChild(strong);
    statusBox.appendChild(p);
    statusBox.hidden = false;
  }

  function stopCamera() {
    if (qualityTimer !== null) {
      window.clearInterval(qualityTimer);
      qualityTimer = null;
    }
    if (stream) {
      stream.getTracks().forEach(function (t) {
        t.stop();
      });
      stream = null;
    }
    if (video) {
      video.srcObject = null;
    }
    if (stage) stage.hidden = true;
    if (startBtn) startBtn.hidden = false;
    if (snapBtn) snapBtn.hidden = true;
    if (stopBtn) stopBtn.hidden = true;
  }

  function measureFrameQuality(canvas) {
    var w = canvas.width;
    var h = canvas.height;
    var ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx || w < 32 || h < 32) return { blurVar: 0, glareRatio: 1 };
    var data = ctx.getImageData(0, 0, w, h).data;
    var gray = new Uint8Array(w * h);
    var whiteCount = 0;
    for (var i = 0; i < w * h; i++) {
      var idx = i * 4;
      var l = (data[idx] * 77 + data[idx + 1] * 150 + data[idx + 2] * 29) >> 8;
      gray[i] = l;
      if (l >= 248) whiteCount++;
    }
    var sum = 0;
    var sumSq = 0;
    var count = 0;
    for (var y = 1; y < h - 1; y += 2) {
      var rc = y * w;
      for (var x = 1; x < w - 1; x += 2) {
        var c = rc + x;
        var lap = gray[c - w] + gray[c + w] + gray[c - 1] + gray[c + 1] - 4 * gray[c];
        sum += lap;
        sumSq += lap * lap;
        count++;
      }
    }
    var mean = count > 0 ? sum / count : 0;
    var blurVar = count > 0 ? Math.max(0, sumSq / count - mean * mean) : 0;
    return { blurVar: blurVar, glareRatio: whiteCount / (w * h) };
  }

  function updateLiveQuality() {
    if (!video || !qualityPill || video.readyState < 2) return;
    var probe = document.createElement("canvas");
    probe.width = 160;
    probe.height = 160;
    var pCtx = probe.getContext("2d", { willReadFrequently: true });
    if (!pCtx) return;
    var side = Math.min(video.videoWidth, video.videoHeight) * 0.7;
    var sx = (video.videoWidth - side) / 2;
    var sy = (video.videoHeight - side) / 2;
    pCtx.drawImage(video, sx, sy, side, side, 0, 0, 160, 160);
    var q = measureFrameQuality(probe);

    if (q.glareRatio > 0.85) {
      qualityPill.textContent = "Too bright — tilt away from glare";
      qualityPill.className = "vf-cdp-pill warn";
    } else if (q.blurVar < 25) {
      qualityPill.textContent = "Hold steady — focus soft";
      qualityPill.className = "vf-cdp-pill warn";
    } else {
      qualityPill.textContent = "Focus & lighting look good";
      qualityPill.className = "vf-cdp-pill ok";
    }
  }

  function captureSharpestCropBlob() {
    return new Promise(function (resolve, reject) {
      if (!video || video.readyState < 2) {
        reject(new Error("Camera not ready"));
        return;
      }
      var bestScore = -1;
      var bestCanvas = null;
      var attempts = 0;

      function grab() {
        var side = Math.min(video.videoWidth, video.videoHeight) * 0.72;
        var sx = (video.videoWidth - side) / 2;
        var sy = (video.videoHeight - side) / 2;
        var targetSize = Math.min(640, Math.max(240, Math.round(side)));
        var canvas = document.createElement("canvas");
        canvas.width = targetSize;
        canvas.height = targetSize;
        var ctx = canvas.getContext("2d", { willReadFrequently: true });
        if (ctx) {
          ctx.drawImage(video, sx, sy, side, side, 0, 0, targetSize, targetSize);
          var q = measureFrameQuality(canvas);
          if (q.blurVar > bestScore) {
            bestScore = q.blurVar;
            bestCanvas = canvas;
          }
        }
        attempts++;
        if (attempts < 3) {
          window.setTimeout(grab, 120);
          return;
        }
        if (!bestCanvas) {
          reject(new Error("Could not capture frame"));
          return;
        }
        bestCanvas.toBlob(
          function (blob) {
            if (!blob) reject(new Error("Image encoding failed"));
            else resolve(blob);
          },
          "image/png"
        );
      }
      grab();
    });
  }

  async function startCamera() {
    if (embeddingProfile === "A0" || !unitId) {
      showStatus(
        "warn",
        "Identity-only label",
        "This label uses a standard control QR (no optical microtexture enrolled). The digital identity check above still applies."
      );
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showStatus(
        "warn",
        "Camera unavailable",
        "Your browser does not allow live camera capture here. You can still rely on the digital identity check above."
      );
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      if (video) {
        video.srcObject = stream;
        await video.play();
      }
      if (stage) stage.hidden = false;
      if (startBtn) startBtn.hidden = true;
      if (snapBtn) snapBtn.hidden = false;
      if (stopBtn) stopBtn.hidden = false;
      if (statusBox) statusBox.hidden = true;
      qualityTimer = window.setInterval(updateLiveQuality, 300);
    } catch (_err) {
      stopCamera();
      showStatus(
        "warn",
        "Camera permission denied",
        "Physical label check was skipped. Your digital identity verification above remains valid."
      );
    }
  }

  async function submitCapture() {
    if (busy) return;
    busy = true;
    if (snapBtn) snapBtn.disabled = true;
    showStatus("warn", "Analyzing label texture...", "Holding frame and comparing against approved reference.");

    try {
      var blob = await captureSharpestCropBlob();
      stopCamera();

      var sessResp = await fetch("/api/v1/public/verification-sessions", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          verify_url: verifyUrl,
          unit_id: unitId,
          embedding_profile: embeddingProfile,
          printer_profile_id: printerProfileId,
        }),
      });
      if (!sessResp.ok) throw new Error("Session creation failed");
      var sessData = await sessResp.json();

      var capResp = await fetch(
        "/api/v1/public/verification-sessions/" + encodeURIComponent(sessData.session_id) + "/capture",
        {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "image/png" },
          body: blob,
        }
      );
      if (!capResp.ok) throw new Error("Optical check failed");
      var result = await capResp.json();

      if (result.verdict === "LABEL_CHECK_PASSED") {
        showStatus(
          "ok",
          "Label check passed",
          "Captured label is consistent with the approved reference profile. (Note: this checks the label, not the contents inside.)"
        );
      } else if (result.verdict === "SUSPECTED_COPY") {
        showStatus(
          "bad",
          "Suspected copy",
          "Captured label differs materially from the approved reference. Please contact the manufacturer or report an issue below."
        );
      } else {
        showStatus(
          "warn",
          "Inconclusive",
          "Image quality or lighting was not sufficient to verify the microtexture. Retry in bright, even light or rely on the identity check above."
        );
      }
    } catch (_err) {
      stopCamera();
      showStatus(
        "warn",
        "Check unavailable",
        "Could not complete the physical label check right now. Please try again later."
      );
    } finally {
      busy = false;
      if (snapBtn) snapBtn.disabled = false;
    }
  }

  if (startBtn) startBtn.addEventListener("click", startCamera);
  if (snapBtn) snapBtn.addEventListener("click", submitCapture);
  if (stopBtn) stopBtn.addEventListener("click", stopCamera);
  window.addEventListener("pagehide", stopCamera);
})();
