(async function () {
  const caseId = new URLSearchParams(location.search).get("id");
  const user = await initShell(caseId ? "history" : "new");
  if (!user) return;

  const form = document.getElementById("case-form");
  const alertBox = document.getElementById("form-alert");
  const submitBtn = document.getElementById("submit-btn");
  const today = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  document.getElementById("incident_date").max =
    today.getFullYear() + "-" + pad(today.getMonth() + 1) + "-" + pad(today.getDate());

  if (caseId) {
    document.title = "Edit case · AI-Assisted Evidence Gap Finder";
    document.getElementById("page-title").textContent = "Edit Case";
    document.getElementById("page-sub").textContent = "Update the case details.";
    submitBtn.textContent = "Save changes";
    document.getElementById("cancel-link").href = "case.html?id=" + encodeURIComponent(caseId);
    try {
      const c = await API.get("/api/cases/" + encodeURIComponent(caseId));
      form.title.value = c.title;
      form.reference_number.value = c.reference_number;
      form.incident_date.value = c.incident_date || "";
      form.description.value = c.description || "";
    } catch (e) {
      showAlert(alertBox, e.message);
      submitBtn.disabled = true;
    }
  }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    alertBox.classList.add("d-none");
    const title = form.title.value.trim();
    const ref = form.reference_number.value.trim();
    if (title.length < 3) return showAlert(alertBox, "Please enter a case title of at least 3 characters.");
    if (!ref) return showAlert(alertBox, "Please enter a reference number.");
    const payload = {
      title,
      reference_number: ref,
      incident_date: form.incident_date.value || null,
      description: form.description.value.trim() || null,
    };
    submitBtn.disabled = true;
    try {
      const saved = caseId
        ? await API.put("/api/cases/" + encodeURIComponent(caseId), payload)
        : await API.post("/api/cases", payload);
      location.href = "case.html?id=" + encodeURIComponent(saved.id);
    } catch (e) {
      showAlert(alertBox, e.message);
      submitBtn.disabled = false;
    }
  });
})();
