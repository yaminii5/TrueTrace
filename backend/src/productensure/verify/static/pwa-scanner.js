(function () {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/app/sw.js", { scope: "/app/" }).catch(function () {});
  }

  var toggleCamBtn = document.getElementById("pwa-cam-btn");
  var videoEl = document.getElementById("pwa-video");
  var hintEl = document.getElementById("pwa-cam-hint");
  var manualForm = document.getElementById("pwa-manual-form");
  var manualInput = document.getElementById("pwa-qr-input");
  var verifyBtn = document.getElementById("pwa-verify-btn");
  var resultWrap = document.getElementById("pwa-result");

  var stream = null;
  var rafId = null;
  var canvas = document.createElement("canvas");
  var lastQualityMsgAt = 0;
  var decoding = false;

  function renderResult(data, scannedCode) {
    resultWrap.classList.remove("hidden");
    resultWrap.innerHTML = "";

    var tone = "warn";
    if (data.scan_result === "VERIFIED") tone = "ok";
    else if (data.scan_result === "INVALID" || data.scan_result === "REVOKED") tone = "bad";

    var banner = document.createElement("div");
    banner.className = "vf-banner " + tone;
    var p = document.createElement("p");
    p.className = "vf-banner-msg";
    p.textContent = data.message;
    banner.appendChild(p);

    if (data.label) {
      var pill = document.createElement("span");
      pill.className = "vf-pill";
      pill.textContent = data.label === "SOLD" ? "SOLD" : "IN STOCK";
      banner.appendChild(pill);
    }
    resultWrap.appendChild(banner);

    if (data.product && data.batch) {
      var card = document.createElement("div");
      card.className = "vf-card";
      var head = document.createElement("div");
      head.className = "vf-card-head";
      head.textContent = "Product Label Details";
      card.appendChild(head);

      var body = document.createElement("div");
      body.className = "vf-card-body";
      var list = document.createElement("div");
      list.className = "vf-kv-list";

      var rows = [
        ["Brand", data.product.brand_name],
        ["Product", data.product.name],
        ["Category", data.product.category],
        ["Pack Size", data.product.pack_size || "—"],
        ["MRP", "INR " + data.product.mrp],
        ["Batch No.", data.batch.batch_number],
        ["Mfg Date", data.batch.mfg_date],
        ["Exp Date", data.batch.exp_date],
        ["Helpline", data.product.consumer_helpline || "—"],
      ];
      rows.forEach(function (pair) {
        var row = document.createElement("div");
        row.className = "vf-kv";
        var k = document.createElement("span");
        k.className = "vf-k";
        k.textContent = pair[0];
        var v = document.createElement("span");
        v.className = "vf-v";
        v.textContent = pair[1];
        row.appendChild(k);
        row.appendChild(v);
        list.appendChild(row);
      });
      body.appendChild(list);
      card.appendChild(body);
      resultWrap.appendChild(card);
    }

    var repLink = document.createElement("a");
    repLink.className = "vf-btn vf-btn-line";
    repLink.href = "/report?code=" + encodeURIComponent(scannedCode || "");
    repLink.textContent = "Report an Issue";
    resultWrap.appendChild(repLink);
  }

  function submitVerify(qrCode) {
    if (!qrCode) return;
    verifyBtn.disabled = true;
    fetch("/api/v1/verify", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ qr_code: qrCode }),
    })
      .then(function (res) {
        return res.json();
      })
      .then(function (data) {
        verifyBtn.disabled = false;
        if (data && data.scan_result) {
          renderResult(data, qrCode);
        }
      })
      .catch(function () {
        verifyBtn.disabled = false;
      });
  }

  // Client-only blur/brightness score (0.0-1.0); never uploaded or used if decode succeeded.
  function computeClientQualityScore(video) {
    var w = 96;
    var h = 96;
    canvas.width = w;
    canvas.height = h;
    var ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return 0.7;
    ctx.drawImage(video, 0, 0, w, h);
    var img = ctx.getImageData(0, 0, w, h).data;
    var sum = 0;
    var edgeAcc = 0;
    var gray = new Float32Array(w * h);
    for (var i = 0, p = 0; i < img.length; i += 4, p += 1) {
      var lum = 0.299 * img[i] + 0.587 * img[i + 1] + 0.114 * img[i + 2];
      gray[p] = lum;
      sum += lum;
    }
    var mean = sum / (w * h);
    for (var y = 1; y < h - 1; y += 1) {
      for (var x = 1; x < w - 1; x += 1) {
        var idx = y * w + x;
        var lap = Math.abs(
          4 * gray[idx] - gray[idx - 1] - gray[idx + 1] - gray[idx - w] - gray[idx + w],
        );
        edgeAcc += lap;
      }
    }
    var avgEdge = edgeAcc / ((w - 2) * (h - 2));
    var brightnessOk = mean >= 35 && mean <= 235 ? 1.0 : 0.35;
    var sharpness = Math.min(1.0, avgEdge / 22.0);
    return Math.min(brightnessOk, sharpness);
  }

  function stopCamera() {
    decoding = false;
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    if (stream) {
      stream.getTracks().forEach(function (t) {
        t.stop();
      });
      stream = null;
    }
    videoEl.classList.add("hidden");
    toggleCamBtn.textContent = "Start Camera Scanner";
  }

  if (toggleCamBtn) {
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toggleCamBtn.classList.add("hidden");
      hintEl.textContent = "Camera auto-detection unavailable on this browser. Paste QR code below.";
    } else {
      toggleCamBtn.addEventListener("click", function () {
        if (stream) {
          stopCamera();
          return;
        }
        hintEl.textContent = "Starting camera...";
        navigator.mediaDevices
          .getUserMedia({ video: { facingMode: "environment" } })
          .then(function (mediaStream) {
            stream = mediaStream;
            videoEl.srcObject = mediaStream;
            videoEl.classList.remove("hidden");
            toggleCamBtn.textContent = "Stop Camera";
            decoding = true;
            return videoEl.play();
          })
          .then(function () {
            var detector = new window.BarcodeDetector({ formats: ["qr_code"] });
            var loop = function () {
              if (!decoding) return;
              if (videoEl.readyState >= 2) {
                detector
                  .detect(videoEl)
                  .then(function (codes) {
                    if (codes && codes.length > 0 && codes[0].rawValue) {
                      var val = codes[0].rawValue.trim();
                      stopCamera();
                      manualInput.value = val;
                      hintEl.textContent = "QR decoded and verified.";
                      submitVerify(val);
                      return;
                    }
                    var nowMs = Date.now();
                    if (nowMs - lastQualityMsgAt > 1500) {
                      lastQualityMsgAt = nowMs;
                      var score = computeClientQualityScore(videoEl);
                      hintEl.textContent =
                        score < 0.5
                          ? "Image too blurry. Please hold still and rescan."
                          : "QR not detected. Please try again.";
                    }
                    rafId = requestAnimationFrame(loop);
                  })
                  .catch(function () {
                    rafId = requestAnimationFrame(loop);
                  });
              } else {
                rafId = requestAnimationFrame(loop);
              }
            };
            rafId = requestAnimationFrame(loop);
          })
          .catch(function () {
            stopCamera();
            hintEl.textContent = "Camera permission denied. Paste QR payload below.";
          });
      });
    }
  }

  if (manualForm) {
    manualForm.addEventListener("submit", function (ev) {
      ev.preventDefault();
      submitVerify(manualInput.value.trim());
    });
  }
})();
