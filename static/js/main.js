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
})();
