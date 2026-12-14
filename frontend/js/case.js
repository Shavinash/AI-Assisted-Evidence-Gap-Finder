const CATEGORY_UI = {
  text: { icon: "bi-file-earmark-text", label: "Document" },
  audio: { icon: "bi-mic", label: "Audio" },
  image: { icon: "bi-image", label: "Image" },
};
const EVIDENCE_PILL = {
  uploaded: ["Not processed", "uploaded"],
  queued: ["Queued", "queued"],
  processing: ["Processing", "processing"],
  processed: ["Processed", "analysed"],
  failed: ["Failed", "failed"],
};

(async function () {
  const user = await initShell("history");
  if (!user) return;

  const caseId = new URLSearchParams(location.search).get("id");
  if (!caseId) { location.replace("history.html"); return; }
  const idQ = encodeURIComponent(caseId);

  const $ = (id) => document.getElementById(id);
  const alertBox = $("form-alert");
  const uploadAlert = $("upload-alert");
  let cfg = null;
  let items = [];
  let filter = "all";
  let queue = [];

  // ---------- Case header ----------
  async function loadCase() {
    const c = await API.get("/api/cases/" + idQ);
    document.title = c.title + " · AI-Assisted Evidence Gap Finder";
    $("crumb").textContent = c.title;
    $("case-title").textContent = c.title;
    const meta = ["Ref: " + c.reference_number];
    meta.push(c.incident_date ? "Incident: " + fmtDate(c.incident_date) : "Incident date not recorded");
    meta.push("Created " + fmtDate(c.created_at));
    $("case-meta").textContent = meta.join("  ·  ");
    $("case-desc").textContent = c.description || "";
    const pill = $("case-status");
    pill.textContent = c.status;
    pill.className = "status-pill " + (CASE_PILL[c.status] || "awaiting");
    $("edit-link").href = "new_case.html?id=" + idQ;
    ["text", "audio", "image"].forEach((k) => ($("n-" + k).textContent = c.category_counts[k] || 0));
  }

  // ---------- Evidence list ----------
  function renderEvidence() {
    const counts = { all: items.length, text: 0, audio: 0, image: 0 };
    items.forEach((e) => counts[e.category]++);
    document.querySelectorAll("[data-count]").forEach((el) => (el.textContent = counts[el.dataset.count]));
    const rows = items.filter((e) => filter === "all" || e.category === filter);
    const body = $("evidence-body");
    if (!rows.length) {
      body.innerHTML =
        '<tr><td colspan="6"><div class="empty-state"><i class="bi bi-inbox"></i><p class="mt-2 mb-0">' +
        (items.length ? "No evidence of this type." : "No evidence uploaded yet.") + "</p></div></td></tr>";
      return;
    }
    body.innerHTML = rows
      .map((e) => {
        const ui = CATEGORY_UI[e.category];
        const st = EVIDENCE_PILL[e.processing_status] || [e.processing_status, "awaiting"];
        const id = encodeURIComponent(e.id);
        return (
          "<tr>" +
          '<td><a class="fw-semibold text-decoration-none" href="evidence.html?id=' + id + '">' + esc(e.original_filename) + "</a></td>" +
          '<td><span class="cat-badge ' + e.category + '"><i class="bi ' + ui.icon + '"></i>' + ui.label + "</span></td>" +
          "<td>" + esc(fmtSize(e.size_bytes)) + "</td>" +
          "<td>" + esc(fmtDate(e.uploaded_at)) + "</td>" +
          '<td><span class="status-pill ' + st[1] + '">' + esc(st[0]) + "</span></td>" +
          '<td class="text-end text-nowrap">' +
          '<a class="btn btn-sm btn-outline-primary me-1" href="evidence.html?id=' + id + '"><i class="bi bi-eye me-1"></i>' +
          (e.processing_status === "processed" ? "View" : "Preview") + "</a>" +
          (e.processing_status === "uploaded" || e.processing_status === "failed"
            ? '<button class="btn btn-sm btn-outline-success me-1" type="button" data-process="' + esc(e.id) + '"><i class="bi bi-cpu me-1"></i>' +
              (e.processing_status === "failed" ? "Retry" : "Process") + "</button>"
            : "") +
          '<a class="btn btn-sm btn-outline-secondary me-1" href="/api/evidence/' + id + '/file?download=true"><i class="bi bi-download me-1"></i>Download</a>' +
          '<button class="btn btn-sm btn-outline-danger" type="button" data-delete="' + esc(e.id) + '" data-name="' + esc(e.original_filename) + '"><i class="bi bi-trash"></i></button>' +
          "</td></tr>"
        );
      })
      .join("");
  }

  let pollTimer = null;
  async function loadEvidence() {
    items = await API.get("/api/cases/" + idQ + "/evidence");
    renderEvidence();
    const anyBusy = items.some((e) => e.processing_status === "queued" || e.processing_status === "processing");
    $("process-all").disabled = !items.some((e) => e.processing_status === "uploaded" || e.processing_status === "failed");
    clearTimeout(pollTimer);
    if (anyBusy) {
      pollTimer = setTimeout(() => refresh().catch(() => {}), 4000);
    }
  }

  async function startProcessing(path) {
    try {
      await API.post(path);
      await refresh();
    } catch (e) {
      showAlert(alertBox, e.message);
    }
  }

  $("process-all").addEventListener("click", () => startProcessing("/api/cases/" + idQ + "/process"));

  // ---------- Evidence Gap Reports ----------
  async function loadReports() {
    const body = $("reports-body");
    try {
      const rows = await API.get("/api/cases/" + idQ + "/reports");
      if (!rows.length) {
        body.innerHTML = '<tr><td colspan="5"><div class="empty-state"><i class="bi bi-file-earmark-text"></i>' +
          '<p class="mt-2 mb-0">No reports generated yet.</p></div></td></tr>';
        return;
      }
      body.innerHTML = rows.map((r) => {
        const id = encodeURIComponent(r.id);
        return "<tr><td>" + esc(fmtDateTime(r.created_at)) + "</td><td>" + esc(r.generated_by_name) + "</td>" +
          "<td>" + esc(r.evidence_count) + '</td><td><span class="status-pill analysed">' + esc(r.status) + "</span></td>" +
          '<td class="text-end text-nowrap">' +
          '<a class="btn btn-sm btn-outline-primary me-1" href="report.html?id=' + id + '"><i class="bi bi-eye me-1"></i>View</a>' +
          '<a class="btn btn-sm btn-outline-secondary me-1" href="/api/reports/' + id + '/html?download=true"><i class="bi bi-download me-1"></i>HTML</a>' +
          '<a class="btn btn-sm btn-outline-danger" href="/api/reports/' + id + '/pdf"><i class="bi bi-file-earmark-pdf me-1"></i>PDF</a></td></tr>';
      }).join("");
    } catch (e) {
      body.innerHTML = '<tr><td colspan="5" class="text-center text-danger py-4">' + esc(e.message) + "</td></tr>";
    }
  }

  $("generate-report").addEventListener("click", async () => {
    const btn = $("generate-report");
    const box = $("report-alert");
    box.classList.add("d-none");
    btn.disabled = true;
    try {
      const r = await API.post("/api/cases/" + idQ + "/reports");
      location.href = "report.html?id=" + encodeURIComponent(r.id);
    } catch (e) {
      showAlert(box, e.message);
      btn.disabled = false;
    }
  });

  async function refresh() {
    await Promise.all([loadCase(), loadEvidence(), loadReports()]);
  }

  $("filters").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-filter]");
    if (!btn) return;
    filter = btn.dataset.filter;
    document.querySelectorAll("#filters .nav-link").forEach((b) => b.classList.toggle("active", b === btn));
    renderEvidence();
  });

  $("evidence-body").addEventListener("click", async (ev) => {
    const proc = ev.target.closest("[data-process]");
    if (proc) {
      proc.disabled = true;
      return startProcessing("/api/evidence/" + encodeURIComponent(proc.dataset.process) + "/process");
    }
    const btn = ev.target.closest("[data-delete]");
    if (!btn) return;
    const ok = await confirmDialog(
      'Delete "' + btn.dataset.name + '"? The uploaded file and anything extracted from it will be removed.',
      "Delete evidence"
    );
    if (!ok) return;
    try {
      await API.request("DELETE", "/api/evidence/" + encodeURIComponent(btn.dataset.delete));
      await refresh();
    } catch (e) {
      showAlert(alertBox, e.message);
    }
  });

  $("delete-case").addEventListener("click", async () => {
    const ok = await confirmDialog(
      "Delete this case together with all uploaded evidence and analysis results? This cannot be undone.",
      "Delete case"
    );
    if (!ok) return;
    try {
      await API.request("DELETE", "/api/cases/" + idQ);
      location.href = "history.html";
    } catch (e) {
      showAlert(alertBox, e.message);
    }
  });

  // ---------- Upload ----------
  function extOf(name) {
    const i = name.lastIndexOf(".");
    return i >= 0 ? name.slice(i).toLowerCase() : "";
  }

  function renderQueue() {
    const box = $("queue");
    box.innerHTML = "";
    queue.forEach((f, i) => {
      const row = document.createElement("div");
      row.className = "file-chip";
      const nm = document.createElement("span");
      nm.className = "nm";
      nm.textContent = f.name + "  (" + fmtSize(f.size) + ")";
      const rm = document.createElement("button");
      rm.type = "button";
      rm.className = "btn-close";
      rm.setAttribute("aria-label", "Remove " + f.name);
      rm.addEventListener("click", () => { queue.splice(i, 1); renderQueue(); });
      row.append(nm, rm);
      box.appendChild(row);
    });
    $("upload-actions").classList.toggle("d-none", queue.length === 0);
    $("upload-btn").textContent = "Upload " + queue.length + " file" + (queue.length === 1 ? "" : "s");
  }

  function addFiles(fileList) {
    uploadAlert.classList.add("d-none");
    const problems = [];
    for (const f of fileList) {
      if (!cfg.extensions[extOf(f.name)]) {
        problems.push(f.name + ": unsupported file type.");
      } else if (f.size === 0) {
        problems.push(f.name + ": the file is empty.");
      } else if (f.size > cfg.max_mb * 1024 * 1024) {
        problems.push(f.name + ": larger than " + cfg.max_mb + " MB.");
      } else if (!queue.some((q) => q.name === f.name && q.size === f.size)) {
        queue.push(f);
      }
    }
    if (queue.length > cfg.max_files) {
      problems.push("Only " + cfg.max_files + " files can be uploaded at a time; extra files were skipped.");
      queue = queue.slice(0, cfg.max_files);
    }
    if (problems.length) showAlert(uploadAlert, problems.join(" "), "warning");
    renderQueue();
  }

  function sendFiles(files) {
    return new Promise((resolve, reject) => {
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/cases/" + idQ + "/evidence");
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) $("progress-bar").style.width = Math.round((e.loaded / e.total) * 100) + "%";
      };
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch (e) { /* not JSON */ }
        if (xhr.status === 401) { location.href = "login.html"; return; }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new Error(API.message(data) || "Upload failed (" + xhr.status + ")."));
      };
      xhr.onerror = () => reject(new Error("Network error during upload."));
      xhr.send(fd);
    });
  }

  $("upload-btn").addEventListener("click", async () => {
    if (!queue.length) return;
    const btn = $("upload-btn");
    btn.disabled = true;
    $("progress").classList.remove("d-none");
    $("progress-bar").style.width = "0%";
    uploadAlert.classList.add("d-none");
    try {
      const res = await sendFiles(queue);
      const n = res.uploaded.length;
      const failed = res.errors;
      queue = [];
      renderQueue();
      if (failed.length) {
        const msg = (n ? n + " file" + (n === 1 ? "" : "s") + " uploaded. " : "") +
          failed.map((e) => e.filename + ": " + e.error).join(" ");
        showAlert(uploadAlert, msg, n ? "warning" : "danger");
      } else {
        showAlert(uploadAlert, n + " file" + (n === 1 ? "" : "s") + " uploaded.", "success");
      }
      await refresh();
    } catch (e) {
      showAlert(uploadAlert, e.message);
    } finally {
      btn.disabled = false;
      $("progress").classList.add("d-none");
    }
  });

  $("clear-btn").addEventListener("click", () => { queue = []; renderQueue(); uploadAlert.classList.add("d-none"); });
  $("browse-btn").addEventListener("click", () => $("file-input").click());
  $("file-input").addEventListener("change", (ev) => { addFiles(Array.from(ev.target.files)); ev.target.value = ""; });
  const dz = $("dropzone");
  ["dragenter", "dragover"].forEach((t) => dz.addEventListener(t, (ev) => { ev.preventDefault(); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((t) => dz.addEventListener(t, (ev) => { ev.preventDefault(); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", (ev) => addFiles(Array.from(ev.dataTransfer.files)));

  // ---------- Start ----------
  try {
    cfg = await API.get("/api/upload-config");
    $("file-input").accept = Object.keys(cfg.extensions).join(",");
    $("type-hint").textContent = "Accepted: PDF, DOCX, TXT · WAV, MP3, M4A · JPG, JPEG, PNG";
    $("upload-hint").textContent = "Up to " + cfg.max_mb + " MB per file";
    await refresh();
  } catch (e) {
    showAlert(alertBox, e.message);
    $("case-title").textContent = "Case unavailable";
    $("evidence-body").innerHTML = "";
  }
})();
