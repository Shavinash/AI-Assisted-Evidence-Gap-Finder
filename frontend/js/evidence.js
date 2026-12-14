(async function () {
  const user = await initShell("history");
  if (!user) return;

  const evId = new URLSearchParams(location.search).get("id");
  if (!evId) { location.replace("history.html"); return; }
  const idQ = encodeURIComponent(evId);
  const fileUrl = "/api/evidence/" + idQ + "/file";
  const alertBox = document.getElementById("form-alert");
  const preview = document.getElementById("preview");
  const MAX_TEXT_CHARS = 200000;

  let ev;
  try {
    ev = await API.get("/api/evidence/" + idQ);
  } catch (e) {
    showAlert(alertBox, e.message);
    preview.textContent = "";
    return;
  }

  const caseHref = "case.html?id=" + encodeURIComponent(ev.case_id);
  document.title = ev.original_filename + " · AI-Assisted Evidence Gap Finder";
  const crumbCase = document.getElementById("crumb-case");
  crumbCase.textContent = ev.case_title;
  crumbCase.href = caseHref;
  document.getElementById("crumb-file").textContent = ev.original_filename;
  document.getElementById("back-link").href = caseHref;
  document.getElementById("download-link").href = fileUrl + "?download=true";

  const labels = { text: "Document", audio: "Audio recording", image: "Image" };
  const meta = document.getElementById("meta");
  [
    ["File name", ev.original_filename],
    ["Type", labels[ev.category] || ev.category],
    ["Size", fmtSize(ev.size_bytes)],
    ["Uploaded", fmtDate(ev.uploaded_at)],
    ["Status", ev.processing_status],
    ["SHA-256", ev.sha256],
  ].forEach(([k, v]) => {
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v;
    meta.append(dt, dd);
  });

  preview.textContent = "";
  const name = ev.original_filename.toLowerCase();

  if (ev.category === "image") {
    const img = document.createElement("img");
    img.className = "img-fluid rounded border";
    img.alt = "Preview of " + ev.original_filename;
    img.src = fileUrl;
    preview.appendChild(img);
  } else if (ev.category === "audio") {
    const audio = document.createElement("audio");
    audio.controls = true;
    audio.preload = "metadata";
    audio.className = "w-100";
    audio.src = fileUrl;
    preview.appendChild(audio);
  } else if (name.endsWith(".pdf")) {
    const frame = document.createElement("iframe");
    frame.className = "preview-frame";
    frame.title = "PDF preview of " + ev.original_filename;
    frame.src = fileUrl;
    preview.appendChild(frame);
  } else if (name.endsWith(".txt")) {
    try {
      const res = await fetch(fileUrl, { credentials: "same-origin" });
      if (!res.ok) throw new Error("The file could not be loaded.");
      let text = await res.text();
      const pre = document.createElement("pre");
      pre.className = "preview-text";
      if (text.length > MAX_TEXT_CHARS) {
        text = text.slice(0, MAX_TEXT_CHARS);
        pre.textContent = text + "\n\n[Preview truncated. Download the original to read the whole file.]";
      } else {
        pre.textContent = text;
      }
      preview.appendChild(pre);
    } catch (e) {
      showAlert(alertBox, e.message);
    }
  } else {
    const box = document.createElement("div");
    box.className = "empty-state";
    box.innerHTML = '<i class="bi bi-file-earmark-word"></i><p class="mt-2 mb-0">A browser preview is not available for Word documents. Download the original to view it.</p>';
    preview.appendChild(box);
  }
})();
