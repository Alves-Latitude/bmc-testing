from django.contrib import admin

from .models import CheckResult, FirmwareMinimo, Host


@admin.register(Host)
class HostAdmin(admin.ModelAdmin):
    list_display = ("hostname", "ip", "modelo", "datacenter", "ativo")
    list_filter = ("datacenter", "ativo")
    search_fields = ("hostname", "ip", "modelo")


@admin.register(CheckResult)
class CheckResultAdmin(admin.ModelAdmin):
    list_display = ("host", "status", "executado_em", "tempo_resposta")
    list_filter = ("status",)
    date_hierarchy = "executado_em"


@admin.register(FirmwareMinimo)
class FirmwareMinimoAdmin(admin.ModelAdmin):
    list_display = ("modelo", "versao_minima", "observacoes")
    search_fields = ("modelo",)
