from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models

LANGUAGE_CODES = ("en", "ml", "hi", "ta")


class Label(models.Model):
    """
    Every text shown in the app (field names, menu items, buttons, messages) in four languages.
    The customer can rename anything by editing `en` (or any language); `default` keeps the
    original wording so it can be restored.
    """

    key = models.CharField("Key", max_length=255, unique=True)
    group = models.CharField("Group", max_length=60, db_index=True)
    default = models.TextField("Original text")
    en = models.TextField("English", blank=True)
    ml = models.TextField("Malayalam", blank=True)
    hi = models.TextField("Hindi", blank=True)
    ta = models.TextField("Tamil", blank=True)
    updated_at = models.DateTimeField("Updated at", auto_now=True)

    class Meta:
        ordering = ["group", "key"]
        indexes = [models.Index(fields=["updated_at"])]
        verbose_name = "Label"

    def __str__(self):
        return self.en or self.default

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from . import i18n

        i18n.recheck()  # this worker shows the change on its next page

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        from . import i18n

        i18n.recheck()
        return result


class UserPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="pms_preference")
    language = models.CharField("Language", max_length=5, default="en")
    text_size = models.PositiveSmallIntegerField("Text size (%)", default=100)

    def __str__(self):
        return f"{self.user} ({self.language})"


# ---------------------------------------------------------------------------
# App Settings (admin only): estate profile, theme, security, subscription
# ---------------------------------------------------------------------------
HEX_COLOR = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a colour like #1f5f3f")
MONTH = [MinValueValidator(1), MaxValueValidator(12)]


