(() => {
  "use strict";

  const header = document.querySelector(".site-header");
  if (header) {
    const updateHeader = () => {
      header.classList.toggle("is-scrolled", window.scrollY > 12);
    };

    updateHeader();
    window.addEventListener("scroll", updateHeader, { passive: true });
  }

  const navCollapse = document.getElementById("primaryNav");
  if (navCollapse) {
    navCollapse.querySelectorAll('a[href^="#"]').forEach((link) => {
      link.addEventListener("click", () => {
        if (!navCollapse.classList.contains("show") || !window.bootstrap) {
          return;
        }
        window.bootstrap.Collapse.getOrCreateInstance(navCollapse).hide();
      });
    });
  }

  document.querySelectorAll("[data-password-toggle]").forEach((toggle) => {
    const input = document.getElementById(toggle.getAttribute("data-password-toggle"));
    const wrapper = toggle.closest("[data-password-field]");

    if (!input || !wrapper) {
      return;
    }

    const text = toggle.querySelector(".password-toggle__text");
    const labelElement = wrapper.previousElementSibling;
    const fieldLabel = labelElement ? labelElement.textContent.trim().toLowerCase() : "password";

    const setVisible = (visible) => {
      input.type = visible ? "text" : "password";
      wrapper.classList.toggle("is-visible", visible);
      toggle.setAttribute("aria-pressed", String(visible));
      toggle.setAttribute("aria-label", `${visible ? "Hide" : "Show"} ${fieldLabel}`);

      if (text) {
        text.textContent = visible ? "Hide" : "Show";
      }
    };

    setVisible(false);
    toggle.addEventListener("click", () => {
      setVisible(input.type === "password");
    });
  });
})();
