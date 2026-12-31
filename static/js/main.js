/* PowerGrid UI helpers: sidebar toggle, confirmation modal, client table search */
document.addEventListener("DOMContentLoaded", function () {
  // Mobile sidebar toggle
  const sidebar = document.getElementById("pgSidebar");
  const backdrop = document.getElementById("pgBackdrop");
  const toggleBtn = document.getElementById("pgSidebarToggle");

  function closeSidebar() {
    if (sidebar) sidebar.classList.remove("open");
    if (backdrop) backdrop.classList.remove("open");
  }

  if (toggleBtn && sidebar && backdrop) {
    toggleBtn.addEventListener("click", function () {
      sidebar.classList.toggle("open");
      backdrop.classList.toggle("open");
    });
    backdrop.addEventListener("click", closeSidebar);
  }

  // Reusable confirmation modal for destructive POST actions
  const confirmModalEl = document.getElementById("pgConfirmModal");
  const confirmTitleEl = document.getElementById("pgConfirmTitle");
  const confirmBodyEl = document.getElementById("pgConfirmBody");
  const confirmSubmitBtn = document.getElementById("pgConfirmSubmit");
  let pendingForm = null;

  if (confirmModalEl && typeof bootstrap !== "undefined") {
    const confirmModal = new bootstrap.Modal(confirmModalEl);
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        if (form.dataset.confirmed === "true") {
          return;
        }
        event.preventDefault();
        pendingForm = form;
        confirmTitleEl.textContent = form.dataset.confirmTitle || "Confirm Action";
        confirmBodyEl.textContent = form.dataset.confirm || "Are you sure you want to continue?";
        confirmSubmitBtn.textContent = form.dataset.confirmBtn || "Confirm";
        confirmSubmitBtn.className = "btn " + (form.dataset.confirmClass || "btn-danger");
        confirmModal.show();
      });
    });

    confirmSubmitBtn.addEventListener("click", function () {
      if (pendingForm) {
        pendingForm.dataset.confirmed = "true";
        pendingForm.submit();
      }
      confirmModal.hide();
    });
  }

  // Instant client-side filter for tables tagged with data-table-filter
  document.querySelectorAll("[data-table-filter]").forEach(function (input) {
    const targetSelector = input.getAttribute("data-table-filter");
    const table = document.querySelector(targetSelector);
    if (!table) return;
    input.addEventListener("input", function () {
      const q = input.value.trim().toLowerCase();
      table.querySelectorAll("tbody tr").forEach(function (row) {
        const text = row.textContent.toLowerCase();
        row.style.display = text.includes(q) ? "" : "none";
      });
    });
  });

  // Auto-dismiss non-danger flash alerts after 6 seconds
  setTimeout(function () {
    document.querySelectorAll(".alert.pg-auto-dismiss").forEach(function (el) {
      if (typeof bootstrap !== "undefined") {
        bootstrap.Alert.getOrCreateInstance(el).close();
      }
    });
  }, 6000);
});
