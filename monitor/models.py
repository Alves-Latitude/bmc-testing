from django.db import models
from django.urls import reverse


class Host(models.Model):
    """Representa um BMC (iDRAC, Supermicro IPMI, ASUS BMC, etc)."""

    hostname = models.CharField("Hostname", max_length=100)
    ip = models.GenericIPAddressField("IP do BMC", unique=True)
    modelo = models.CharField("Modelo", max_length=100, blank=True)
    datacenter = models.CharField("Datacenter", max_length=50, blank=True)
    usuario = models.CharField("Usuário IPMI", max_length=50, default="root")
    senha = models.CharField(
        "Senha IPMI",
        max_length=100,
        help_text="Armazenada em texto puro neste protótipo — "
        "para produção, migre para variáveis de ambiente ou um cofre (Vault/SOPS).",
    )
    ativo = models.BooleanField("Monitorar", default=True)
    timeout_sensores = models.PositiveIntegerField(
        "Timeout de sensores (segundos)",
        default=60,
        help_text="Alguns servidores (ex: Dell com muitos discos/PSUs) demoram mais "
        "para listar sensores via IPMI. Aumente aqui se estiver dando timeout "
        "só nesse host — o padrão de 60s é suficiente pra maioria.",
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["datacenter", "hostname"]

    def __str__(self):
        return f"{self.hostname} ({self.ip})"

    def get_absolute_url(self):
        return reverse("monitor:host_detail", args=[self.pk])

    @property
    def ultimo_resultado(self):
        return self.resultados.order_by("-executado_em").first()


class CheckResult(models.Model):
    """Resultado de uma execução de health-check num Host."""

    STATUS_CHOICES = [
        ("OK", "OK"),
        ("ALERTA", "Alerta"),
        ("CRITICO", "Crítico"),
        ("INACESSIVEL", "Inacessível"),
    ]

    host = models.ForeignKey(Host, on_delete=models.CASCADE, related_name="resultados")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="OK")
    power_status = models.CharField(max_length=100, blank=True)
    sol_habilitado = models.BooleanField(null=True, blank=True)
    sol_criptografia = models.BooleanField(null=True, blank=True)
    sol_autenticacao = models.BooleanField(null=True, blank=True)
    sol_bruto = models.TextField(blank=True)
    firmware = models.CharField(max_length=100, blank=True)
    mc_bruto = models.TextField(blank=True)
    problemas = models.JSONField(default=list, blank=True)
    sensores_criticos = models.JSONField(default=list, blank=True)
    sensores_todos = models.JSONField(default=list, blank=True)
    erro = models.CharField(max_length=255, blank=True)
    tempo_resposta = models.FloatField(default=0.0)
    executado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-executado_em"]

    def __str__(self):
        return f"{self.host.hostname} - {self.status} - {self.executado_em:%d/%m/%Y %H:%M}"


class FirmwareMinimo(models.Model):
    """Versão mínima de firmware esperada por modelo de hardware.
    Cadastrado via Django Admin — o modelo aqui precisa bater exatamente
    (ignorando maiúsculas/minúsculas) com o campo 'Modelo' do Host."""

    modelo = models.CharField(
        "Modelo",
        max_length=100,
        unique=True,
        help_text="Deve corresponder ao campo 'Modelo' cadastrado no Host, ex: 'PowerEdge R6615'.",
    )
    versao_minima = models.CharField(
        "Versão mínima",
        max_length=50,
        help_text="Ex: 3.10, 6.10.30.00",
    )
    observacoes = models.CharField("Observações", max_length=255, blank=True)

    class Meta:
        ordering = ["modelo"]
        verbose_name = "Firmware mínimo"
        verbose_name_plural = "Firmwares mínimos"

    def __str__(self):
        return f"{self.modelo} >= {self.versao_minima}"
