import csv
import io
import threading

from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import HostForm
from .firmware_checker import verificar_firmware
from .ipmi_checker import ESTADOS_CRITICOS, checar_host
from .models import CheckResult, Host

# Trava simples para não disparar duas rodadas de "testar todos" ao mesmo tempo
_lock_execucao = threading.Lock()
_execucao_em_andamento = {"ativo": False}
_progresso = {"total": 0, "concluidos": 0, "host_atual": "", "host_atual_id": None}
_hosts_em_execucao = set()


def _salvar_resultado(host, dados):
    CheckResult.objects.create(
        host=host,
        status=dados["status"],
        power_status=dados["power_status"],
        sol_habilitado=dados["sol_habilitado"],
        sol_criptografia=dados["sol_criptografia"],
        sol_autenticacao=dados["sol_autenticacao"],
        sol_bruto=dados["sol_bruto"],
        firmware=dados["firmware"],
        mc_bruto=dados["mc_bruto"],
        problemas=dados["problemas"],
        sensores_criticos=dados["sensores_criticos"],
        sensores_todos=dados["sensores_todos"],
        erro=dados["erro"],
        tempo_resposta=dados["tempo_resposta"],
    )


def _rodar_check_async(host_id):
    _hosts_em_execucao.add(host_id)
    try:
        try:
            host = Host.objects.get(pk=host_id)
        except Host.DoesNotExist:
            return
        dados = checar_host(host)
        verificar_firmware(host, dados)
        _salvar_resultado(host, dados)
    finally:
        _hosts_em_execucao.discard(host_id)


def _rodar_todos_async(host_ids):
    _progresso.update(total=len(host_ids), concluidos=0, host_atual="", host_atual_id=None)
    try:
        for host_id in host_ids:
            try:
                host = Host.objects.get(pk=host_id)
            except Host.DoesNotExist:
                # Host foi removido enquanto a verificação em lote estava rodando — ignora e segue
                _progresso["concluidos"] += 1
                continue
            _progresso["host_atual"] = host.hostname
            _progresso["host_atual_id"] = host.pk
            dados = checar_host(host)
            verificar_firmware(host, dados)
            _salvar_resultado(host, dados)
            _progresso["concluidos"] += 1
    finally:
        _progresso["host_atual"] = ""
        _progresso["host_atual_id"] = None
        _execucao_em_andamento["ativo"] = False


def dashboard(request):
    hosts = Host.objects.filter(ativo=True)

    resumo = {"OK": 0, "ALERTA": 0, "CRITICO": 0, "INACESSIVEL": 0, "SEM_DADOS": 0}
    linhas = []
    for host in hosts:
        ultimo = host.ultimo_resultado
        if ultimo:
            resumo[ultimo.status] = resumo.get(ultimo.status, 0) + 1
        else:
            resumo["SEM_DADOS"] += 1
        linhas.append({
            "host": host,
            "ultimo": ultimo,
            "falhou": bool(ultimo and ultimo.status != "OK"),
        })

    # Ordena: crítico/inacessível primeiro
    prioridade = {"CRITICO": 0, "INACESSIVEL": 1, "ALERTA": 2, "OK": 3}
    linhas.sort(key=lambda x: prioridade.get(x["ultimo"].status if x["ultimo"] else "OK", 4))

    contexto = {
        "linhas": linhas,
        "resumo": resumo,
        "total_hosts": hosts.count(),
        "execucao_em_andamento": _execucao_em_andamento["ativo"],
    }
    return render(request, "monitor/dashboard.html", contexto)


def host_list(request):
    hosts = Host.objects.all()
    return render(request, "monitor/host_list.html", {"hosts": hosts})


def host_create(request):
    if request.method == "POST":
        form = HostForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Host adicionado com sucesso.")
            return redirect("monitor:host_list")
    else:
        form = HostForm()
    return render(request, "monitor/host_form.html", {"form": form, "titulo": "Novo Host"})