class FontChoice(models.Model):
    """Fonts the admin can pick for the app (starting list comes from a migration)."""

    name = models.CharField("Font", max_length=60, unique=True)
    css_stack = models.CharField("CSS font list", max_length=200)
    sort_order = models.PositiveSmallIntegerField("Order", default=0)
    is_active = models.BooleanField("Active", default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Font"

    def __str__(self):
        return self.name


class ThemePreset(models.Model):
    """Ready-made colour sets (starting list comes from a migration)."""

    name = models.CharField("Theme", max_length=60, unique=True)
    name_ml = models.CharField("Name (Malayalam)", max_length=60, blank=True)
    name_hi = models.CharField("Name (Hindi)", max_length=60, blank=True)
    name_ta = models.CharField("Name (Tamil)", max_length=60, blank=True)
    primary_color = models.CharField("Main colour", max_length=7, validators=[HEX_COLOR])
    header_color = models.CharField("Top bar colour", max_length=7, validators=[HEX_COLOR])
    background_color = models.CharField("Page background", max_length=7, validators=[HEX_COLOR])
    sort_order = models.PositiveSmallIntegerField("Order", default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Theme preset"

    def __str__(self):
        from django.utils import translation

        lang = (translation.get_language() or "en")[:2]
        return (getattr(self, f"name_{lang}", "") if lang != "en" else "") or self.name


WEEKDAYS = [
    (0, "Monday"),
    (1, "Tuesday"),
    (2, "Wednesday"),
    (3, "Thursday"),
    (4, "Friday"),
    (5, "Saturday"),
    (6, "Sunday"),
]
PAY_PERIODS = [("week", "Weekly"), ("month", "Monthly")]


class AppSettings(models.Model):
    """One row (id = 1) with the settings of this installation. Shared by real and demo data."""

    # estate profile
    estate_name = models.CharField("Estate name", max_length=120, default="My Cardamom Estate")
    address = models.TextField("Address", blank=True)
    phone = models.CharField("Phone", max_length=40, blank=True)
    email = models.EmailField("Email", blank=True)
    logo = models.BinaryField("Logo", blank=True, null=True, editable=False)
    logo_type = models.CharField(max_length=40, blank=True, editable=False)
    currency_symbol = models.CharField("Currency symbol", max_length=5, default="₹")
    financial_year_start_month = models.PositiveSmallIntegerField(
        "Financial year starts in month", default=4, validators=MONTH, help_text="1 = January ... 12 = December"
    )
    crop_season_start_month = models.PositiveSmallIntegerField(
        "Crop season starts in month", default=8, validators=MONTH, help_text="1 = January ... 12 = December"
    )
    employee_code_prefix = models.CharField("Employee code prefix", max_length=8, default="EMP")
    batch_no_prefix = models.CharField("Processing batch prefix", max_length=8, default="PB")
    work_hours_per_day = models.DecimalField(
        "Hours in a full working day",
        max_digits=4,
        decimal_places=2,
        default=8,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
        help_text="Used to work out harvest per person and per hour (OT is counted in hours)",
    )
    # Generate Payroll: the period it starts with (each time it can be changed there)
    pay_period = models.CharField(
        "Usual pay period",
        max_length=5,
        choices=PAY_PERIODS,
        default="week",
        help_text="The period Generate Payroll starts with; it can be changed there every time",
    )
    pay_week_start = models.PositiveSmallIntegerField("Pay week starts on", choices=WEEKDAYS, default=0)
    pay_day = models.PositiveSmallIntegerField(
        "Pay week ends on (pay day)", choices=WEEKDAYS, default=5, help_text="e.g. Monday to Saturday, paid on Saturday"
    )
    # Send by WhatsApp (estate/whatsapp.py)
    whatsapp_country_code = models.CharField(
        "Country code for phone numbers",
        max_length=4,
        default="91",
        validators=[RegexValidator(r"^\d{1,4}$", "Digits only, e.g. 91")],
        help_text="Added to 10-digit numbers when sending by WhatsApp (91 = India)",
    )
    # push notifications (core/push.py): the keys that sign them, made the first time they are needed
    push_private_key = models.TextField(blank=True, editable=False)
    push_public_key = models.CharField(max_length=120, blank=True, editable=False)
    whatsapp_number = models.CharField(
        "WhatsApp number for harvest and processing",
        max_length=20,
        blank=True,
        help_text="Filled in when a harvest or processing batch is sent by WhatsApp (it can be changed each time)",
    )
    # theme
    theme_preset = models.ForeignKey(
        ThemePreset, verbose_name="Theme", null=True, blank=True, on_delete=models.SET_NULL
    )
    primary_color = models.CharField("Main colour", max_length=7, default="#1f5f3f", validators=[HEX_COLOR])
    header_color = models.CharField("Top bar colour", max_length=7, default="#174a31", validators=[HEX_COLOR])
    background_color = models.CharField("Page background", max_length=7, default="#f4f6f4", validators=[HEX_COLOR])
    font = models.ForeignKey(FontChoice, verbose_name="Font", null=True, blank=True, on_delete=models.SET_NULL)
    base_font_size = models.PositiveSmallIntegerField(
        "Text size (px)", default=15, validators=[MinValueValidator(12), MaxValueValidator(20)]
    )
    # security
    session_timeout_minutes = models.PositiveIntegerField(
        "Log out after inactivity (minutes)", default=0, help_text="0 = stay logged in"
    )
    # subscription: the expiry date is set by a renewal code or by the master login (core/subscription.py)
    install_id = models.CharField("Installation ID", max_length=20, blank=True, editable=False)
    sub_valid_until = models.DateField(
        "Expiry date", null=True, blank=True, editable=False, help_text="Empty = no expiry"
    )
    # database backups (core/backups.py): only the master login sees and changes these
    backup_dir = models.CharField(
        "Backup folder", max_length=500, blank=True, help_text="Empty = the default folder (BACKUP_DIR in .env)"
    )
    monthly_backups = models.BooleanField("Monthly backup", default=True)
    yearly_backups = models.BooleanField("Yearly backup", default=True)
    last_backup_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_backup_file = models.CharField(max_length=500, blank=True, editable=False)
    last_backup_error = models.TextField(blank=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "App settings"
        verbose_name_plural = "App settings"

    def __str__(self):
        return self.estate_name

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class ActivityLog(models.Model):
    """Who added, changed or deleted what (admin can review it in App Settings)."""

    at = models.DateTimeField("When", auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="User", null=True, blank=True, on_delete=models.SET_NULL
    )
    action = models.CharField("Action", max_length=10)  # add / change / delete
    model = models.CharField("Record type", max_length=60)
    object_id = models.CharField("Record ID", max_length=40)
    summary = models.CharField("Record", max_length=200)
    demo = models.BooleanField("In demo mode", default=False)

    class Meta:
        ordering = ["-at"]
        indexes = [models.Index(fields=["user", "-at"])]
        verbose_name = "Activity"
        verbose_name_plural = "Activity log"

    def __str__(self):
        return f"{self.at:%d/%m/%y %H:%M} {self.user} {self.action} {self.summary}"


class MasterAccount(models.Model):
    """The master login (the supplier's own login). Made by `migrate` (core/master.py), hidden from the
    estate's administrators, never locked by the subscription. It sets the expiry date, makes renewal
    codes and makes / restores database backups."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="master_account")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Master login"

    def __str__(self):
        return f"Master login: {self.user.username}"


class SubscriptionLog(models.Model):
    """Every change of the expiry date: who, how and when."""

    SOURCES = [
        ("install", "Install (.env)"),
        ("code", "Renewal code"),
        ("master", "Master login"),
    ]

    changed_at = models.DateTimeField(auto_now_add=True)
    username = models.CharField(max_length=150, blank=True)
    source = models.CharField(max_length=10, choices=SOURCES)
    old_date = models.DateField(null=True, blank=True)
    new_date = models.DateField(null=True, blank=True)
    code = models.CharField(max_length=40, blank=True, db_index=True)  # a renewal code works only once
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-changed_at", "-id"]

    def __str__(self):
        return f"{self.changed_at:%Y-%m-%d} {self.source}: {self.old_date} -> {self.new_date}"


class ModuleSetting(models.Model):
    """On / off switch of one module (core/modules.py). Only the master login changes it. A module without
    a row here is on."""

    key = models.CharField(max_length=40, primary_key=True)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return f"{self.key}: {'on' if self.enabled else 'off'}"


class PushDevice(models.Model):
    """A browser (laptop, phone) where someone turned on PMS notifications (core/push.py)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_devices")
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    label = models.CharField("Device", max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["user__username", "-created_at"]
        verbose_name = "Notification device"

    def __str__(self):
        return f"{self.user} - {self.label or self.endpoint[:40]}"
