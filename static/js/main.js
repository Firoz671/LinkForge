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

  const errorSummary = document.querySelector("[data-error-summary]");
  if (errorSummary) {
    errorSummary.focus();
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

  const copyText = async (text) => {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // Fall through to the selection-based fallback below.
      }
    }

    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.top = "-9999px";
    document.body.appendChild(textarea);
    textarea.select();

    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    textarea.remove();
    return copied;
  };

  document.querySelectorAll("[data-copy-text]").forEach((button) => {
    const label = button.querySelector("[data-copy-label]");
    const originalLabel = label ? label.textContent : "";
    let resetTimer;

    button.addEventListener("click", async () => {
      const text = button.getAttribute("data-copy-text") || "";
      if (!text) {
        return;
      }

      let copied = false;
      try {
        copied = await copyText(text);
      } catch {
        copied = false;
      }

      if (!copied) {
        return;
      }

      button.classList.add("is-copied");
      if (label) {
        label.textContent = "Copied";
      }

      window.clearTimeout(resetTimer);
      resetTimer = window.setTimeout(() => {
        button.classList.remove("is-copied");
        if (label) {
          label.textContent = originalLabel;
        }
      }, 2000);
    });
  });
})();
