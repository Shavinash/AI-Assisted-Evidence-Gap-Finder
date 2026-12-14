(async function () {
  const user = await initShell("home");
  if (!user) return;

  const body = document.getElementById("recent-body");
  const pillClass = {
    "Analysed": "analysed",
    "Processing": "processing",
    "Uploaded": "uploaded",
    "Awaiting evidence": "awaiting",
  };

  // Download = the most recent saved Evidence Gap Report for that case.
  body.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-download]");
    if (!btn) return;
    const box = document.getElementById("dash-alert");
    box.classList.add("d-none");
    try {
      const reports = await API.get("/api/cases/" + encodeURIComponent(btn.dataset.download) + "/reports");
      if (!reports.length) {
        return showAlert(box, "No report has been generated for this case yet. Open the case and choose Generate report.", "warning");
      }
      location.href = "/api/reports/" + encodeURIComponent(reports[0].id) + "/html?download=true";
    } catch (e) {
      showAlert(box, e.message);
    }
  });

  try {
    const rows = await API.get("/api/dashboard/recent?limit=8");
    if (!rows.length) {
      body.innerHTML =
        '<tr><td colspan="5"><div class="empty-state"><i class="bi bi-folder2-open"></i>' +
        '<p class="mt-2 mb-3">No cases yet. Create a case to upload evidence and start an analysis.</p>' +
        '<a class="btn btn-primary btn-sm" href="new_case.html">New Analysis</a></div></td></tr>';
      return;
    }
    body.innerHTML = rows
      .map((r) => {
        const id = encodeURIComponent(r.id);
        return (
          "<tr>" +
          '<td><div class="fw-semibold">' + esc(r.title) + '</div><div class="small text-muted">' + esc(r.reference_number) + "</div></td>" +
          "<td>" + esc(fmtDate(r.analysis_date)) + "</td>" +
          "<td>" + esc(r.evidence_count) + "</td>" +
          '<td><span class="status-pill ' + (pillClass[r.status] || "awaiting") + '">' + esc(r.status) + "</span></td>" +
          '<td class="text-end text-nowrap">' +
          '<a class="btn btn-sm btn-outline-primary me-1" href="case.html?id=' + id + '"><i class="bi bi-eye me-1"></i>View</a>' +
          '<button class="btn btn-sm btn-outline-secondary" type="button" data-download="' + esc(r.id) + '"><i class="bi bi-download me-1"></i>Download</button>' +
          "</td></tr>"
        );
      })
      .join("");
  } catch (e) {
    body.innerHTML = '<tr><td colspan="5" class="text-center text-danger py-4">' + esc(e.message) + "</td></tr>";
  }
})();
