"""
Lógica de health-check via ipmitool, independente do Django.
Reaproveitada pela view "rodar agora" e pelo management command.
"""

import subprocess
from datetime import datetime

ESTADOS_CRITICOS = {"nr", "cr", "non-recoverable", "critical", "lnr", "lcr"}


def run_ipmi(ip, user, senha, comando, timeout=30, tentativas=2):
    """Executa um comando ipmitool via lanplus. Retorna (stdout, erro).
    Tenta novamente uma vez em caso de timeout, já que sessões IPMI
    podem falhar pontualmente sem indicar problema real de rede/BMC."""
    base = ["ipmitool", "-I", "lanplus", "-H", ip, "-U", user, "-P", senha]
    ultimo_erro = None

    for tentativa in range(1, tentativas + 1):
        try:
            r = subprocess.run(
                base + comando.split(),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if r.returncode != 0:
                ultimo_erro = r.stderr.strip() or "comando retornou erro"
                continue
            return r.stdout, None
        except subprocess.TimeoutExpired:
            ultimo_erro = "timeout"
            continue
        except FileNotFoundError:
            return None, "ipmitool não encontrado no PATH do servidor"

    return None, ultimo_erro


def checar_host(host):
    """
    Recebe um objeto Host (ou qualquer objeto com .ip, .usuario, .senha)
    e retorna um dicionário pronto para virar um CheckResult.
    """
    ip, user, senha = host.ip, host.usuario, host.senha
    inicio = datetime.now()

    dados = {
        "status": "OK",
        "power_status": "",
        "sol_habilitado": None,
        "firmware": "",
        "problemas": [],
        "sensores_criticos": [],
        "sensores_todos": [],
        "erro": "",
        "tempo_resposta": 0.0,
    }

    saida, erro = run_ipmi(ip, user, senha, "chassis status")
    if erro:
        dados["status"] = "INACESSIVEL"
        dados["erro"] = erro
        dados["tempo_resposta"] = (datetime.now() - inicio).total_seconds()
        return dados

    saida, erro = run_ipmi(ip, user, senha, "chassis power status")
    if erro:
        dados["problemas"].append(f"Falha ao checar power status: {erro}")
    else:
        dados["power_status"] = saida.strip()
        if "off" in saida.lower():
            dados["problemas"].append("Servidor desligado (chassis power off)")

    saida, erro = run_ipmi(ip, user, senha, "sdr elist", timeout=60)
    if erro:
        dados["problemas"].append(f"Falha ao ler sensores: {erro}")
    else:
        for linha in saida.splitlines():
            partes = [p.strip() for p in linha.split("|")]
            if len(partes) < 3:
                continue
            nome = partes[0]
            estado = partes[2]
            leitura = partes[3] if len(partes) > 3 else ""
            dados["sensores_todos"].append({"nome": nome, "estado": estado, "leitura": leitura})
            if estado.lower() in ESTADOS_CRITICOS:
                dados["sensores_criticos"].append(f"{nome}: {estado}")

    saida, erro = run_ipmi(ip, user, senha, "sol info")
    if erro:
        dados["problemas"].append(f"Falha ao checar SOL: {erro}")
    else:
        linha_enabled = [l for l in saida.splitlines() if "Enabled" in l]
        if linha_enabled:
            dados["sol_habilitado"] = "true" in linha_enabled[0].lower()
            if not dados["sol_habilitado"]:
                dados["problemas"].append("SOL payload está desabilitado")

    saida, erro = run_ipmi(ip, user, senha, "mc info")
    if erro:
        dados["problemas"].append(f"Falha ao checar firmware: {erro}")
    else:
        for linha in saida.splitlines():
            if "Firmware Revision" in linha:
                dados["firmware"] = linha.split(":", 1)[1].strip()
                break

    dados["tempo_resposta"] = (datetime.now() - inicio).total_seconds()

    if dados["sensores_criticos"]:
        dados["status"] = "CRITICO"
    elif dados["problemas"]:
        dados["status"] = "ALERTA"

    return dados
