(async function () {
  // Already signed in? Go straight to the dashboard.
  try {
    await API.get("/api/auth/me", { redirectOn401: false });
    location.replace("index.html");
    return;
  } catch (e) { /* not signed in */ }

  const form = document.querySelector("form[data-auth]");
  const alertBox = document.getElementById("form-alert");
  const mode = form.dataset.auth;

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    alertBox.classList.add("d-none");
    const data = Object.fromEntries(new FormData(form).entries());
    data.email = (data.email || "").trim();

    if (!data.email || !data.password) {
      return showAlert(alertBox, "Please fill in all required fields.");
    }

    let path, payload;
    if (mode === "register") {
      if ((data.full_name || "").trim().length < 2) return showAlert(alertBox, "Please enter your full name.");
      if (data.password.length < 8 || !/[A-Za-z]/.test(data.password) || !/\d/.test(data.password)) {
        return showAlert(alertBox, "Password must be at least 8 characters and contain letters and digits.");
      }
      if (data.password !== data.confirm) return showAlert(alertBox, "Passwords do not match.");
      path = "/api/auth/register";
      payload = {
        full_name: data.full_name.trim(),
        email: data.email,
        password: data.password,
        organisation: (data.organisation || "").trim() || null,
      };
    } else {
      path = "/api/auth/login";
      payload = { email: data.email, password: data.password };
    }

    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      await API.post(path, payload, { redirectOn401: false });
      location.href = "index.html";
    } catch (e) {
      showAlert(alertBox, e.message);
      btn.disabled = false;
    }
  });
})();
