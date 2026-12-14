(function () {
  const caseId = new URLSearchParams(location.search).get("id");
  if (!caseId) return;
  const idQ = encodeURIComponent(caseId);
  const $ = (id) => document.getElementById(id);
  const box = $("findings-alert");
  const LABELS = ["contradiction", "consistent", "neutral"];
  const REVIEW_PILL = { pending: "queued", confirmed: "analysed", dismissed: "uploaded" };
  let data = { contradictions: [], other: [], missing: [], gaps: [] };
  let tab = "contradictions";
  let feedback = {};
  let busy = false;

  function pill(status) {
    return '<span class="status-pill ' + (REVIEW_PILL[status] || "awaiting") + '">' + esc(status) + "</span>";
  }

  function reviewButtons(kind, id, status) {
    const cur = (s) => (status === s ? " active" : "");
    return '<div class="btn-group btn-group-sm" role="group" aria-label="Review">' +
      '<button class="btn btn-outline-success' + cur("confirmed") + '" type="button" data-review="' + kind + '|' + esc(id) + '|confirmed">Confirm</button>' +
      '<button class="btn btn-outline-secondary' + cur("dismissed") + '" type="button" data-review="' + kind + '|' + esc(id) + '|dismissed">Dismiss</button>' +
      (status !== "pending" ? '<button class="btn btn-outline-dark" type="button" data-review="' + kind + '|' + esc(id) + '|pending">Reset</button>' : "") +
      "</div>";
  }

  function feedbackButtons(type, id) {
    const f = feedback[type + ":" + id];
    const mark = f ? '<span class="small text-muted ms-2">Feedback sent (' + esc(f.verdict) + ", " + esc(f.admin_status) + ")</span>" : "";
    return '<div class="mt-2"><button class="btn btn-sm btn-link p-0 me-3" type="button" data-fb="' + type + "|" + esc(id) + '|correct">' +
      '<i class="bi bi-hand-thumbs-up"></i> Model is right</button>' +
      '<button class="btn btn-sm btn-link text-danger p-0" type="button" data-fb="' + type + "|" + esc(id) + '|incorrect">' +
      '<i class="bi bi-hand-thumbs-down"></i> Model is wrong</button>' + mark + "</div>";
  }

  function card(inner) {
    return '<div class="border rounded-3 p-3 mb-2">' + inner + "</div>";
  }

  function renderPair(r) {
    const score = r.confidence != null ? " · score " + r.confidence.toFixed(2) : "";
    return card(
      '<div class="d-flex justify-content-between flex-wrap gap-2 mb-2"><div><span class="tag badge text-bg-light">' + esc(r.category) + "</span> " +
      '<span class="fw-semibold">' + esc(r.label) + "</span><span class=\"small text-muted\">" + esc(score) +
      (r.model_version ? " · model " + esc(r.model_version) : "") + "</span></div><div>" + pill(r.review_status) + "</div></div>" +
      '<div class="row g-2"><div class="col-md-6"><div class="small text-muted">Statement A · ' + esc(r.source_a) + "</div>" + esc(r.statement_a) + "</div>" +
      '<div class="col-md-6"><div class="small text-muted">Statement B · ' + esc(r.source_b) + "</div>" + esc(r.statement_b) + "</div></div>" +
      '<div class="small text-muted mt-2">' + esc(r.explanation) + "</div>" +
      (r.reviewer_note ? '<div class="small mt-1"><b>Reviewer note:</b> ' + esc(r.reviewer_note) + "</div>" : "") +
      '<div class="mt-2 d-flex flex-wrap gap-3 align-items-center">' + reviewButtons("contradictions", r.id, r.review_status) + "</div>" +
      feedbackButtons("contradiction", r.id));
  }

  function render() {
    const list = data[tab] || [];
    $("c-contradictions").textContent = data.contradictions.length;
    $("c-other").textContent = data.other.length;
    $("c-missing").textContent = data.missing.length;
    $("c-gaps").textContent = data.gaps.length;
    const body = $("findings-body");
    if (!list.length) {
      body.innerHTML = '<div class="empty-state"><i class="bi bi-clipboard-check"></i><p class="mt-2 mb-0">' +
        (tab === "missing" || tab === "gaps" ? "Nothing here yet. Run “Find missing information and gaps”." : "Nothing here yet. Process evidence, then run “Cross-reference evidence”.") + "</p></div>";
      return;
    }
    if (tab === "contradictions" || tab === "other") {
      body.innerHTML = list.map(renderPair).join("");
    } else if (tab === "missing") {
      body.innerHTML = list.map((m) => card(
        '<div class="d-flex justify-content-between gap-2"><div><span class="badge text-bg-light">' + esc(m.category) + "</span> " + esc(m.explanation) +
        (m.source_ref ? '<div class="small text-muted">' + esc(m.source_ref) + "</div>" : "") + "</div><div>" + pill(m.review_status) + "</div></div>" +
        '<div class="mt-2"><b>Question to ask:</b> ' + esc(m.suggested_question) + "</div>" +
        '<div class="mt-2">' + reviewButtons("missing-information", m.id, m.review_status) + "</div>" + feedbackButtons("missing", m.id))).join("");
    } else {
      body.innerHTML = list.map((g) => card(
        '<div class="d-flex justify-content-between gap-2"><div><span class="badge text-bg-light">' + esc(g.gap_type) + "</span> " + esc(g.description) + "</div><div>" + pill(g.review_status) + "</div></div>" +
        (g.related || []).map((x) => '<div class="small mt-1">“' + esc(x.text) + '” <span class="text-muted">(' + esc(x.source) + ")</span></div>").join("") +
        '<div class="small text-muted mt-2">' + esc(g.reasoning) + "</div>" +
        '<div class="mt-2">' + reviewButtons("logical-gaps", g.id, g.review_status) + "</div>" + feedbackButtons("gap", g.id))).join("");
    }
  }

  async function load() {
    try {
      const [c, m, g, fb] = await Promise.all([
        API.get("/api/cases/" + idQ + "/contradictions"),
        API.get("/api/cases/" + idQ + "/missing-information"),
        API.get("/api/cases/" + idQ + "/logical-gaps"),
        API.get("/api/cases/" + idQ + "/feedback"),
      ]);
      data = { contradictions: c.filter((x) => x.label === "contradiction"), other: c.filter((x) => x.label !== "contradiction"), missing: m, gaps: g };
      feedback = {};
      fb.forEach((f) => (feedback[f.target_type + ":" + f.target_id] = f));
      render();
    } catch (e) {
      $("findings-body").innerHTML = '<div class="text-danger small">' + esc(e.message) + "</div>";
    }
  }

  async function run(path, btn, doneText) {
    if (busy) return;
    busy = true;
    box.classList.add("d-none");
    const old = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Working…';
    try {
      const r = await API.post(path);
      showAlert(box, doneText(r), "success");
      await load();
    } catch (e) {
      showAlert(box, e.message);
    } finally {
      busy = false;
      btn.disabled = false;
      btn.innerHTML = old;
    }
  }

  $("run-xref").addEventListener("click", (ev) => run("/api/cases/" + idQ + "/cross-reference", ev.currentTarget, (r) =>
    "Cross-referencing finished with model " + r.model_version + ": " + r.pairs_considered + " pair(s) considered, " + r.new + " new, " +
    r.unchanged + " unchanged" + (r.flagged_stale ? ", " + r.flagged_stale + " reviewed item(s) flagged out of date" : "") + "."));
  $("run-gaps").addEventListener("click", (ev) => run("/api/cases/" + idQ + "/gap-analysis", ev.currentTarget, (r) =>
    "Gap analysis finished: " + r.missing.total + " missing-information item(s) and " + r.gaps.total + " logical gap(s)."));

  $("finding-tabs").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-tab]");
    if (!b) return;
    tab = b.dataset.tab;
    document.querySelectorAll("#finding-tabs .nav-link").forEach((x) => x.classList.toggle("active", x === b));
    render();
  });

  function noteDialog(title, withLabel, current) {
    return new Promise((resolve) => {
      const wrap = document.createElement("div");
      wrap.className = "modal fade";
      wrap.tabIndex = -1;
      wrap.innerHTML = '<div class="modal-dialog"><div class="modal-content"><div class="modal-header"><h5 class="modal-title"></h5>' +
        '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div><div class="modal-body">' +
        (withLabel ? '<label class="form-label">What should the label be?</label><select class="form-select mb-3" id="fb-label">' +
          LABELS.filter((l) => l !== current).map((l) => '<option value="' + l + '">' + l + "</option>").join("") + "</select>" : "") +
        '<label class="form-label">Explanation (optional)</label><textarea class="form-control" id="fb-note" rows="3" maxlength="2000"></textarea></div>' +
        '<div class="modal-footer"><button class="btn btn-light" data-bs-dismiss="modal" type="button">Cancel</button>' +
        '<button class="btn btn-primary" id="fb-ok" type="button">Send feedback</button></div></div></div>';
      wrap.querySelector(".modal-title").textContent = title;
      document.body.appendChild(wrap);
      const modal = new bootstrap.Modal(wrap);
      let answered = false;
      wrap.querySelector("#fb-ok").addEventListener("click", () => {
        answered = true;
        resolve({ label: withLabel ? wrap.querySelector("#fb-label").value : null, note: wrap.querySelector("#fb-note").value.trim() });
        modal.hide();
      });
      wrap.addEventListener("hidden.bs.modal", () => { if (!answered) resolve(null); wrap.remove(); });
      modal.show();
    });
  }

  $("findings-body").addEventListener("click", async (ev) => {
    const rv = ev.target.closest("[data-review]");
    if (rv) {
      const [kind, id, status] = rv.dataset.review.split("|");
      let note = null;
      if (status !== "pending") {
        note = window.prompt("Optional note for this decision:", "");
        if (note === null) return;
      }
      try {
        await API.patch("/api/" + kind + "/" + encodeURIComponent(id) + "/review", { status, note: note || null });
        await load();
      } catch (e) { showAlert(box, e.message); }
      return;
    }
    const fb = ev.target.closest("[data-fb]");
    if (!fb) return;
    const [type, id, verdict] = fb.dataset.fb.split("|");
    const item = [].concat(data.contradictions, data.other).find((x) => x.id === id);
    const needsLabel = type === "contradiction" && verdict === "incorrect";
    const answer = await noteDialog(verdict === "correct" ? "Confirm the model is right" : "Tell us what is wrong", needsLabel, item && item.label);
    if (!answer) return;
    try {
      await API.post("/api/feedback", { target_type: type, target_id: id, verdict, corrected_value: answer.label, explanation: answer.note || null });
      showAlert(box, "Thank you. Your feedback was saved for administrator review. It never changes the model by itself.", "success");
      await load();
    } catch (e) { showAlert(box, e.message); }
  });

  load();
})();
