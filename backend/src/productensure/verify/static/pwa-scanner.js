(function () {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/app/sw.js", { scope: "/app/" }).catch(function () {});
  }

  var HISTORY_KEY = "pe_verify_recent_scans";
  var MAX_HISTORY = 8;

  var toggleCamBtn = document.getElementById("pwa-cam-btn");
  var toggleCamLabel = document.getElementById("pwa-cam-btn-label");
  var camControlsEl = document.getElementById("pwa-cam-controls");
  var flipBtn = document.getElementById("pwa-flip-btn");
  var torchBtn = document.getElementById("pwa-torch-btn");
  var photoBtn = document.getElementById("pwa-photo-btn");
  var photoInput = document.getElementById("pwa-photo-input");
  var videoEl = document.getElementById("pwa-video");
  var hintEl = document.getElementById("pwa-cam-hint");
  var manualForm = document.getElementById("pwa-manual-form");
  var manualInput = document.getElementById("pwa-qr-input");
  var verifyBtn = document.getElementById("pwa-verify-btn");
  var verifyBtnLabel = document.getElementById("pwa-verify-btn-label");
  var resultWrap = document.getElementById("pwa-result");
  var historyCard = document.getElementById("pwa-history-card");
  var historyList = document.getElementById("pwa-history-list");
  var historyCount = document.getElementById("pwa-history-count");
  var historyClearBtn = document.getElementById("pwa-history-clear");

  var stream = null;
  var rafId = null;
  var canvas = document.createElement("canvas");
  var scanCanvas = document.createElement("canvas");
  var lastQualityMsgAt = 0;
  var lastScanAt = 0;
  var decoding = false;
  var facingMode = "environment";
  var torchOn = false;
  var nativeDetector =
    "BarcodeDetector" in window ? new window.BarcodeDetector({ formats: ["qr_code"] }) : null;

  function setCamLabel(text) {
    if (toggleCamLabel) {
      toggleCamLabel.textContent = text;
    } else if (toggleCamBtn) {
      toggleCamBtn.textContent = text;
    }
  }

  function setVerifyBusy(busy) {
    if (!verifyBtn) return;
    verifyBtn.disabled = busy;
    if (verifyBtnLabel) {
      verifyBtnLabel.textContent = busy ? "Verifying..." : "Verify QR Code";
    } else {
      verifyBtn.textContent = busy ? "Verifying..." : "Verify QR Code";
    }
  }

  function loadHistory() {
    try {
      var raw = window.localStorage.getItem(HISTORY_KEY);
      if (!raw) return [];
      var parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch (e) {
      return [];
    }
  }

  function saveHistory(items) {
    try {
      window.localStorage.setItem(HISTORY_KEY, JSON.stringify(items));
    } catch (e) {
      // Ignore storage quota errors
    }
  }

  function maskCode(code) {
    var s = (code || "").trim();
    if (s.length <= 18) return s;
    return s.slice(0, 10) + "..." + s.slice(-6);
  }

  function formatScanTime(iso) {
    try {
      var d = new Date(iso);
      return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch (e) {
      return "";
    }
  }

  function badgeLabelForResult(scanResult, label) {
    if (scanResult === "VERIFIED") return label === "SOLD" ? "Verified (Sold)" : "Authentic";
    if (scanResult === "VERIFIED_WARNING") return "Warning";
    if (scanResult === "EXPIRED") return "Expired";
    if (scanResult === "REVOKED") return "Revoked";
    return "Invalid";
  }

  function toneForResult(scanResult) {
    if (scanResult === "VERIFIED") return "ok";
    if (scanResult === "INVALID" || scanResult === "REVOKED") return "bad";
    return "warn";
  }

  function renderHistory() {
    if (!historyCard || !historyList || !historyCount) return;
    var items = loadHistory();
    if (items.length === 0) {
      historyCard.classList.add("hidden");
      historyList.innerHTML = "";
      return;
    }
    historyCard.classList.remove("hidden");
    historyCount.textContent = items.length + " saved";
    historyList.innerHTML = "";

    items.forEach(function (entry) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "vf-history-item";

      var main = document.createElement("div");
      main.className = "vf-history-main";

      var title = document.createElement("div");
      title.className = "vf-history-title";
      title.textContent = entry.title || "Product Verification";

      var sub = document.createElement("div");
      sub.className = "vf-history-sub mono";
      sub.textContent = maskCode(entry.code) + (entry.scannedAt ? " · " + formatScanTime(entry.scannedAt) : "");

      main.appendChild(title);
      main.appendChild(sub);

      var badge = document.createElement("span");
      badge.className = "vf-history-badge " + (entry.tone || "warn");
      badge.textContent = entry.badgeText || "Checked";

      btn.appendChild(main);
      btn.appendChild(badge);
      btn.addEventListener("click", function () {
        if (manualInput) manualInput.value = entry.code;
        submitVerify(entry.code);
      });
      historyList.appendChild(btn);
    });
  }

  function recordHistory(code, data) {
    if (!code || !data || !data.scan_result) return;
    var items = loadHistory().filter(function (it) {
      return it.code !== code;
    });
    var title =
      data.product && data.product.name
        ? (data.product.brand_name ? data.product.brand_name + " · " : "") + data.product.name
        : "Unrecognized QR Code";
    items.unshift({
      code: code,
      title: title,
      scanResult: data.scan_result,
      tone: toneForResult(data.scan_result),
      badgeText: badgeLabelForResult(data.scan_result, data.label),
      scannedAt: new Date().toISOString(),
    });
    saveHistory(items.slice(0, MAX_HISTORY));
    renderHistory();
  }

  if (historyClearBtn) {
    historyClearBtn.addEventListener("click", function () {
      try {
        window.localStorage.removeItem(HISTORY_KEY);
      } catch (e) {
        // Ignore
      }
      renderHistory();
    });
  }

  function decodeCanvasWithFallback(targetCanvas) {
    if (window.PeQrDecoder && typeof window.PeQrDecoder.decodeImageData === "function") {
      var ctx = targetCanvas.getContext("2d", { willReadFrequently: true });
      if (ctx) {
        var img = ctx.getImageData(0, 0, targetCanvas.width, targetCanvas.height);
        return window.PeQrDecoder.decodeImageData(img.data, targetCanvas.width, targetCanvas.height);
      }
    }
    return null;
  }

  function decodeVideoFrame(video) {
    if (nativeDetector) {
      return nativeDetector.detect(video).then(function (codes) {
        if (codes && codes.length > 0 && codes[0].rawValue) {
          return codes[0].rawValue.trim();
        }
        return null;
      });
    }
    var vw = video.videoWidth || 640;
    var vh = video.videoHeight || 480;
    scanCanvas.width = vw;
    scanCanvas.height = vh;
    var ctx = scanCanvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return Promise.resolve(null);
    ctx.drawImage(video, 0, 0, vw, vh);
    return Promise.resolve(decodeCanvasWithFallback(scanCanvas));
  }

  // DEMO ONLY: frontend-only "Scan Received. Analyzing..." screen. No backend call/logic.
  var DEMO_ANALYZING_MIN_MS = 1800;

  function renderAnalyzingDemo() {
    resultWrap.classList.remove("hidden");
    resultWrap.innerHTML = "";

    var card = document.createElement("div");
    card.className = "vf-analyzing";
    card.setAttribute("role", "status");

    var tag = document.createElement("span");
    tag.className = "vf-analyzing-tag";
    tag.textContent = "Demo";
    card.appendChild(tag);

    var spinner = document.createElement("div");
    spinner.className = "vf-analyzing-spinner";
    spinner.setAttribute("aria-hidden", "true");
    card.appendChild(spinner);

    var title = document.createElement("p");
    title.className = "vf-analyzing-title";
    title.textContent = "Scan Received. Analyzing\u2026";
    card.appendChild(title);

    var steps = document.createElement("ul");
    steps.className = "vf-analyzing-steps";
    ["Digital code check", "Physical print pattern check", "Preparing result"].forEach(
      function (label, i) {
        var li = document.createElement("li");
        li.textContent = label;
        li.style.animationDelay = i * 0.5 + "s";
        steps.appendChild(li);
      },
    );
    card.appendChild(steps);

    resultWrap.appendChild(card);
  }

  function demoDelay(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  function renderResult(data, scannedCode) {
    resultWrap.classList.remove("hidden");
    resultWrap.innerHTML = "";

    var tone = toneForResult(data.scan_result);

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

    var actions = document.createElement("div");
    actions.className = "vf-actions";

    if (data.package_notice_url) {
      var pkgLink = document.createElement("a");
      pkgLink.className = "vf-btn vf-btn-pri";
      pkgLink.href = data.package_notice_url;
      pkgLink.textContent = "Read Logistics Package Notice";
      actions.appendChild(pkgLink);
    }

    var repLink = document.createElement("a");
    repLink.className = "vf-btn vf-btn-line";
    repLink.href = "/report?code=" + encodeURIComponent(scannedCode || "");
    repLink.textContent = "Report an Issue";
    actions.appendChild(repLink);

    resultWrap.appendChild(actions);
    if (typeof resultWrap.scrollIntoView === "function") {
      resultWrap.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function extractPackagePath(raw) {
    var trimmed = (raw || "").trim();
    var idx = trimmed.indexOf("/p/");
    if (idx < 0) return null;
    var tail = trimmed.slice(idx + 3).split("?")[0].split("#")[0].trim();
    if (!tail) return null;
    return "/p/" + encodeURIComponent(tail);
  }

  function normalizeQrInput(raw) {
    var trimmed = (raw || "").trim();
    if (!trimmed) return "";
    var idx = trimmed.indexOf("/v/");
    if (idx >= 0) {
      var tail = trimmed.slice(idx + 3).split("?")[0].split("#")[0].trim();
      if (/^[1-9A-Za-z][0-9A-Za-z]{0,7}\.[0-9A-Za-z]{18,32}\.[0-9A-Za-z]{18,32}$/.test(tail)) {
        return tail;
      }
    }
    return trimmed;
  }

  function submitVerify(qrCode) {
    var pkgPath = extractPackagePath(qrCode);
    if (pkgPath) {
      renderResult(
        {
          scan_result: "VERIFIED_WARNING",
          message:
            "This is a B2B logistics carton or pallet QR code, not an individual consumer product label. Scan the unit QR inside the package.",
          package_notice_url: pkgPath,
        },
        qrCode,
      );
      return;
    }

    var normalized = normalizeQrInput(qrCode);
    if (!normalized) return;
    setVerifyBusy(true);
    renderAnalyzingDemo();
    Promise.all([
      fetch("/api/v1/verify", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ qr_code: normalized }),
      }).then(function (res) {
        return res.json().then(function (data) {
          return { ok: res.ok, status: res.status, data: data };
        });
      }),
      demoDelay(DEMO_ANALYZING_MIN_MS),
    ])
      .then(function (results) {
        return results[0];
      })
      .then(function (resp) {
        setVerifyBusy(false);
        if (resp.data && resp.data.scan_result) {
          renderResult(resp.data, normalized);
          recordHistory(normalized, resp.data);
        } else {
          renderResult(
            {
              scan_result: "INVALID",
              message:
                (resp.data && (resp.data.detail || resp.data.title)) ||
                "Verification request failed (HTTP " + resp.status + ").",
            },
            normalized,
          );
        }
      })
      .catch(function () {
        setVerifyBusy(false);
        renderResult(
          {
            scan_result: "INVALID",
            message: "Network error while verifying QR code. Please try again.",
          },
          normalized,
        );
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

  function updateTorchUi(supported) {
    if (!torchBtn) return;
    if (!supported) {
      torchBtn.classList.add("hidden");
      torchBtn.classList.remove("is-active");
      torchBtn.setAttribute("aria-pressed", "false");
      torchBtn.textContent = "Torch Off";
      torchOn = false;
      return;
    }
    torchBtn.classList.remove("hidden");
    torchBtn.classList.toggle("is-active", torchOn);
    torchBtn.setAttribute("aria-pressed", torchOn ? "true" : "false");
    torchBtn.textContent = torchOn ? "Torch On" : "Torch Off";
  }

  function stopCamera() {
    decoding = false;
    torchOn = false;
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
    if (camControlsEl) camControlsEl.classList.add("hidden");
    updateTorchUi(false);
    setCamLabel("Start Camera Scanner");
  }

  function startCamera() {
    if (stream) stopCamera();
    hintEl.textContent = "Starting camera...";
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: facingMode } })
      .then(function (mediaStream) {
        stream = mediaStream;
        videoEl.srcObject = mediaStream;
        videoEl.classList.remove("hidden");
        if (camControlsEl) camControlsEl.classList.remove("hidden");

        var tracks = mediaStream.getVideoTracks();
        var activeTrack = tracks && tracks[0];
        var caps =
          activeTrack && typeof activeTrack.getCapabilities === "function"
            ? activeTrack.getCapabilities()
            : null;
        updateTorchUi(Boolean(caps && caps.torch));

        setCamLabel("Stop Camera");
        decoding = true;
        return videoEl.play();
      })
      .then(function () {
        var loop = function () {
          if (!decoding) return;
          var nowMs = Date.now();
          if (videoEl.readyState >= 2 && nowMs - lastScanAt >= 120) {
            lastScanAt = nowMs;
            decodeVideoFrame(videoEl)
              .then(function (decoded) {
                if (decoded) {
                  stopCamera();
                  manualInput.value = decoded;
                  hintEl.textContent = "QR decoded and verified.";
                  submitVerify(decoded);
                  return;
                }
                if (nowMs - lastQualityMsgAt > 1500) {
                  lastQualityMsgAt = nowMs;
                  var score = computeClientQualityScore(videoEl);
                  hintEl.textContent =
                    score < 0.5
                      ? "Image too blurry. Please hold still and rescan."
                      : "Point camera at QR code...";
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
      .catch(function (err) {
        stopCamera();
        var errName = err && err.name ? err.name : "";
        if (errName === "NotFoundError" || errName === "DevicesNotFoundError") {
          hintEl.textContent = "No camera found on this device. Use Scan QR Photo or paste QR payload below.";
        } else if (errName === "NotAllowedError" || errName === "PermissionDeniedError") {
          hintEl.textContent = "Camera permission denied. Use Scan QR Photo or paste QR payload below.";
        } else {
          hintEl.textContent = "Unable to start camera. Use Scan QR Photo or paste QR payload below.";
        }
      });
  }

  if (toggleCamBtn) {
    var hasCameraApi = Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    var hasDecoder = Boolean(
      nativeDetector || (window.PeQrDecoder && typeof window.PeQrDecoder.decodeImageData === "function"),
    );
    if (!hasCameraApi || !hasDecoder) {
      toggleCamBtn.classList.add("hidden");
      hintEl.textContent = "Live camera unavailable on this browser. Scan a QR photo or paste code below.";
    } else {
      toggleCamBtn.addEventListener("click", function () {
        if (stream) {
          stopCamera();
          return;
        }
        startCamera();
      });
    }
  }

  if (flipBtn) {
    flipBtn.addEventListener("click", function () {
      facingMode = facingMode === "environment" ? "user" : "environment";
      startCamera();
    });
  }

  if (torchBtn) {
    torchBtn.addEventListener("click", function () {
      if (!stream) return;
      var tracks = stream.getVideoTracks();
      var track = tracks && tracks[0];
      if (!track || typeof track.applyConstraints !== "function") return;
      var nextTorch = !torchOn;
      track
        .applyConstraints({ advanced: [{ torch: nextTorch }] })
        .then(function () {
          torchOn = nextTorch;
          updateTorchUi(true);
        })
        .catch(function () {
          updateTorchUi(false);
        });
    });
  }

  if (photoBtn && photoInput) {
    photoBtn.addEventListener("click", function () {
      photoInput.click();
    });
    photoInput.addEventListener("change", function () {
      var file = photoInput.files && photoInput.files[0];
      photoInput.value = "";
      if (!file) return;
      hintEl.textContent = "Decoding photo locally...";

      function decodeDrawable(source, sw, sh, onDone) {
        var maxSide = 1400;
        var nw = sw || 1;
        var nh = sh || 1;
        var scale = Math.min(1, maxSide / Math.max(nw, nh));
        var tw = Math.max(1, Math.round(nw * scale));
        var th = Math.max(1, Math.round(nh * scale));
        scanCanvas.width = tw;
        scanCanvas.height = th;
        var ctx = scanCanvas.getContext("2d", { willReadFrequently: true });
        if (!ctx) {
          if (onDone) onDone();
          hintEl.textContent = "Could not read photo.";
          return;
        }
        // Fill opaque white background so transparent-background QR PNGs retain clean quiet zones
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, tw, th);
        ctx.drawImage(source, 0, 0, tw, th);
        if (onDone) onDone();
        var promise = nativeDetector
          ? nativeDetector.detect(scanCanvas).then(function (codes) {
              return codes && codes.length > 0 && codes[0].rawValue
                ? codes[0].rawValue.trim()
                : decodeCanvasWithFallback(scanCanvas);
            })
          : Promise.resolve(decodeCanvasWithFallback(scanCanvas));
        promise
          .then(function (decoded) {
            if (decoded) {
              manualInput.value = decoded;
              hintEl.textContent = "QR decoded and verified.";
              submitVerify(decoded);
            } else {
              hintEl.textContent = "No QR code detected in photo. Try a clearer shot or paste URL.";
            }
          })
          .catch(function () {
            hintEl.textContent = "Could not decode photo. Paste QR URL below.";
          });
      }

      function decodeViaImageElement() {
        var objUrl = URL.createObjectURL(file);
        var img = new Image();
        img.onload = function () {
          URL.revokeObjectURL(objUrl);
          decodeDrawable(img, img.naturalWidth, img.naturalHeight);
        };
        img.onerror = function () {
          URL.revokeObjectURL(objUrl);
          hintEl.textContent = "Unable to load selected photo.";
        };
        img.src = objUrl;
      }

      if (typeof window.createImageBitmap === "function") {
        window
          .createImageBitmap(file)
          .then(function (bitmap) {
            decodeDrawable(bitmap, bitmap.width, bitmap.height, function () {
              if (typeof bitmap.close === "function") bitmap.close();
            });
          })
          .catch(function () {
            decodeViaImageElement();
          });
      } else {
        decodeViaImageElement();
      }
    });
  }

  if (manualForm) {
    manualForm.addEventListener("submit", function (ev) {
      ev.preventDefault();
      submitVerify(manualInput.value.trim());
    });
  }

  renderHistory();
})();
