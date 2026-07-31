"""
Comparação de firmware detectado com uma versão mínima esperada por modelo.
A função de comparação de versões é pura (sem Django), fácil de testar isolada.
"""

import re


def _extrair_versao(texto):
    """Extrai uma tupla de inteiros de uma string de versão. Ex: '3.10' -> (3, 10)."""
    numeros = re.findall(r"\d+", texto or "")
    return tuple(int(n) for n in numeros) if numeros else None


def comparar_versoes(atual, minima):
    """
    Compara duas strings de versão.
    Retorna True se 'atual' estiver ABAIXO de 'minima' (desatualizado),
    False se atender ou superar, ou None se não for possível comparar
    (formato não reconhecido — nesse caso, não alarmamos por precaução).
    """
    v_atual = _extrair_versao(atual)
    v_minima = _extrair_versao(minima)
    if not v_atual or not v_minima:
        return None

    tamanho = max(len(v_atual), len(v_minima))
    v_atual = v_atual + (0,) * (tamanho - len(v_atual))
    v_minima = v_minima + (0,) * (tamanho - len(v_minima))

    return v_atual < v_minima


def verificar_firmware(host, dados):
    """
    Consulta a versão mínima esperada para o modelo do host (se cadastrada
    no Django Admin) e sinaliza em dados['problemas'] caso esteja desatualizado.
    Modifica 'dados' in-place. Não faz nada se o modelo não tiver regra cadastrada.
    """
    from .models import FirmwareMinimo  # import local: evita import circular com models.py

    if not host.modelo or not dados.get("firmware"):
        return

    try:
        regra = FirmwareMinimo.objects.get(modelo__iexact=host.modelo.strip())
    except FirmwareMinimo.DoesNotExist:
        return

    desatualizado = comparar_versoes(dados["firmware"], regra.versao_minima)
    if desatualizado is True:
        dados["problemas"].append(
            f"Firmware desatualizado: {dados['firmware']} "
            f"(mínimo esperado para {regra.modelo}: {regra.versao_minima})"
        )
        if dados["status"] == "OK":
            dados["status"] = "ALERTA"
