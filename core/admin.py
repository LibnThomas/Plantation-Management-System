from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from .master import is_master
from .models import ActivityLog, FontChoice, Label, ThemePreset, UserPreference


@admin.register(Label)
class LabelAdmin(admin.ModelAdmin):
    list_display = ["key", "group", "en", "ml", "hi", "ta"]
    list_filter = ["group"]
    search_fields = ["key", "default", "en", "ml", "hi", "ta"]


admin.site.register(UserPreference)


@admin.register(FontChoice)
class FontChoiceAdmin(admin.ModelAdmin):
    list_display = ["name", "css_stack", "sort_order", "is_active"]


@admin.register(ThemePreset)
class ThemePresetAdmin(admin.ModelAdmin):
    list_display = ["name", "primary_color", "header_color", "background_color", "sort_order"]


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ["at", "user", "action", "model", "summary"]
    list_filter = ["action", "model"]
    search_fields = ["summary"]

    def has_module_permission(self, request):
        return is_master(request.user)  # like App Settings > Activity log: the master login only

    def has_view_permission(self, request, obj=None):
        return is_master(request.user)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return is_master(request.user)


User = get_user_model()
admin.site.unregister(User)


@admin.register(User)
class PMSUserAdmin(UserAdmin):
    """Admin / Users: the master login is not listed (and can't be opened or changed) for anyone but itself."""

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if is_master(request.user) else qs.filter(master_account__isnull=True)
