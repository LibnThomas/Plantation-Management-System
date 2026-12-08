from django.contrib import admin

from . import models as m
from .registry import MODULES

admin.site.site_header = "Plantation Management System - Admin"
admin.site.site_title = "PMS Admin"


class ViewOnly:
    """Rows that belong to another entry and are worked out by its page (the Daily Labour Count's wage lines,
    the harvest a processing batch used): shown here, changed only on that page so its totals stay right."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PayLineInline(ViewOnly, admin.TabularInline):
    model = m.GroupWorkPayLine
    fields = readonly_fields = ["workers", "wage"]
    extra = 0


class ProcessingInputInline(ViewOnly, admin.TabularInline):
    model = m.ProcessingInput
    fields = readonly_fields = ["harvest", "quantity"]
    extra = 0


INLINES = {m.GroupWorkEntry: [PayLineInline], m.ProcessingBatch: [ProcessingInputInline]}

for cfg in MODULES:
    m2m = {f.name for f in cfg.model._meta.many_to_many}
    attrs = {
        "list_display": [f for f in cfg.list_fields if f not in m2m],  # the admin can't list many-to-many
        "search_fields": cfg.search_fields,
        "list_filter": cfg.filter_fields,
        "list_per_page": 50,
        "inlines": INLINES.get(cfg.model, []),
    }
    if cfg.date_field:
        attrs["date_hierarchy"] = cfg.date_field
    admin.site.register(cfg.model, type(f"{cfg.model.__name__}Admin", (admin.ModelAdmin,), attrs))

admin.site.register(m.SavedReport)


@admin.register(m.GroupWorkPayLine)
class GroupWorkPayLineAdmin(ViewOnly, admin.ModelAdmin):
    list_display = ["entry", "workers", "wage"]
    list_filter = ["entry__job_type"]
    list_select_related = ["entry"]
    date_hierarchy = "entry__date"
    list_per_page = 50


@admin.register(m.ProcessingInput)
class ProcessingInputAdmin(ViewOnly, admin.ModelAdmin):
    list_display = ["batch", "harvest", "quantity"]
    list_filter = ["batch__product"]
    list_select_related = ["batch", "harvest"]
    search_fields = ["batch__batch_no"]
    date_hierarchy = "batch__date"
    list_per_page = 50
