const NAV = [
  { key: "home", href: "index.html", icon: "bi-house-door", label: "Home" },
  { key: "new", href: "new_case.html", icon: "bi-plus-circle", label: "New Analysis" },
  { key: "history", href: "history.html", icon: "bi-clock-history", label: "Analysis History" },
  { key: "about", href: "about.html", icon: "bi-info-circle", label: "About" },
  { key: "profile", href: "profile.html", icon: "bi-person-gear", label: "Profile / Settings" },
  { key: "admin", href: "admin.html", icon: "bi-shield-lock", label: "Administration", admin: true },
];

const LOGO_SVG =
  '<svg viewBox="0 0 32 32" width="32" height="32" fill="none" stroke="currentColor" stroke-width="1.8" ' +
  'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<path d="M16 4v22M10 27h12M6 9h20"/>' +
  '<path d="M6 9l-3.5 8h7zM2.5 17a3.5 3.5 0 0 0 7 0M26 9l-3.5 8h7zM22.5 17a3.5 3.5 0 0 0 7 0"/></svg>';

async function initShell(activeKey) {
  let user;
  try {
    user = await API.get("/api/auth/me");
  } catch (e) {
    return null; // api.js already redirected to the login page
  }

  document.getElementById("sidebar").innerHTML =
    '<a class="brand" href="index.html">' + LOGO_SVG + "<span>AI-Assisted<br>Evidence Gap Finder</span></a>" +
    '<ul class="nav-list">' +
    NAV.filter((n) => !n.admin || user.role === "admin").map(
      (n) =>
        '<li><a href="' + n.href + '" class="' + (n.key === activeKey ? "active" : "") + '">' +
        '<i class="bi ' + n.icon + '"></i><span>' + n.label + "</span></a></li>"
    ).join("") +
    "</ul>" +
    '<div class="sidebar-tagline">Find the Gaps. Seek the Truth.</div>';

  const initial = esc((user.full_name || "?").trim().charAt(0).toUpperCase());
  document.getElementById("topbar").innerHTML =
    '<button class="icon-btn d-lg-none" id="menu-toggle" type="button" aria-label="Open menu"><i class="bi bi-list"></i></button>' +
    '<form class="search" id="case-search" role="search">' +
    '<i class="bi bi-search"></i>' +
    '<input class="form-control" type="search" name="q" placeholder="Search cases" aria-label="Search cases" maxlength="100">' +
    "</form>" +
    '<div class="topbar-actions">' +
    '<div class="dropdown">' +
    '<button class="icon-btn" id="bell" type="button" data-bs-toggle="dropdown" aria-expanded="false" aria-label="Notifications">' +
    '<i class="bi bi-bell"></i><span class="badge-dot d-none" id="bell-count"></span></button>' +
    '<div class="dropdown-menu dropdown-menu-end p-3" style="min-width:280px" id="bell-menu">' +
    '<div class="text-muted small">Loading…</div></div></div>' +
    '<div class="dropdown">' +
    '<button class="user-btn" type="button" data-bs-toggle="dropdown" aria-expanded="false">' +
    '<span class="avatar">' + initial + '</span><span class="name">' + esc(user.full_name) + "</span>" +
    '<i class="bi bi-chevron-down small"></i></button>' +
    '<ul class="dropdown-menu dropdown-menu-end">' +
    '<li class="px-3 py-2"><div class="fw-semibold">' + esc(user.full_name) + "</div>" +
    '<div class="small text-muted">' + esc(user.email) + " · " + esc(user.role) + "</div></li>" +
    '<li><hr class="dropdown-divider"></li>' +
    '<li><a class="dropdown-item" href="profile.html"><i class="bi bi-person-gear me-2"></i>Profile / Settings</a></li>' +
    '<li><button class="dropdown-item" id="logout-btn" type="button"><i class="bi bi-box-arrow-right me-2"></i>Log out</button></li>' +
    "</ul></div></div>";

  document.getElementById("menu-toggle").addEventListener("click", () => document.body.classList.toggle("sidebar-open"));
  document.querySelector(".sidebar-backdrop").addEventListener("click", () => document.body.classList.remove("sidebar-open"));

  document.getElementById("case-search").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const q = new FormData(ev.target).get("q").toString().trim();
    location.href = "history.html" + (q ? "?q=" + encodeURIComponent(q) : "");
  });

  document.getElementById("logout-btn").addEventListener("click", async () => {
    try { await API.post("/api/auth/logout", {}, { redirectOn401: false }); } catch (e) { /* ignore */ }
    location.href = "login.html";
  });

  loadNotifications();
  return user;
}

function confirmDialog(message, okLabel) {
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.className = "modal fade";
    wrap.tabIndex = -1;
    wrap.innerHTML =
      '<div class="modal-dialog modal-dialog-centered"><div class="modal-content">' +
      '<div class="modal-body p-4"><p class="mb-0" data-role="msg"></p></div>' +
      '<div class="modal-footer"><button type="button" class="btn btn-light" data-bs-dismiss="modal">Cancel</button>' +
      '<button type="button" class="btn btn-danger" data-role="ok"></button></div></div></div>';
    wrap.querySelector("[data-role=msg]").textContent = message;
    wrap.querySelector("[data-role=ok]").textContent = okLabel || "Delete";
    document.body.appendChild(wrap);
    const modal = new bootstrap.Modal(wrap);
    let result = false;
    wrap.querySelector("[data-role=ok]").addEventListener("click", () => { result = true; modal.hide(); });
    wrap.addEventListener("hidden.bs.modal", () => { wrap.remove(); resolve(result); });
    modal.show();
  });
}

async function loadNotifications() {
  const menu = document.getElementById("bell-menu");
  const badge = document.getElementById("bell-count");
  try {
    const s = await API.get("/api/dashboard/summary");
    if (s.pending_reviews > 0) {
      badge.textContent = s.pending_reviews > 99 ? "99+" : s.pending_reviews;
      badge.classList.remove("d-none");
      menu.innerHTML =
        '<div class="fw-semibold mb-1">Awaiting human review</div>' +
        '<div class="small text-muted mb-2">' + s.pending_reviews +
        " AI finding" + (s.pending_reviews === 1 ? "" : "s") + " still need to be verified.</div>" +
        '<a class="small" href="history.html">Open analysis history</a>';
    } else {
      menu.innerHTML = '<div class="small text-muted">No AI findings are waiting for review.</div>';
    }
  } catch (e) {
    menu.innerHTML = '<div class="small text-muted">Notifications are unavailable.</div>';
  }
}
