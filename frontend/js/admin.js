(async function () {
  const user = await initShell("admin");
  if (!user) return;
  const $ = (id) => document.getElementById(id);
  const box = $("admin-alert");
  if (user.role !== "admin") {
    showAlert(box, "Administrator access is required for this page.");
    document.querySelectorAll("section.panel").forEach((s) => s.classList.add("d-none"));
    return;
  }
  let fbStatus = "pending";
  let pollTimer = null;
  const pct = (v) => (v == null ? "n/a" : (v * 100).toFixed(1) + "%");

  async function loadModels() {
    const rows = await API.get("/api/admin/models");
    $("models-body").innerHTML = rows.length ? rows.map((m) =>
      "<tr><td>" + esc(m.version) + (m.smoke_test ? ' <span class="badge text-bg-warning">smoke test</span>' : "") + "</td>" +
      '<td><span class="status-pill ' + (m.is_active ? "analysed" : "uploaded") + '">' + (m.is_active ? "Active" : "Registered") + "</span></td>" +
      "<td>" + pct(m.domain_macro_f1) + "</td><td>" + pct(m.nli_macro_f1) + "</td><td>" + esc(m.training_pairs ?? "n/a") + "</td><td>" + esc(m.reviewer_feedback_pairs || 0) + "</td>" +
      "<td class=\"small\">" + (m.gate_failures.length ? esc(m.gate_failures.join(" ")) : "Passed") + "</td>" +
      '<td class="text-end">' + (m.is_active ? "" : '<button class="btn btn-sm btn-outline-primary" type="button" data-activate="' + esc(m.version) + '"' +
        (m.gate_failures.length ? " disabled" : "") + ">Activate</button>") + "</td></tr>").join("")
      : '<tr><td colspan="8" class="text-center text-muted py-4">No model has been registered.</td></tr>';
  }

  async function loadFeedback() {
    const rows = await API.get("/api/admin/feedback?status=" + fbStatus);
    $("fb-body").innerHTML = rows.length ? rows.map((f) =>
      "<tr><td><span class=\"badge text-bg-light\">" + esc(f.target_type) + "</span>" +
      (f.statement_a ? '<div class="small mt-1">A: ' + esc(f.statement_a) + '</div><div class="small">B: ' + esc(f.statement_b) + "</div>" : "") + "</td>" +
      "<td>" + esc(f.verdict) + "</td><td>" + esc(f.original_prediction || "") + (f.corrected_value && f.corrected_value !== f.original_prediction ? " → " + esc(f.corrected_value) : "") + "</td>" +
      "<td class=\"small\">" + esc(f.explanation || "") + "</td><td class=\"text-end text-nowrap\">" +
      (f.used_in_model_version ? '<span class="small text-muted">used in training</span>' :
        '<button class="btn btn-sm btn-outline-success me-1" type="button" data-decide="' + esc(f.id) + '|approved"' + (f.admin_status === "approved" ? " disabled" : "") + ">Approve</button>" +
        '<button class="btn btn-sm btn-outline-danger" type="button" data-decide="' + esc(f.id) + '|rejected"' + (f.admin_status === "rejected" ? " disabled" : "") + ">Reject</button>") +
      "</td></tr>").join("")
      : '<tr><td colspan="5" class="text-center text-muted py-4">No ' + fbStatus + " feedback.</td></tr>";
  }

  async function loadRetraining() {
    const r = await API.get("/api/admin/retraining");
    const by = Object.entries(r.by_label).map(([k, v]) => k + ": " + v).join(", ") || "none";
    $("rt-summary").textContent = r.usable_pairs + " usable approved pair(s) (" + by + "); " + r.pending_feedback +
      " feedback item(s) waiting for review. At least " + r.minimum_recommended + " pairs are needed to start a run.";
    $("jobs-body").innerHTML = r.jobs.map((j) =>
      "<tr><td>" + esc(j.version) + '</td><td><span class="status-pill ' + (j.status === "failed" ? "failed" : j.status === "running" ? "processing" : "analysed") + '">' + esc(j.status) + "</span></td>" +
      "<td>" + esc(j.feedback_count) + "</td><td>" + esc(j.epochs) + "</td><td>" + esc(fmtDateTime(j.started_at)) + "</td><td>" + esc(j.finished_at ? fmtDateTime(j.finished_at) : "") + "</td></tr>" +
      (j.status === "failed" && j.log_tail ? '<tr><td colspan="6"><pre class="small mb-0" style="white-space:pre-wrap">' + esc(j.log_tail) + "</pre></td></tr>" : "")).join("");
    clearTimeout(pollTimer);
    if (r.jobs.some((j) => j.status === "running")) pollTimer = setTimeout(refresh, 8000);
  }

  async function refresh() {
    try { await Promise.all([loadModels(), loadFeedback(), loadRetraining()]); }
    catch (e) { showAlert(box, e.message); }
  }

  document.addEventListener("click", async (ev) => {
    const act = ev.target.closest("[data-activate]");
    const dec = ev.target.closest("[data-decide]");
    try {
      if (act) {
        if (!(await confirmDialog("Activate " + act.dataset.activate + "? Case analysis will use this model from now on. The current model stays registered.", "Activate"))) return;
        await API.post("/api/admin/models/" + encodeURIComponent(act.dataset.activate) + "/activate");
        showAlert(box, "Model activated.", "success");
      } else if (dec) {
        const [id, status] = dec.dataset.decide.split("|");
        await API.patch("/api/admin/feedback/" + encodeURIComponent(id), { status });
      } else { return; }
      await refresh();
    } catch (e) { showAlert(box, e.message); }
  });

  $("fb-filter").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-status]");
    if (!b) return;
    fbStatus = b.dataset.status;
    document.querySelectorAll("#fb-filter .nav-link").forEach((x) => x.classList.toggle("active", x === b));
    loadFeedback().catch((e) => showAlert(box, e.message));
  });

  $("rt-start").addEventListener("click", async () => {
    const version = $("rt-version").value.trim();
    if (!(await confirmDialog("Start retraining as a new version “" + version + "”? This can take a long time and needs a GPU for the full data.", "Start"))) return;
    try {
      const r = await API.post("/api/admin/retraining", { version, epochs: parseFloat($("rt-epochs").value) || 1 });
      showAlert(box, "Retraining started for " + r.version + " with " + r.feedback_pairs + " feedback pair(s).", "success");
      await refresh();
    } catch (e) { showAlert(box, e.message); }
  });

  refresh();
})();
