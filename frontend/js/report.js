(async function () {
  const user = await initShell("history");
  if (!user) return;

  const id = new URLSearchParams(location.search).get("id");
  if (!id) { location.replace("history.html"); return; }
  const idQ = encodeURIComponent(id);
  const alertBox = document.getElementById("form-alert");
  const frame = document.getElementById("report-frame");

  try {
    const r = await API.get("/api/reports/" + idQ);
    const caseHref = "case.html?id=" + encodeURIComponent(r.case_id);
    document.title = "Evidence Gap Report · " + r.case_title;
    document.getElementById("crumb-case").textContent = r.case_title;
    document.getElementById("crumb-case").href = caseHref;
    document.getElementById("back-btn").href = caseHref;
    document.getElementById("report-title").textContent = "Evidence Gap Report: " + r.case_title;
    document.getElementById("report-meta").textContent =
      "Generated " + fmtDateTime(r.created_at) + " by " + r.generated_by_name + " · " + r.evidence_count + " evidence file" + (r.evidence_count === 1 ? "" : "s");
    document.getElementById("download-btn").href = "/api/reports/" + idQ + "/html?download=true";
    document.getElementById("pdf-btn").href = "/api/reports/" + idQ + "/pdf";
    frame.src = "/api/reports/" + idQ + "/html";
  } catch (e) {
    showAlert(alertBox, e.message);
    frame.classList.add("d-none");
    return;
  }

  document.getElementById("print-btn").addEventListener("click", () => {
    try {
      frame.contentWindow.focus();
      frame.contentWindow.print();
    } catch (e) {
      showAlert(alertBox, "Printing is not available. Download the report and print it from your browser.");
    }
  });
})();
