(function () {
  var root = document.getElementById("pe-verify-root");
  if (!root) return;
  var nonce = root.getAttribute("data-nonce");
  var endpoint = root.getAttribute("data-endpoint") || "/api/v1/scan-events";
  if (!nonce) return;

  var timerId = null;
  var sent = false;

  function fireBeacon() {
    if (sent || document.visibilityState !== "visible") return;
    sent = true;
    try {
      fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nonce: nonce }),
      }).catch(function () {});
    } catch (_err) {
      // Never block or surface beacon failures to customers
    }
  }

  function schedule() {
    if (sent) return;
    if (document.visibilityState === "visible") {
      if (timerId !== null) clearTimeout(timerId);
      timerId = window.setTimeout(fireBeacon, 1500);
    } else if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
  }

  document.addEventListener("visibilitychange", schedule);
  schedule();
})();
