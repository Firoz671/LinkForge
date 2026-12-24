"""Shared form helpers for LinkForge."""


class BootstrapFormMixin:
    """Add Bootstrap validation state to widgets whose fields have errors."""

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            field = self.fields.get(name)
            if field is None:
                continue
            widget = field.widget
            classes = widget.attrs.get("class", "").split()
            if "is-invalid" not in classes:
                classes.append("is-invalid")
            widget.attrs["class"] = " ".join(classes)
            widget.attrs["aria-invalid"] = "true"
