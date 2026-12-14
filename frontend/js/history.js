(async function () {
  const user = await initShell("history");
  if (!user) return;

  const q = (new URLSearchParams(location.search).get("q") || "").trim();
  const body = document.getElementById("history-body");
  const alertBox = document.getElementById("form-alert");
  const sub = document.getElementById("history-sub");

  const searchInput = document.querySelector("#case-search input");
  if (searchInput && q) searchInput.value = q;
  if (q) {
    sub.textContent = "";
    sub.append('Results for "' + q + '" · ');
    const clear = document.createElement("a");
    clear.href = "history.html";
    clear.textContent = "Clear search";
    sub.appendChild(clear);
  }

  async function load() {
    try {
      const rows = await API.get("/api/cases" + (q ? "?q=" + encodeURIComponent(q) : ""));
      if (!rows.length) {
        body.innerHTML =
          '<tr><td colspan="6"><div class="empty-state"><i class="bi bi-folder2-open"></i><p class="mt-2 mb-3">' +
          (q ? "No cases match your search." : "No cases yet.") +
          '</p><a class="btn btn-primary btn-sm" href="new_case.html">New Analysis</a></div></td></tr>';
        return;
      }
      body.innerHTML = rows
        .map((r) => {
          const id = encodeURIComponent(r.id);
          return (
            "<tr>" +
            '<td><a class="fw-semibold text-decoration-none" href="case.html?id=' + id + '">' + esc(r.title) + "</a>" +
            '<div class="small text-muted">' + esc(r.reference_number) + "</div></td>" +
            "<td>" + (r.incident_date ? esc(fmtDate(r.incident_date)) : '<span class="text-muted">Not recorded</span>') + "</td>" +
            "<td>" + esc(fmtDate(r.updated_at)) + "</td>" +
            "<td>" + esc(r.evidence_count) + "</td>" +
            '<td><span class="status-pill ' + (CASE_PILL[r.status] || "awaiting") + '">' + esc(r.status) + "</span></td>" +
            '<td class="text-end text-nowrap">' +
            '<a class="btn btn-sm btn-outline-primary me-1" href="case.html?id=' + id + '"><i class="bi bi-folder2-open me-1"></i>Open</a>' +
            '<a class="btn btn-sm btn-outline-secondary me-1" href="new_case.html?id=' + id + '"><i class="bi bi-pencil me-1"></i>Edit</a>' +
            '<button class="btn btn-sm btn-outline-danger" type="button" data-delete="' + esc(r.id) + '" data-title="' + esc(r.title) + '"><i class="bi bi-trash me-1"></i>Delete</button>' +
            "</td></tr>"
          );
        })
        .join("");
    } catch (e) {
      body.innerHTML = '<tr><td colspan="6" class="text-center text-danger py-4">' + esc(e.message) + "</td></tr>";
    }
  }

  body.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-delete]");
    if (!btn) return;
    const ok = await confirmDialog(
      'Delete "' + btn.dataset.title + '" and all its uploaded evidence and analysis results? This cannot be undone.',
      "Delete case"
    );
    if (!ok) return;
    try {
      await API.request("DELETE", "/api/cases/" + encodeURIComponent(btn.dataset.delete));
      alertBox.classList.add("d-none");
      await load();
    } catch (e) {
      showAlert(alertBox, e.message);
    }
  });

  load();
})();
