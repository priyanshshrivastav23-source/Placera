document.addEventListener("DOMContentLoaded", function () {
    // Mobile sidebar toggle
    const sidebar = document.getElementById("plSidebar");
    const toggleBtn = document.getElementById("plSidebarToggle");
    const backdrop = document.getElementById("plSidebarBackdrop");

    if (toggleBtn && sidebar) {
        toggleBtn.addEventListener("click", function () {
            sidebar.classList.toggle("open");
            if (backdrop) backdrop.classList.toggle("d-none");
        });
    }
    if (backdrop && sidebar) {
        backdrop.addEventListener("click", function () {
            sidebar.classList.remove("open");
            backdrop.classList.add("d-none");
        });
    }

    // Confirmation dialogs for destructive or critical actions
    document.querySelectorAll("[data-confirm]").forEach(function (el) {
        el.addEventListener("click", function (e) {
            const msg = el.getAttribute("data-confirm");
            if (msg && !window.confirm(msg)) {
                e.preventDefault();
            }
        });
    });

    // Auto-dismiss info/success flash alerts after 6 seconds
    setTimeout(function () {
        document.querySelectorAll(".alert.auto-dismiss").forEach(function (alertEl) {
            if (window.bootstrap && window.bootstrap.Alert) {
                window.bootstrap.Alert.getOrCreateInstance(alertEl).close();
            }
        });
    }, 6000);
});
