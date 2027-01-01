class FormPageMixin:
    """Supply presentation defaults to the shared form and confirmation widget."""

    http_method_names = ["get", "post", "head", "options"]
    template_name = "widgets/form.html"
    submit_label = "Save"
