from django.core.management.base import BaseCommand

from monitor.ipmi_checker import checar_host
from monitor.models import CheckResult, Host


class Command(BaseCommand):
    help = "Roda o health-check de todos os hosts ativos (ideal para cron)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--host-id",
            type=int,
            help="Roda apenas para um host específico (pelo ID).",
        )

    def handle(self, *args, **options):
        hosts = Host.objects.filter(ativo=True)
        if options.get("host_id"):
            hosts = hosts.filter(pk=options["host_id"])

        if not hosts.exists():
            self.stdout.write(self.style.WARNING("Nenhum host ativo encontrado."))
            return

        for host in hosts:
            dados = checar_host(host)
            CheckResult.objects.create(host=host, **dados)

            cor = {
                "OK": self.style.SUCCESS,
                "ALERTA": self.style.WARNING,
                "CRITICO": self.style.ERROR,
                "INACESSIVEL": self.style.ERROR,
            }.get(dados["status"], self.style.NOTICE)

            self.stdout.write(cor(f"[{dados['status']}] {host.hostname} ({host.ip})"))
            for p in dados["problemas"]:
                self.stdout.write(f"    - {p}")