def host_edit(request, pk):
    host = get_object_or_404(Host, pk=pk)
    if request.method == "POST":
        form = HostForm(request.POST, instance=host)
        if form.is_valid():
            form.save()
            messages.success(request, "Host atualizado.")
            return redirect("monitor:host_list")
    else:
        form = HostForm(instance=host)

    ultimo_tempo = None
    sugestao_timeout = None
    ultimo = host.ultimo_resultado
    if ultimo and ultimo.tempo_resposta:
        ultimo_tempo = ultimo.tempo_resposta
        # Sugere o tempo medido + 30s de margem, arredondado para a dezena acima
        sugestao_timeout = int(((ultimo_tempo + 30) // 10) + 1) * 10

    return render(request, "monitor/host_form.html", {
        "form": form,
        "titulo": f"Editar {host.hostname}",
        "ultimo_tempo": ultimo_tempo,
        "sugestao_timeout": sugestao_timeout,
    })


@require_POST
def host_delete(request, pk):
    host = get_object_or_404(Host, pk=pk)
    host.delete()
    messages.success(request, "Host removido.")
    return redirect("monitor:host_list")


def _desde_quando(host, campo, limite=500):
    """
    Descobre o valor atual de um campo (ex: 'firmware', 'sol_habilitado') e desde
    quando ele está nesse valor, andando para trás no histórico do host.

    Retorna (valor_atual, data_desde, aproximado).
    'aproximado' é True se batemos no limite de registros sem achar a mudança
    real (ou seja, pode estar estável há ainda mais tempo do que mostramos).
    """
    resultados = list(host.resultados.order_by("-executado_em")[:limite])
    if not resultados:
        return None, None, False

    valor_atual = getattr(resultados[0], campo)
    data_desde = resultados[0].executado_em
    aproximado = False

    for r in resultados[1:]:
        if getattr(r, campo) != valor_atual:
            break
        data_desde = r.executado_em
    else:
        # Percorreu tudo sem achar mudança — se bateu no limite, é aproximado
        if len(resultados) == limite:
            aproximado = True

    return valor_atual, data_desde, aproximado


def _classe_bool(valor, verdadeiro="ok", falso="alerta"):
    """Retorna a classe CSS de cor para um valor booleano (ou vazio se None)."""
    if valor is None:
        return ""
    return verdadeiro if valor else falso


def _classe_power(power_valor):
    """Retorna 'ok' se o texto indicar energia ligada, 'alerta' se desligada."""
    if not power_valor:
        return ""
    baixo = power_valor.lower()
    if "on" in baixo:
        return "ok"
    if "off" in baixo:
        return "alerta"
    return ""


def calcular_diff(atual, anterior):
    """Compara dois CheckResult consecutivos e retorna um dicionário
    descrevendo o que mudou entre eles."""
    problemas_atual = set(atual.problemas or [])
    problemas_anterior = set(anterior.problemas or [])
    sensores_atual = set(atual.sensores_criticos or [])
    sensores_anterior = set(anterior.sensores_criticos or [])

    diff = {
        "anterior_data": anterior.executado_em,
        "status_mudou": atual.status != anterior.status,
        "status_anterior": anterior.get_status_display(),
        "status_atual": atual.get_status_display(),
        "power_mudou": atual.power_status != anterior.power_status,
        "power_anterior": anterior.power_status or "—",
        "power_atual": atual.power_status or "—",
        "sol_mudou": atual.sol_habilitado != anterior.sol_habilitado,
        "sol_anterior": anterior.sol_habilitado,
        "sol_atual": atual.sol_habilitado,
        "firmware_mudou": atual.firmware != anterior.firmware,
        "firmware_anterior": anterior.firmware or "—",
        "firmware_atual": atual.firmware or "—",
        "sensores_pioraram": sorted(sensores_atual - sensores_anterior),
        "sensores_melhoraram": sorted(sensores_anterior - sensores_atual),
        "problemas_novos": sorted(problemas_atual - problemas_anterior),
        "problemas_resolvidos": sorted(problemas_anterior - problemas_atual),
    }
    diff["houve_mudanca"] = any([
        diff["status_mudou"],
        diff["power_mudou"],
        diff["sol_mudou"],
        diff["firmware_mudou"],
        diff["sensores_pioraram"],
        diff["sensores_melhoraram"],
        diff["problemas_novos"],
        diff["problemas_resolvidos"],
    ])
    return diff


STATUS_VALOR_GRAFICO = {"INACESSIVEL": 0, "CRITICO": 1, "ALERTA": 2, "OK": 3}


def host_detail(request, pk):
    host = get_object_or_404(Host, pk=pk)
    historico = list(host.resultados.all()[:30])
    ultimo = host.ultimo_resultado

    sensores = []
    if ultimo and ultimo.sensores_todos:
        for s in ultimo.sensores_todos:
            estado = (s.get("estado") or "").lower()
            if estado in ESTADOS_CRITICOS:
                classe = "critico"
            elif estado == "ok":
                classe = "ok"
            else:
                classe = "neutro"
            sensores.append({**s, "classe": classe})

    diff = None
    if len(historico) >= 2:
        diff = calcular_diff(historico[0], historico[1])

    resumo_estabilidade = None
    if ultimo:
        status_valor, status_desde, status_aprox = _desde_quando(host, "status")
        firmware_valor, firmware_desde, firmware_aprox = _desde_quando(host, "firmware")
        sol_valor, sol_desde, sol_aprox = _desde_quando(host, "sol_habilitado")
        power_valor, power_desde, power_aprox = _desde_quando(host, "power_status")

        resumo_estabilidade = {
            "status_valor": status_valor,
            "status_valor_display": dict(CheckResult.STATUS_CHOICES).get(status_valor, status_valor),
            "status_classe": (status_valor or "").lower(),
            "status_desde": status_desde,
            "status_aprox": status_aprox,
            "firmware_valor": firmware_valor,
            "firmware_desde": firmware_desde,
            "firmware_aprox": firmware_aprox,
            "sol_valor": sol_valor,
            "sol_classe": _classe_bool(sol_valor),
            "sol_desde": sol_desde,
            "sol_aprox": sol_aprox,
            "power_valor": power_valor,
            "power_classe": _classe_power(power_valor),
            "power_desde": power_desde,
            "power_aprox": power_aprox,
        }

    # Dados para o gráfico: ordem cronológica (mais antigo primeiro)
    historico_cronologico = list(reversed(historico))
    grafico_dados = [
        {
            "data": r.executado_em.strftime("%d/%m %H:%M"),
            "status": r.status,
            "status_label": r.get_status_display(),
            "valor": STATUS_VALOR_GRAFICO.get(r.status, 0),
            "tempo": round(r.tempo_resposta, 2) if r.tempo_resposta else 0,
        }
        for r in historico_cronologico
    ]

    uptime_percentual = None
    if historico:
        ok_count = sum(1 for r in historico if r.status == "OK")
        uptime_percentual = round((ok_count / len(historico)) * 100, 1)

    return render(request, "monitor/host_detail.html", {
        "host": host,
        "historico": historico,
        "ultimo": ultimo,
        "sensores": sensores,
        "diff": diff,
        "resumo_estabilidade": resumo_estabilidade,
        "grafico_dados": grafico_dados,
        "uptime_percentual": uptime_percentual,
    })


@require_POST
def rodar_check(request, pk):
    """Dispara o check de um host em background.
    Se chamado via fetch (JS), responde JSON. Senão, redireciona (fallback sem JS)."""
    host = get_object_or_404(Host, pk=pk)
    thread = threading.Thread(target=_rodar_check_async, args=(host.pk,), daemon=True)
    thread.start()

    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"iniciado": True})

    messages.info(request, f"Verificação de {host.hostname} iniciada.")
    return redirect(request.META.get("HTTP_REFERER", reverse("monitor:dashboard")))


