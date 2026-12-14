const API = {
  async request(method, path, body, opts = {}) {
    const redirectOn401 = opts.redirectOn401 !== false;
    const init = { method, credentials: "same-origin", headers: {} };
    if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(path, init);
    } catch (e) {
      throw new Error("Cannot reach the server. Please check that it is running.");
    }
    if (res.status === 401 && redirectOn401) {
      location.href = "login.html";
      throw new Error("Authentication required.");
    }
    let data = null;
    if ((res.headers.get("content-type") || "").includes("application/json")) {
      data = await res.json();
    }
    if (!res.ok) {
      throw new Error(API.message(data) || "Request failed (" + res.status + ").");
    }
    return data;
  },
  message(data) {
    if (!data) return "";
    const d = data.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      return d.map((e) => String(e.msg || "").replace(/^Value error, /, "")).filter(Boolean).join(" ");
    }
    return "";
  },
  get(path, opts) { return API.request("GET", path, undefined, opts); },
  post(path, body, opts) { return API.request("POST", path, body === undefined ? {} : body, opts); },
  put(path, body, opts) { return API.request("PUT", path, body, opts); },
  patch(path, body, opts) { return API.request("PATCH", path, body, opts); },
};

function esc(value) {
  return String(value === null || value === undefined ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function fmtDate(iso) {
  if (!iso) return "";
  const dateOnly = /^(\d{4})-(\d\d)-(\d\d)$/.exec(iso);
  const d = dateOnly
    ? new Date(+dateOnly[1], +dateOnly[2] - 1, +dateOnly[3])
    : new Date(iso.endsWith("Z") || /[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
  if (isNaN(d)) return "";
  return d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" });
}

function fmtDateTime(iso) {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") || /[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
  if (isNaN(d)) return "";
  return d.toLocaleString(undefined, { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

function fmtSize(bytes) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  if (bytes < 1024 * 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + " MB";
  return (bytes / 1024 / 1024 / 1024).toFixed(2) + " GB";
}

const CASE_PILL = {
  "Analysed": "analysed",
  "Processing": "processing",
  "Uploaded": "uploaded",
  "Awaiting evidence": "awaiting",
};

function showAlert(el, message, kind) {
  el.className = "alert alert-" + (kind || "danger");
  el.textContent = message;
  el.classList.remove("d-none");
}
