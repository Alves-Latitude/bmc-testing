# BMC Watch 🖥️🔴🟡🟢

Painel web para health-check em lote de BMCs (Dell iDRAC, Supermicro IPMI, ASUS BMC, etc), construído em Django. Verifica status de energia, sensores críticos (PSU/temperatura/fan), SOL (Serial over LAN) e versão de firmware — direto de um dashboard estilo NOC.

![status](https://img.shields.io/badge/status-em%20desenvolvimento-yellow)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![django](https://img.shields.io/badge/django-5.x%2F6.x-092E20)

## ✨ Funcionalidades

- **Dashboard** com contadores por status (OK / Alerta / Crítico / Inacessível) e tabela ordenada por severidade
- **Cadastro de hosts** (IP, usuário, senha, modelo, datacenter) via interface web
- **Execução sob demanda** — testar um host específico ou todos de uma vez, em background (sem travar a página)
- **Histórico de verificações** por host, com sensores críticos e problemas detectados
- **Management command** (`run_healthcheck`) para rodar via cron, sem depender da interface web
- **Django Admin** já configurado para consulta rápida dos dados
- Visual dark, inspirado em painéis de NOC/BMC (LED badges por status)

## 📸 Como funciona

Cada host cadastrado é verificado via `ipmitool` (protocolo `lanplus`), rodando:

| Comando ipmitool          | O que verifica                          |
|----------------------------|------------------------------------------|
| `chassis status`          | Conectividade básica com o BMC          |
| `chassis power status`    | Se o servidor está ligado/desligado     |
| `sdr elist`                | Sensores de PSU, temperatura e fan      |
| `sol info`                 | Se o SOL (Serial over LAN) está ativo   |
| `mc info`                  | Versão de firmware do BMC               |

## 🚀 Instalação

**Pré-requisitos:** Python 3.10+, `ipmitool` instalado no sistema e conectividade de rede até os BMCs (porta UDP 623).

```bash
git clone https://github.com/Alves-Latitude/bmc-watch.git
cd bmc-watch
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env          # ajuste SECRET_KEY, DEBUG, ALLOWED_HOSTS

python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Acesse `http://127.0.0.1:8000/`.

## 🖥️ Rodando via cron (sem interface)

```bash
python manage.py run_healthcheck            # todos os hosts ativos
python manage.py run_healthcheck --host-id 3  # apenas um host
```

Exemplo de crontab para rodar a cada 15 minutos:

```
*/15 * * * * cd /caminho/do/bmc-watch && venv/bin/python manage.py run_healthcheck >> /var/log/bmc-watch.log 2>&1
```

## ⚠️ Nota de segurança

Este é um protótipo: as senhas dos BMCs são armazenadas em texto puro no banco de dados, para simplicidade. **Antes de usar em produção**, considere:

- Mover credenciais para variáveis de ambiente ou um cofre (Vault, SOPS, AWS Secrets Manager)
- Rodar atrás de HTTPS + autenticação (o Django Admin já exige login, mas o dashboard público não)
- Restringir rede/firewall entre o app e os BMCs

## 🗺️ Roadmap

- [ ] Buscar hosts automaticamente via API do NetBox, em vez de cadastro manual
- [ ] Notificações automáticas (Slack/Discord) quando um host virar CRÍTICO
- [ ] Alerta de firmware desatualizado (comparando com uma versão mínima esperada por modelo)
- [ ] Agendamento de verificações direto pela interface (sem depender de cron externo)

## 🛠️ Stack

- Django 5/6
- SQLite (padrão de desenvolvimento — troque por Postgres em produção)
- `ipmitool` via `subprocess`
- HTML + CSS puro (sem framework JS pesado)

---

Projeto pessoal para automatizar rotina de operação de infraestrutura bare-metal.