def host_status(request, pk):
    """Endpoint de polling por host individual, usado pela animação de linha no dashboard."""
    host = get_object_or_404(Host, pk=pk)
    em_execucao = host.pk in _hosts_em_execucao

    resultado = None
    if not em_execucao:
        ultimo = host.ultimo_resultado
        if ultimo:
            resultado = {
                "status": ultimo.status,
                "status_display": ultimo.get_status_display(),
                "executado_em": ultimo.executado_em.strftime("%d/%m/%Y %H:%M"),
                "problemas": ultimo.problemas,
                "sensores_criticos": ultimo.sensores_criticos,
                "sol_habilitado": ultimo.sol_habilitado,
            }

    return JsonResponse({"em_execucao": em_execucao, "resultado": resultado})


@require_POST
def rodar_todos(request):
    """Dispara o check de todos os hosts ativos em background."""
    with _lock_execucao:
        if _execucao_em_andamento["ativo"]:
            messages.warning(request, "Já existe uma verificação em andamento.")
            return redirect("monitor:dashboard")
        _execucao_em_andamento["ativo"] = True

    host_ids = list(Host.objects.filter(ativo=True).values_list("pk", flat=True))
    thread = threading.Thread(target=_rodar_todos_async, args=(host_ids,), daemon=True)
    thread.start()
    messages.info(request, f"Verificação de {len(host_ids)} host(s) iniciada em segundo plano.")
    return redirect("monitor:dashboard")


