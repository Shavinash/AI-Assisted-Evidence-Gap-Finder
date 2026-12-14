(async function () {
  const user = await initShell("profile");
  if (!user) return;

  const alertBox = document.getElementById("form-alert");
  const profileForm = document.getElementById("profile-form");
  const passwordForm = document.getElementById("password-form");

  function fill(u) {
    document.getElementById("email").value = u.email;
    document.getElementById("full_name").value = u.full_name;
    document.getElementById("organisation").value = u.organisation || "";
    document.getElementById("role-badge").textContent = u.role === "admin" ? "Administrator" : "User";
  }
  fill(user);

  profileForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    alertBox.classList.add("d-none");
    const fullName = document.getElementById("full_name").value.trim();
    if (fullName.length < 2) return showAlert(alertBox, "Please enter your full name.");
    try {
      const updated = await API.put("/api/auth/me", {
        full_name: fullName,
        organisation: document.getElementById("organisation").value.trim(),
      });
      fill(updated);
      showAlert(alertBox, "Profile updated.", "success");
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      showAlert(alertBox, e.message);
    }
  });

  passwordForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    alertBox.classList.add("d-none");
    const current = document.getElementById("current_password").value;
    const next = document.getElementById("new_password").value;
    const confirm = document.getElementById("confirm_password").value;
    if (!current || !next) return showAlert(alertBox, "Please fill in both password fields.");
    if (next.length < 8 || !/[A-Za-z]/.test(next) || !/\d/.test(next)) {
      return showAlert(alertBox, "New password must be at least 8 characters and contain letters and digits.");
    }
    if (next !== confirm) return showAlert(alertBox, "New passwords do not match.");
    try {
      await API.put("/api/auth/me", { current_password: current, new_password: next });
      passwordForm.reset();
      showAlert(alertBox, "Password updated.", "success");
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      showAlert(alertBox, e.message);
    }
  });
})();
