import threading

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .forms import HostForm
from .ipmi_checker import ESTADOS_CRITICOS, checar_host
from .models import CheckResult, Host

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
        firmware=dados["firmware"],
        problemas=dados["problemas"],
        sensores_criticos=dados["sensores_criticos"],
        sensores_todos=dados["sensores_todos"],
        erro=dados["erro"],
        tempo_resposta=dados["tempo_resposta"],
    )


def _rodar_check_async(host_id):
    _hosts_em_execucao.add(host_id)
    try:
        host = Host.objects.get(pk=host_id)
        dados = checar_host(host)
        _salvar_resultado(host, dados)
    finally:
        _hosts_em_execucao.discard(host_id)


def _rodar_todos_async(host_ids):
    _progresso.update(total=len(host_ids), concluidos=0, host_atual="", host_atual_id=None)
    try:
        for host_id in host_ids:
            host = Host.objects.get(pk=host_id)
            _progresso["host_atual"] = host.hostname
            _progresso["host_atual_id"] = host.pk
            dados = checar_host(host)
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
    return render(request, "monitor/host_form.html", {"form": form, "titulo": f"Editar {host.hostname}"})


@require_POST
def host_delete(request, pk):
    host = get_object_or_404(Host, pk=pk)
    host.delete()
    messages.success(request, "Host removido.")
    return redirect("monitor:host_list")


def host_detail(request, pk):
    host = get_object_or_404(Host, pk=pk)
    historico = host.resultados.all()[:30]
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

    return render(request, "monitor/host_detail.html", {
        "host": host,
        "historico": historico,
        "ultimo": ultimo,
        "sensores": sensores,
    })


@require_POST
def rodar_check(request, pk):
    host = get_object_or_404(Host, pk=pk)
    thread = threading.Thread(target=_rodar_check_async, args=(host.pk,), daemon=True)
    thread.start()

    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"iniciado": True})

    messages.info(request, f"Verificação de {host.hostname} iniciada.")
    return redirect(request.META.get("HTTP_REFERER", reverse("monitor:dashboard")))


def host_status(request, pk):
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
            }

    return JsonResponse({"em_execucao": em_execucao, "resultado": resultado})


@require_POST
def rodar_todos(request):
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
    return JsonResponse({
        "em_andamento": _execucao_em_andamento["ativo"],
        "total": _progresso["total"],
        "concluidos": _progresso["concluidos"],
        "host_atual": _progresso["host_atual"],
        "host_atual_id": _progresso["host_atual_id"],
    })