def status_execucao(request):
    """Endpoint de polling: informa progresso da verificação em andamento."""
    return JsonResponse({
        "em_andamento": _execucao_em_andamento["ativo"],
        "total": _progresso["total"],
        "concluidos": _progresso["concluidos"],
        "host_atual": _progresso["host_atual"],
        "host_atual_id": _progresso["host_atual_id"],
    })


def _linha_relatorio(host):
    """Monta os dados de uma linha de relatório (CSV/PDF) a partir do último resultado do host."""
    ultimo = host.ultimo_resultado
    if not ultimo:
        return {
            "hostname": host.hostname,
            "ip": str(host.ip),
            "datacenter": host.datacenter or "—",
            "modelo": host.modelo or "—",
            "status": "Sem dados",
            "sol": "—",
            "firmware": "—",
            "power": "—",
            "data": "—",
            "problemas": "",
        }

    if ultimo.sol_habilitado is True:
        sol = "Habilitado"
    elif ultimo.sol_habilitado is False:
        sol = "Desabilitado"
    else:
        sol = "—"

    problemas_lista = list(ultimo.sensores_criticos or []) + list(ultimo.problemas or [])

    return {
        "hostname": host.hostname,
        "ip": str(host.ip),
        "datacenter": host.datacenter or "—",
        "modelo": host.modelo or "—",
        "status": ultimo.get_status_display(),
        "sol": sol,
        "firmware": ultimo.firmware or "—",
        "power": ultimo.power_status or "—",
        "data": ultimo.executado_em.strftime("%d/%m/%Y %H:%M"),
        "problemas": "; ".join(problemas_lista) if problemas_lista else "Nenhum",
    }


def exportar_csv(request):
    """Exporta o último resultado de todos os hosts ativos em CSV."""
    hosts = Host.objects.filter(ativo=True)
    agora = timezone.now()

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="bmc-testing_{agora:%Y%m%d_%H%M}.csv"'
    response.write("\ufeff")  # BOM para o Excel abrir acentuação corretamente

    writer = csv.writer(response)
    writer.writerow([
        "Hostname", "IP", "Datacenter", "Modelo", "Status", "SOL",
        "Firmware", "Power", "Última verificação", "Problemas/Sensores críticos",
    ])
    for host in hosts:
        linha = _linha_relatorio(host)
        writer.writerow([
            linha["hostname"], linha["ip"], linha["datacenter"], linha["modelo"],
            linha["status"], linha["sol"], linha["firmware"], linha["power"],
            linha["data"], linha["problemas"],
        ])

    return response


def exportar_pdf(request):
    """Exporta o último resultado de todos os hosts ativos em PDF."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    hosts = Host.objects.filter(ativo=True)
    agora = timezone.now()

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        topMargin=1.3 * cm,
        bottomMargin=1.3 * cm,
        leftMargin=1.3 * cm,
        rightMargin=1.3 * cm,
    )
    styles = getSampleStyleSheet()
    elementos = [
        Paragraph("BMC Testing — Relatório de Verificação", styles["Title"]),
        Paragraph(f"Gerado em {agora:%d/%m/%Y %H:%M}", styles["Normal"]),
        Spacer(1, 0.5 * cm),
    ]

    cabecalho = ["Host", "IP", "DC", "Modelo", "Status", "SOL", "Firmware", "Última verificação", "Problemas"]
    dados = [cabecalho]

    for host in hosts:
        linha = _linha_relatorio(host)
        dados.append([
            linha["hostname"], linha["ip"], linha["datacenter"], linha["modelo"],
            linha["status"], linha["sol"], linha["firmware"], linha["data"], linha["problemas"],
        ])

    tabela = Table(
        dados,
        repeatRows=1,
        colWidths=[3.4 * cm, 2.6 * cm, 1.8 * cm, 3.2 * cm, 2.2 * cm, 2.2 * cm, 2.6 * cm, 3.2 * cm, 6.4 * cm],
    )
    tabela.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1a1a2e")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
    ]))
    elementos.append(tabela)
    doc.build(elementos)

    buffer.seek(0)
    filename = f"bmc-testing_{agora:%Y%m%d_%H%M}.pdf"
    return HttpResponse(
        buffer.getvalue(),
        content_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
