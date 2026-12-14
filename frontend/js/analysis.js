(function () {
  const evId = new URLSearchParams(location.search).get("id");
  if (!evId) return;
  const idQ = encodeURIComponent(evId);
  const $ = (id) => document.getElementById(id);
  const body = $("analysis-body");
  const alertBox = $("analysis-alert");
  const MAX_TEXT_CHARS = 200000;
  const STATUS = {
    uploaded: ["Not processed", "awaiting"],
    queued: ["Queued", "queued"],
    processing: ["Processing", "processing"],
    processed: ["Processed", "analysed"],
    failed: ["Failed", "failed"],
  };
  const TYPE_LABEL = {
    person: "Person", date: "Date", time: "Time", location: "Location", object: "Object",
    event: "Event", statement: "Statement", description: "Description",
  };
  let data = null;
  let typeFilter = "all";
  let timer = null;

  const fmtClock = (s) => {
    s = Math.max(0, Math.floor(s));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    const mm = String(m).padStart(2, "0"), ss = String(sec).padStart(2, "0");
    return h ? h + ":" + mm + ":" + ss : mm + ":" + ss;
  };

  function section(title, node) {
    const h = document.createElement("h3");
    h.className = "sub-head";
    h.textContent = title;
    body.append(h, node);
  }

  function note(text) {
    const p = document.createElement("p");
    p.className = "text-muted mb-0";
    p.textContent = text;
    return p;
  }

  function textBlock(text) {
    const pre = document.createElement("pre");
    pre.className = "preview-text";
    pre.textContent = text.length > MAX_TEXT_CHARS
      ? text.slice(0, MAX_TEXT_CHARS) + "\n\n[Truncated. Download the original to read everything.]"
      : text;
    return pre;
  }

  function factsTable(facts) {
    const wrap = document.createElement("div");
    const types = Array.from(new Set(facts.map((f) => f.fact_type)));
    const bar = document.createElement("div");
    bar.className = "d-flex align-items-center gap-2 mb-2";
    const label = document.createElement("label");
    label.className = "small text-muted";
    label.textContent = "Show";
    label.htmlFor = "fact-filter";
    const sel = document.createElement("select");
    sel.id = "fact-filter";
    sel.className = "form-select form-select-sm w-auto";
    sel.innerHTML = '<option value="all">All types (' + facts.length + ")</option>" +
      types.map((t) => '<option value="' + esc(t) + '">' + esc(TYPE_LABEL[t] || t) + " (" +
        facts.filter((f) => f.fact_type === t).length + ")</option>").join("");
    sel.value = types.includes(typeFilter) ? typeFilter : "all";
    bar.append(label, sel);

    const tableWrap = document.createElement("div");
    tableWrap.className = "table-responsive";
    function draw() {
      const rows = facts.filter((f) => sel.value === "all" || f.fact_type === sel.value);
      tableWrap.innerHTML =
        '<table class="table table-clean align-middle"><thead><tr><th>Type</th><th>Value</th><th>Source</th><th>Sentence</th></tr></thead><tbody>' +
        rows.map((f) =>
          '<tr><td><span class="fact-type ' + esc(f.fact_type) + '">' + esc(TYPE_LABEL[f.fact_type] || f.fact_type) + "</span></td>" +
          "<td>" + esc(f.value) +
          (f.is_visual_observation ? ' <span class="visual-tag" title="Automated visual observation, not a confirmed fact">observation</span>' : "") +
          (f.confidence != null ? '<div class="small text-muted">confidence ' + Math.round(f.confidence * 100) + "%</div>" : "") + "</td>" +
          '<td class="small text-nowrap">' + esc(f.source_ref) + "</td>" +
          '<td class="small text-muted">' + (f.statement && f.statement !== f.value ? esc(f.statement) : "") + "</td></tr>"
        ).join("") + "</tbody></table>";
    }
    sel.addEventListener("change", () => { typeFilter = sel.value; draw(); });
    draw();
    wrap.append(bar, tableWrap);
    return wrap;
  }

  function transcriptEditor(tr) {
    const wrap = document.createElement("div");
    const model = document.createElement("div");
    model.className = "small text-muted mb-2";
    model.textContent = "Transcribed by: " + (tr.model_name || "unknown model") + ". Edit any line that is wrong, then save.";
    const tableWrap = document.createElement("div");
    tableWrap.className = "table-responsive";
    const table = document.createElement("table");
    table.className = "table table-clean align-middle";
    table.innerHTML = "<thead><tr><th>Time</th><th>Text</th></tr></thead>";
    const tb = document.createElement("tbody");
    tr.segments.forEach((s, i) => {
      const row = document.createElement("tr");
      const t = document.createElement("td");
      t.className = "seg-time";
      t.textContent = fmtClock(s.start) + " - " + fmtClock(s.end);
      const c = document.createElement("td");
      const ta = document.createElement("textarea");
      ta.className = "form-control form-control-sm";
      ta.rows = Math.max(1, Math.min(4, Math.ceil((s.corrected || s.text).length / 90)));
      ta.maxLength = 5000;
      ta.value = s.corrected || s.text;
      ta.dataset.index = String(i);
      ta.dataset.saved = ta.value;
      c.appendChild(ta);
      if (s.corrected) {
        const o = document.createElement("div");
        o.className = "seg-original";
        o.textContent = "Original transcription: " + s.text;
        c.appendChild(o);
      }
      row.append(t, c);
      tb.appendChild(row);
    });
    table.appendChild(tb);
    tableWrap.appendChild(table);

    const save = document.createElement("button");
    save.type = "button";
    save.className = "btn btn-primary btn-sm";
    save.textContent = "Save corrections";
    save.addEventListener("click", async () => {
      const edits = Array.from(tb.querySelectorAll("textarea"))
        .filter((ta) => ta.value.trim() !== ta.dataset.saved.trim())
        .map((ta) => ({ index: Number(ta.dataset.index), text: ta.value.trim() }));
      if (!edits.length) return showAlert(alertBox, "There are no changes to save.", "info");
      save.disabled = true;
      try {
        await API.put("/api/evidence/" + idQ + "/transcription", { segments: edits });
        await load();
        showAlert(alertBox, "Corrections saved. Facts were re-extracted from the corrected transcript.", "success");
      } catch (e) {
        showAlert(alertBox, e.message);
        save.disabled = false;
      }
    });
    wrap.append(model, tableWrap, save);
    return wrap;
  }

  function observationTables(obs) {
    const frag = document.createElement("div");
    const detections = obs.filter((o) => o.kind === "detection");
    const desc = obs.filter((o) => o.kind === "description");
    const ocr = obs.filter((o) => o.kind === "ocr");
    const meta = obs.filter((o) => o.kind === "metadata");

    const dWrap = document.createElement("div");
    dWrap.className = "table-responsive";
    dWrap.innerHTML = detections.length
      ? '<table class="table table-clean align-middle"><thead><tr><th>Object</th><th>Confidence</th><th>Position (x1, y1, x2, y2)</th></tr></thead><tbody>' +
        detections.map((d) => "<tr><td>" + esc(d.label) + "</td><td>" + Math.round((d.confidence || 0) * 100) + "%</td><td class=\"small text-muted\">" + esc((d.bbox || []).join(", ")) + "</td></tr>").join("") +
        "</tbody></table>"
      : '<p class="text-muted mb-0">No objects were detected above the confidence threshold.</p>';
    section("Detected objects", dWrap);

    section("Image description", desc.length
      ? note(desc[0].text + "  (" + (desc[0].model_name || "model") + ")")
      : note("No description is available."));
    if (ocr.length) section("Text visible in the image (OCR)", textBlock(ocr[0].text));
    section("Capture time in file metadata", meta.length
      ? note(meta[0].text + "  (taken from the image file's metadata, which can be edited, so it is unverified)")
      : note("The image file does not record a capture time."));
    return frag;
  }

  function render() {
    body.textContent = "";
    const ev = data.evidence;
    const st = STATUS[ev.processing_status] || [ev.processing_status, "awaiting"];
    const pill = $("proc-status");
    pill.textContent = st[0];
    pill.className = "status-pill " + st[1];
    const btn = $("process-btn");
    const busy = ev.processing_status === "queued" || ev.processing_status === "processing";
    btn.disabled = busy;
    btn.textContent = busy ? "Processing…" : (ev.processing_status === "uploaded" ? "Process evidence" : "Process again");

    if (ev.processing_error) {
      showAlert(alertBox, ev.processing_error, ev.processing_status === "failed" ? "danger" : "warning");
    } else if (alertBox.dataset.sticky !== "1") {
      alertBox.classList.add("d-none");
    }

    if (ev.processing_status === "uploaded") {
      body.appendChild(note("This file has not been processed yet. Choose \"Process evidence\" to extract information from it."));
      return;
    }
    if (busy) {
      body.appendChild(note("Processing. Large files and the first run (when models are downloaded) can take several minutes. This page updates automatically."));
      return;
    }
    if (ev.processing_status === "failed" && !data.facts.length) return;

    if (ev.category === "audio" && data.transcription) {
      section("Transcription", transcriptEditor(data.transcription));
    } else if (ev.category === "text" && data.extracted_text) {
      section("Extracted text", textBlock(data.extracted_text));
    } else if (ev.category === "image") {
      observationTables(data.observations);
    }
    section("Extracted facts" + (ev.category === "image" ? " (automated observations)" : ""),
      data.facts.length ? factsTable(data.facts) : note("No facts were extracted."));
  }

  async function load() {
    alertBox.dataset.sticky = "0";
    data = await API.get("/api/evidence/" + idQ + "/analysis");
    render();
    clearTimeout(timer);
    const s = data.evidence.processing_status;
    if (s === "queued" || s === "processing") timer = setTimeout(() => load().catch(() => {}), 3000);
  }

  $("process-btn").addEventListener("click", async () => {
    const btn = $("process-btn");
    btn.disabled = true;
    try {
      await API.post("/api/evidence/" + idQ + "/process");
      await load();
    } catch (e) {
      showAlert(alertBox, e.message);
      btn.disabled = false;
    }
  });

  load().catch((e) => showAlert(alertBox, e.message));
})();
