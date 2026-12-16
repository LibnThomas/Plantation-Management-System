"""Forms of the App Settings page (one per tab)."""

import io

from django import forms
from django.conf import settings

from estate.forms import StyledModelForm, style_fields
from estate.models import NotificationRule

from . import appsettings
from .i18n import ui
from .models import PAY_PERIODS, WEEKDAYS, AppSettings

LOGO_MAX_BYTES = 500 * 1024
LOGO_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


class GeneralForm(StyledModelForm):
    logo_file = forms.FileField(required=False)
    remove_logo = forms.BooleanField(required=False)

    class Meta:
        model = AppSettings
        fields = [
            "estate_name",
            "address",
            "phone",
            "email",
            "currency_symbol",
            "financial_year_start_month",
            "crop_season_start_month",
            "employee_code_prefix",
            "batch_no_prefix",
            "work_hours_per_day",
            "pay_period",
            "pay_week_start",
            "pay_day",
            "whatsapp_country_code",
            "whatsapp_number",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["logo_file"].label = ui("Logo (PNG / JPG, up to 500 KB)")
        self.fields["logo_file"].help_text = ui("Shown in the top bar, on the login page and on PDF reports")
        self.fields["remove_logo"].label = ui("Remove the current logo")
        self.fields["logo_file"].widget.attrs["accept"] = "image/png,image/jpeg,image/webp"
        for name, choices in (("pay_period", PAY_PERIODS), ("pay_week_start", WEEKDAYS), ("pay_day", WEEKDAYS)):
            self.fields[name].choices = [(value, ui(label)) for value, label in choices]
        style_fields({k: self.fields[k] for k in ("logo_file", "remove_logo")})

    def clean_logo_file(self):
        upload = self.cleaned_data.get("logo_file")
        if not upload:
            return None
        if upload.size > LOGO_MAX_BYTES:
            raise forms.ValidationError(ui("The logo is too big (maximum 500 KB)."))
        data = upload.read()
        try:
            from PIL import Image

            with Image.open(io.BytesIO(data)) as img:
                img.verify()
                kind = img.format
        except Exception:
            raise forms.ValidationError(ui("This file is not a PNG, JPG or WEBP picture.")) from None
        if kind not in LOGO_TYPES:
            raise forms.ValidationError(ui("This file is not a PNG, JPG or WEBP picture."))
        return data, LOGO_TYPES[kind]

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get("remove_logo"):
            obj.logo, obj.logo_type = None, ""
        elif self.cleaned_data.get("logo_file"):
            obj.logo, obj.logo_type = self.cleaned_data["logo_file"]
        if commit:
            obj.save()
        return obj


class ColorInput(forms.TextInput):
    input_type = "color"


class ThemeForm(StyledModelForm):
    class Meta:
        model = AppSettings
        fields = ["theme_preset", "primary_color", "header_color", "background_color", "font", "base_font_size"]
        widgets = {"primary_color": ColorInput(), "header_color": ColorInput(), "background_color": ColorInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("primary_color", "header_color", "background_color"):
            self.fields[name].widget.attrs["class"] = "form-control form-control-color"
        self.fields["base_font_size"].widget.attrs.update(min=12, max=20)

    def clean(self):
        data = super().clean()
        # any main / top bar colour works: the text on it turns dark or light by itself (appsettings.theme_vars).
        # The page background carries dark text, so it has to stay light.
        bg = data.get("background_color")
        if bg and appsettings.contrast(bg, "#1d2b22") < 7:
            self.add_error("background_color", ui("This colour is too dark for a page background."))
        return data


class SecurityForm(StyledModelForm):
    class Meta:
        model = AppSettings
        fields = ["session_timeout_minutes"]


class DatabaseForm(forms.Form):
    """App Settings > Database: another PostgreSQL database for the real data (empty boxes: as in .env)."""

    NAME = forms.CharField(label="Database name", max_length=63)
    USER = forms.CharField(label="User name", max_length=63, required=False)
    PASSWORD = forms.CharField(
        label="Password", max_length=128, required=False, widget=forms.PasswordInput(render_value=False)
    )
    HOST = forms.CharField(label="Server (host)", max_length=255, required=False)
    PORT = forms.CharField(label="Port", max_length=6, required=False)

    def __init__(self, *args, saved=None, **kwargs):
        self.env = settings.DB_ENV
        self.saved = saved or {}
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.label = ui(field.label)
            default = self.env.get(name) or ""
            if name != "PASSWORD" and default:
                field.widget.attrs["placeholder"] = str(default)
        self.fields["NAME"].help_text = ui("The PostgreSQL database to use, e.g. plantation_2027")
        self.fields["USER"].help_text = ui("Empty: the user in .env")
        self.fields["HOST"].help_text = ui("Empty: the server in .env")
        self.fields["PORT"].help_text = ui("Empty: the port in .env")
        self.fields["PASSWORD"].help_text = ui("Empty: the password saved before, or the one in .env")
        self.fields["PASSWORD"].widget.attrs["autocomplete"] = "new-password"
        if not self.is_bound:
            self.initial = {k: v for k, v in self.saved.items() if k != "PASSWORD"}
        style_fields(self.fields)

    def clean_NAME(self):
        name = self.cleaned_data["NAME"].strip()
        if not name.replace("_", "").replace("-", "").isalnum():
            raise forms.ValidationError(ui("Use letters, digits, - and _ only."))
        return name

    def clean_PORT(self):
        port = (self.cleaned_data.get("PORT") or "").strip()
        if port and not port.isdigit():
            raise forms.ValidationError(ui("Enter a number, e.g. 5432."))
        return port

    def config(self):
        """The full connection settings: what was typed, the rest from .env (password: saved, then .env)."""
        d = self.cleaned_data
        cfg = {k: (str(d.get(k) or "").strip() or str(self.env.get(k) or "")) for k in ("NAME", "USER", "HOST", "PORT")}
        cfg["PASSWORD"] = d.get("PASSWORD") or self.saved.get("PASSWORD") or str(self.env.get("PASSWORD") or "")
        return cfg


class NotificationRuleForm(StyledModelForm):
    """App Settings > Notifications > add / change a notification (estate/notifications.py)."""

    weekdays = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = NotificationRule
        fields = [
            "name",
            "module",
            "trigger",
            "time",
            "weekdays",
            "block",
            "job_type",
            "recipients",
            "users",
            "title",
            "message",
            "enabled",
        ]

    def __init__(self, *args, **kwargs):
        from django.contrib.auth import get_user_model

        from estate import notifications
        from estate.forms import TimeInput

        super().__init__(*args, **kwargs)
        f = self.fields
        f["module"] = forms.ChoiceField(choices=notifications.modules(), label=ui("Module"))
        f["module"].widget.attrs["class"] = "form-select"
        f["trigger"].choices = [(k, ui(v)) for k, v in f["trigger"].choices]
        f["recipients"].choices = [(k, ui(v)) for k, v in f["recipients"].choices]
        f["weekdays"].choices = [(str(v), ui(label)) for v, label in WEEKDAYS]
        f["weekdays"].label = ui("Days")
        f["time"].widget = TimeInput(attrs={"class": "form-control"})
        f["users"].widget = forms.CheckboxSelectMultiple(attrs={"class": "btn-check"})
        f["users"].queryset = get_user_model().objects.filter(is_active=True).order_by("username")
        f["message"].widget.attrs["rows"] = 4
        f["users"].required = False
        if self.instance.pk:
            self.initial["weekdays"] = [str(d) for d in self.instance.days]
        else:
            self.initial.setdefault("weekdays", ["0", "1", "2", "3", "4", "5"])

    def clean_weekdays(self):
        # stored as "0,1,2,3,4,5" (0 = Monday): made here, before the model checks the value's length
        days = sorted(
            {int(x) for x in self.cleaned_data.get("weekdays") or [] if str(x).isdigit() and 0 <= int(x) <= 6}
        )
        return ",".join(str(x) for x in days)

    def clean(self):
        from estate import notifications
        from estate.registry import get as get_cfg

        d = super().clean()
        cfg = get_cfg(d.get("module") or "")
        names = {x.name for x in cfg.model._meta.get_fields()} if cfg else set()
        if d.get("block") and "block" not in names:
            self.add_error("block", ui("This module has no plot."))
        if d.get("job_type") and "job_type" not in names:
            self.add_error("job_type", ui("This module has no work type."))
        if d.get("trigger") == "due" and d.get("module") not in notifications.DUE_FIELDS:
            self.add_error("trigger", ui("Only Fertilizer & Field Work has a due date (Next due date)."))
        if d.get("recipients") == "users" and not d.get("users"):
            self.add_error("users", ui("Choose who gets it."))
        if not d.get("weekdays"):
            self.add_error("weekdays", ui("Choose at least one day."))
        return d
