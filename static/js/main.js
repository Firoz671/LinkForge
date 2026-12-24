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

  const statusAnnouncer = document.querySelector("[data-status-announcer]");
  let announceTimer;

  const announceStatus = (message) => {
    if (!statusAnnouncer) {
      return;
    }

    window.clearTimeout(announceTimer);
    statusAnnouncer.textContent = "";
    announceTimer = window.setTimeout(() => {
      statusAnnouncer.textContent = message;
    }, 50);
  };

  const copyText = async (text) => {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // Fall through to the selection-based fallback below.
      }
    }

    const previouslyFocused = document.activeElement;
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

    if (
      previouslyFocused instanceof HTMLElement &&
      previouslyFocused !== document.body &&
      document.contains(previouslyFocused)
    ) {
      previouslyFocused.focus({ preventScroll: true });
    }

    return copied;
  };

  document.querySelectorAll("[data-copy-text]").forEach((button) => {
    const label = button.querySelector("[data-copy-label]");
    const originalLabel = label ? label.textContent : "";
    const originalAriaLabel = button.getAttribute("aria-label") || "";
    const copySubject = originalAriaLabel.replace(/^Copy\s+/i, "") || "short link";
    let resetTimer;

    const restore = () => {
      button.classList.remove("is-copied", "is-copy-error");
      if (label) {
        label.textContent = originalLabel;
      }
      if (originalAriaLabel) {
        button.setAttribute("aria-label", originalAriaLabel);
      }
    };

    const showResult = (copied) => {
      window.clearTimeout(resetTimer);
      button.classList.toggle("is-copied", copied);
      button.classList.toggle("is-copy-error", !copied);
      if (label) {
        label.textContent = copied ? "Copied" : "Copy failed";
      }
      if (originalAriaLabel) {
        button.setAttribute(
          "aria-label",
          copied
            ? `Copied ${copySubject}`
            : `Copy failed for ${copySubject}. Try again`
        );
      }
      announceStatus(
        copied
          ? `Copied ${copySubject} to clipboard.`
          : `Could not copy ${copySubject}. Try again or select the link manually.`
      );
      resetTimer = window.setTimeout(restore, copied ? 2000 : 3000);
    };

    button.addEventListener("click", async () => {
      const text = button.getAttribute("data-copy-text") || "";
      if (!text) {
        return;
      }

      window.clearTimeout(resetTimer);
      restore();

      let copied = false;
      try {
        copied = await copyText(text);
      } catch {
        copied = false;
      }

      showResult(copied);
    });
  });

  document.querySelectorAll("form").forEach((form) => {
    const buttonStates = Array.from(
      form.querySelectorAll('button[type="submit"], input[type="submit"]')
    ).map((button) => {
      const label = button.querySelector("[data-submit-label]");
      return {
        button,
        label,
        originalLabel: label ? label.textContent : "",
      };
    });

    if (!buttonStates.length) {
      return;
    }

    let submitting = false;

    const resetSubmitState = () => {
      submitting = false;
      form.removeAttribute("aria-busy");
      form.classList.remove("is-submitting");
      buttonStates.forEach(({ button, label, originalLabel }) => {
        button.disabled = false;
        button.classList.remove("is-pending");
        if (label) {
          label.textContent = originalLabel;
        }
      });
    };

    form.addEventListener("submit", (event) => {
      if (submitting) {
        event.preventDefault();
        return;
      }

      submitting = true;
      form.setAttribute("aria-busy", "true");
      form.classList.add("is-submitting");

      let pendingMessage = "";
      buttonStates.forEach(({ button, label }) => {
        const pendingLabel = button.getAttribute("data-pending-label");
        button.disabled = true;
        button.classList.add("is-pending");
        if (label && pendingLabel) {
          label.textContent = pendingLabel;
          pendingMessage = pendingLabel;
        }
      });

      if (pendingMessage) {
        announceStatus(pendingMessage);
      }
    });

    window.addEventListener("pageshow", () => {
      if (submitting) {
        resetSubmitState();
      }
    });
  });
})();
