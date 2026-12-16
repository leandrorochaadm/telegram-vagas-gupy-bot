# 🤖 Multi-Source Job Tracker: Automação de Vagas para Devs no Telegram

[![Python Version](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![Sources](https://img.shields.io/badge/Fontes-Gupy%20%7C%20LinkedIn%20%7C%20Solides%20%7C%20InHire%20%7C%20Remotar-orange)]()
[![Telegram](https://img.shields.io/badge/Alertas-Telegram-2CA5E0)]()
[![GitHub Actions](https://img.shields.io/badge/Automação-GitHub%20Actions-181717?logo=github)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Bot que monitora vagas de emprego em múltiplas plataformas e envia alertas formatados direto no Telegram, rodando automaticamente via GitHub Actions — sem precisar de servidor ou deixar o PC ligado.

---

## 📋 Índice

- [Como funciona](#-como-funciona)
- [Fontes monitoradas](#-fontes-monitoradas)
- [Pré-requisitos](#-pré-requisitos)
- [Instalação e configuração](#-instalação-e-configuração)
- [Banco de dados (PocketBase)](#-banco-de-dados-pocketbase)
- [Guia de configuração detalhado](#-guia-de-configuração-detalhado)
- [Configurando o GitHub Actions](#-configurando-o-github-actions)
- [Análise das vagas](#-análise-das-vagas)
- [Exemplo de alerta](#-exemplo-de-alerta)
- [Avisos de erro](#avisos-de-erro)
- [Créditos](#-créditos)

---

## 🚀 Como funciona

```
GitHub Actions (agendado automaticamente)
    ↓
Varre Gupy + LinkedIn + Solides + InHire + Remotar
    ↓
Aplica filtros de perfil (termo obrigatório no título, empresas ignoradas)
    ↓
Envia alertas formatados no Telegram
    ↓
Salva o histórico no PocketBase (evita reenvio de vagas já vistas)
```

---

## 🔍 Fontes monitoradas

| Fonte | Tipo de acesso |
|---|---|
| 🟣 **Gupy** | API JSON |
| 🔷 **LinkedIn** | API Guest (sem login) |
| 🟢 **Solides** | Página pública (dados Next.js) |
| 🟣 **InHire** | API JSON |
| 🟠 **Remotar** | API JSON |


---

## 📦 Pré-requisitos

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) (só para os scripts de `scripts/`)
- Um PocketBase (local ou na VPS); veja [Banco de dados (PocketBase)](#-banco-de-dados-pocketbase)
- Conta no GitHub (para rodar via GitHub Actions)
- Um bot do Telegram criado via [@BotFather](https://t.me/botfather)
- O ID do seu grupo ou canal do Telegram

---

## ⚙️ Instalação e configuração

### 1. Faça o fork e clone o repositório

```bash
git clone https://github.com/SEU_USUARIO/telegram-vagas-gupy-bot.git
cd telegram-vagas-gupy-bot
pip install -r requirements.txt
```

### 2. Configure as credenciais do Telegram

O repositório inclui um arquivo [`.env.example`](.env.example) com a estrutura necessária. Copie-o e preencha com suas credenciais:

```bash
cp .env.example .env
```

Abra o `.env` e preencha os valores:

```env
TELEGRAM_TOKEN=seu_token_aqui
CHAT_ID_GRUPO=seu_chat_id_aqui
BRAVE_API_KEY=sua_chave_brave   # opcional: publicações do LinkedIn e busca na web
LINKEDIN_LI_AT=seu_cookie_li_at # opcional: publicações do LinkedIn com login
PB_URL=https://job-search-api.tektonsoftware.com.br # endereço do PocketBase
PB_BOT_EMAIL=email_da_conta_do_bot
PB_BOT_PASSWORD=senha_da_conta_do_bot
```

> `PB_URL`, `PB_BOT_EMAIL` e `PB_BOT_PASSWORD` são obrigatórias. Veja a seção [Banco de dados (PocketBase)](#-banco-de-dados-pocketbase).

> **Como obter o `LINKEDIN_LI_AT` (opcional):** entre no LinkedIn pelo navegador, abra o DevTools (F12) → **Application** → **Cookies** → `https://www.linkedin.com` e copie o valor do cookie `li_at`. Ele dá acesso à sua conta: guarde só no `.env` e nos secrets, nunca no código. Para rodar localmente, instale também o navegador do Playwright: `python -m playwright install chromium`.

> **Como obter a `BRAVE_API_KEY` (opcional):** crie uma conta em [Brave Search API](https://brave.com/search/api/) e gere uma chave no plano grátis (US$ 5 de crédito por mês, cerca de 1.000 consultas; ative o "Monthly Usage Limit" em US$ 5 para nunca ser cobrado). Sem ela, o bot só pula a busca de publicações do LinkedIn e a busca na web.

> **Como obter o `TELEGRAM_TOKEN`:** crie um bot no Telegram via [@BotFather](https://t.me/botfather) e copie o token gerado.
>
> **Como obter o `CHAT_ID_GRUPO`:** adicione o bot ao seu grupo/canal e acesse:
> `https://api.telegram.org/bot<SEU_TOKEN>/getUpdates`
> O ID do chat aparece no campo `"chat"` → `"id"`.

> ⚠️ **Nunca commite o `.env` no repositório.** Ele já está no `.gitignore`. Use apenas o `.env.example` (sem valores reais) para versionar a estrutura.

### 3. Ajuste as configurações no `main.py`

**Toda a configuração está centralizada no topo do arquivo**, na seção `2. CONFIGURAÇÕES DO USUÁRIO`. Você não precisará mexer em nenhuma outra parte do código.

### 4. Execute localmente para testar

```bash
python main.py
```

---

## 🗄️ Banco de dados (PocketBase)

O bot guarda o estado no PocketBase: vagas enviadas (`sent_jobs`), fila (`queued_jobs`), avisos (`alerts`, `alert_sends`), cota da Brave (`brave_searches`), sessão do LinkedIn (`linkedin_sessions`) empresas da InHire (`inhire_tenants`, `inhire_discoveries`) e descrições completas das vagas enviadas (`job_descriptions`). Só a conta de login `bot_accounts` acessa, e não há cadastro pela API.

Cada vaga enviada ganha um registro pendente em `job_descriptions`. O passo de busca lê a página da vaga pelo WARP e salva o texto (`saved`). Sem sucesso, tenta de novo nas rodadas seguintes por 3 dias, contados da primeira tentativa; depois disso o status vira `gave_up`. Vaga encerrada fica `closed`. Publicação do LinkedIn já nasce `saved`, com o texto do post.

| Variável | O que é |
|---|---|
| `PB_URL` | Endereço do PocketBase |
| `PB_BOT_EMAIL` | E-mail da conta do bot |
| `PB_BOT_PASSWORD` | Senha da conta do bot |

Sem alguma delas, o bot não busca nada e manda o aviso "Não foi possível abrir o banco de vagas…".

**Rodar local:**
1. Baixe o PocketBase 0.40.5.
2. Suba com `pocketbase serve --dir=pocketbase/pb_data --migrationsDir=pocketbase/pb_migrations`. Ele aplica as migrations ao subir, em `http://127.0.0.1:8090`.
3. Crie o superusuário: `pocketbase superuser upsert <email> <senha> --dir=pocketbase/pb_data`.
4. Crie a conta do bot: `uv run scripts/create_bot_account.py --url http://127.0.0.1:8090 --email <superusuário> --bot-email bot@local.test --out temp/pb-bot-password.txt`. O script pede a senha do superusuário no terminal e grava a senha do bot no arquivo, sem mostrar.
5. No `.env`, preencha `PB_URL=http://127.0.0.1:8090`, o e-mail do bot e o conteúdo do arquivo.

`pocketbase/pb_data/` e `temp/` já estão no `.gitignore`.

**Testes:** `python -m unittest discover -s tests`. Com `POCKETBASE_BIN=<caminho do binário>`, os testes de permissão e de contrato rodam contra um PocketBase descartável (sem a variável, são pulados).

**Produção (VPS):** a API fica em `https://job-search-api.tektonsoftware.com.br`, no serviço `pocketbase-job-search`. O painel `/_/` é fechado para a internet; abra por túnel SSH: `ssh -N -L 8093:127.0.0.1:8093 hostinger` e `http://127.0.0.1:8093/_/`.

**Migration nova:** crie o `.js` em `pocketbase/pb_migrations/` e rode o provisionamento na VPS de novo, primeiro com `--dry-run`:

```bash
sudo python3 /home/deploy/.claude/skills/publish-pocketbase-pwa/scripts/pb_provision.py --app job-search --api-host job-search-api.tektonsoftware.com.br --pb-version 0.40.5 --migrations pocketbase/pb_migrations --origin https://job-search.tektonsoftware.com.br --private-superuser --skip-deploy-key
```

Não há chave de deploy: nada aplica migration sozinho.

**Histórico antigo:** o arquivo do banco SQLite antigo saiu do repositório e continua no histórico do git. O `scripts/import_sqlite.py` copia um `.db` antigo para o PocketBase (`uv run scripts/import_sqlite.py --db <arquivo.db> --url <url> --email <superusuário>`, com a senha pelo terminal). Pode rodar de novo sem duplicar.

**Fork:** suba seu próprio PocketBase com as migrations de `pocketbase/pb_migrations`, crie a conta do bot e aponte `PB_URL` para ele.

---

## 🛠️ Guia de configuração detalhado

Abra o `main.py`. Logo após os imports, você encontrará a seção de configuração dividida em duas partes: **A. Buscas** e **B. Perfil**.

---

### A. Buscas — o que procurar em cada plataforma

Cada constante `FILTROS_*` é uma lista de buscas que serão executadas naquela plataforma. Você pode ter quantas buscas quiser por plataforma.

O campo `"nome"` é apenas o label que aparece no cabeçalho do alerta no Telegram.

#### `FILTROS_GUPY`

```python
FILTROS_GUPY = [
    {"nome": "FLUTTER · REMOTO", "params": {'workplaceType': 'remote', 'jobName': 'flutter', 'limit': 10}},
    {"nome": "MOBILE · REMOTO",  "params": {'workplaceType': 'remote', 'jobName': 'mobile',  'limit': 10}},
]
```

| Campo | Descrição | Valores válidos |
|---|---|---|
| `jobName` | Termo de busca (cargo/tecnologia) | qualquer string |
| `workplaceType` | Modalidade de trabalho | `'remote'` · `'hybrid'` · `'on-site'` |
| `limit` | Vagas por página | inteiro (recomendado: 10) |

O código fica em `gupy.py`; o `main.py` só passa as configurações.

---

#### `FILTROS_PROGRAMATHOR` (fonte desativada)

```python
FILTROS_PROGRAMATHOR = [
    {"nome": "FLUTTER · REMOTO", "termo": "flutter", "local_filtro": "remoto"},
    {"nome": "MOBILE · REMOTO",  "termo": "mobile",  "local_filtro": "remoto"},
]
```

| Campo | Descrição | Valores válidos |
|---|---|---|
| `termo` | Termo de busca | qualquer string |
| `local_filtro` | Filtro de localização | `'remoto'` · `'sp'` |

Todos os níveis (júnior, pleno, sênior) entram; o filtro é só o termo no título. O código fica em `programathor.py`; o `main.py` só passa as configurações.

---

#### `FILTROS_REMOTAR`

```python
FILTROS_REMOTAR = [
    {"nome": "FLUTTER · REMOTO", "termo": "flutter", "modalidades": ["remote"]},
]
IGNORAR_VAGAS_INTERNACIONAIS_REMOTAR = True
DIAS_BUSCA_REMOTAR = 30
```

| Campo | Descrição | Valores válidos |
|---|---|---|
| `termo` | Termo de busca (o Remotar também procura na descrição) | qualquer string |
| `modalidades` | Modalidades aceitas (lista vazia = qualquer uma) | `'remote'` · `'hybrid'` · `'on-site'` |

A busca do Remotar também traz vagas que só citam o termo na descrição; só fica quem tiver Flutter, mobile ou back-end no título (`job_track.py`). Com `IGNORAR_VAGAS_INTERNACIONAIS_REMOTAR = True`, vagas de empresas de fora do Brasil (salário em dólar/euro ou marcadas como "Vaga internacional") ficam de fora. Vagas publicadas há mais de `DIAS_BUSCA_REMOTAR` dias são ignoradas. O código fica em `remotar.py`.

---

#### `FILTROS_LINKEDIN`

```python
FILTROS_LINKEDIN = [
    {"nome": "FLUTTER · REMOTO", "params": {"keywords": "flutter", "location": "Brazil", "f_WT": "2", "f_TPR": "r259200", "start": 0}},
    {"nome": "MOBILE · REMOTO",  "params": {"keywords": "mobile",  "location": "Brazil", "f_WT": "2", "f_TPR": "r259200", "start": 0}},
]
```

| Campo | Descrição | Valores válidos |
|---|---|---|
| `keywords` | Termo de busca | qualquer string |
| `location` | País ou cidade | ex: `"Brazil"`, `"Portugal"` |
| `f_WT` | Modalidade | `"2"` = remoto · `"1"` = presencial · `"3"` = híbrido |
| `f_TPR` | Período de publicação | `"r86400"` = 24h · `"r259200"` = 3 dias · `"r604800"` = 7 dias |

Filtro com `"diaria": "chave"` roda só até dar certo **uma vez por dia** (dia de Brasília). Se o LinkedIn recusar, tenta de novo na rodada seguinte. Mobile e back-end usam isso, porque só alimentam a análise semanal e menos buscas geram menos bloqueios (429). A data da última busca fica na coleção `brave_searches` do PocketBase. O código fica em `linkedin_jobs.py`; o `main.py` só passa as configurações.

---

#### `FILTROS_POSTS_LINKEDIN`

Busca **publicações** (posts) do LinkedIn das últimas 24h, como "estamos contratando dev Flutter". Há dois modos:

- **Com login (`LINKEDIN_LI_AT`)**: o bot abre a busca de publicações do próprio LinkedIn num navegador sem janela (Playwright), filtrada pelas últimas 24h e ordenada pelas mais recentes. Acha bem mais publicações e traz o texto inteiro. O código fica em `linkedin_login.py`.
- **Sem login (reserva)**: pesquisa `site:linkedin.com/posts` na [Brave Search API](https://brave.com/search/api/). Requer `BRAVE_API_KEY`. Só é usado sem cookie ou com o cookie expirado. A Brave indexa poucas publicações recentes, então costuma achar pouco. O código fica em `linkedin_posts.py`.

**Cookie expirado:** quando o LinkedIn pede login de novo (ou fica redirecionando a página em círculo, o `ERR_TOO_MANY_REDIRECTS`), o bot manda no aviso *"O login do LinkedIn expirou. Atualize o cookie (secret LINKEDIN_LI_AT)."* e para de abrir o LinkedIn até o secret mudar, para não insistir numa sessão barrada. A cada `INTERVALO_LEMBRETE_COOKIE_HORAS` (24h) ele tenta uma vez: se o mesmo cookie voltou a valer (ex.: você resolveu uma verificação de segurança no navegador), a busca volta sozinha; se não, o aviso se repete. Ao trocar o secret, a busca logada volta na execução seguinte. O estado fica na coleção `linkedin_sessions` do PocketBase, que guarda só uma impressão digital (hash) do cookie, nunca o valor.

> **Risco:** automação com conta pessoal vai contra os termos do LinkedIn, e os servidores do GitHub usam IP de datacenter. Por isso a busca logada roda no máximo uma vez por hora (`INTERVALO_POSTS_LINKEDIN_LOGIN_MIN`). Mesmo assim, o LinkedIn pode pedir verificação ou restringir a conta.

```python
FILTROS_POSTS_LINKEDIN = [
    {"nome": "FLUTTER · VAGA · REMOTO", "termo": "flutter vaga remoto OR remota"},
]
PAGINAS_POSTS_LINKEDIN = 1

TERMOS_OBRIGATORIOS_POSTS = [
    ["flutter"],
    ["vaga", "vagas"],
    ["remoto", "remota"],
]
```

| Campo | Descrição |
|---|---|
| `termo` | Termo pesquisado nas publicações |
| `PAGINAS_POSTS_LINKEDIN` | Páginas por termo (cada filtro × página = 1 consulta, até 20 posts) |
| `INTERVALO_POSTS_LINKEDIN_MIN` | Minutos mínimos entre buscas de publicações na Brave (padrão 60), para caber na cota |
| `FILTROS_POSTS_LINKEDIN_LOGIN` | Com login: termos da busca de publicações do LinkedIn (padrão `"flutter vaga"`). O texto inteiro ainda passa por `TERMOS_OBRIGATORIOS_POSTS` |
| `PERIODO_POSTS_LINKEDIN_LOGIN` | Com login: `"past-24h"` (padrão), `"past-week"` ou `"past-month"`. A data da mensagem é o dia em que o bot achou a publicação |
| `ROLAGENS_POSTS_LINKEDIN` | Com login: rolagens na página de resultados; cada uma carrega mais publicações (padrão 2) |
| `INTERVALO_POSTS_LINKEDIN_LOGIN_MIN` | Com login: minutos mínimos entre buscas logadas (padrão 60) |
| `INTERVALO_LEMBRETE_COOKIE_HORAS` | Com o cookie expirado: de quantas em quantas horas o bot tenta de novo e, se falhar, repete o aviso (padrão 24) |
| `TERMOS_OBRIGATORIOS_POSTS` | Grupos de palavras: o texto precisa ter ao menos uma palavra de **cada** grupo |

Com a configuração padrão, a publicação só é enviada se tiver "flutter" **e** ("vaga" **ou** "vagas") **e** ("remoto" **ou** "remota"), como palavras inteiras. O autor é comparado com `EMPRESAS_IGNORADAS`.

---

#### `FILTROS_WEB`

Busca vagas publicadas nos últimos `DIAS_WEB` dias em **qualquer site** (blogs, portais de vagas, sites de empresas...), sem ficar preso às fontes acima. Usa a mesma Brave Search API e a regra `TERMOS_OBRIGATORIOS_WEB`: "flutter" **e** ("remoto", "remota" **ou** "home office", com ou sem hífen). Nem o termo pesquisado nem a regra exigem "vaga", porque muitas páginas de vaga só trazem o cargo. O código fica em `web_search.py`; o `main.py` só passa as configurações. O domínio do site aparece como autor e também é comparado com `EMPRESAS_IGNORADAS` (ex.: adicione `"indeed"` para ignorar o Indeed).

```python
FILTROS_WEB = [
    {"nome": "FLUTTER · REMOTO", "termo": "flutter remoto"},
]
PAGINAS_WEB = 1
SITES_EXCLUIDOS_WEB = ["linkedin.com", "remotar.com.br"]
TERMOS_OBRIGATORIOS_WEB = [
    ["flutter"],
    ["remoto", "remota", "home office", "home-office", "homeoffice"],
]
TERMOS_BLOQUEADOS_WEB = ["híbrido", "hibrido", "híbrida", "hibrida", "presencial"]
DIAS_WEB = 7
INTERVALO_WEB_MIN = 180
```

- `TERMOS_BLOQUEADOS_WEB`: a página é descartada se tiver qualquer um desses termos. Um texto como "100% remoto, sem presencial" também cai fora.
- `DIAS_WEB`: até quantos dias atrás buscar. Em 24h quase nada sobre Flutter aparece na web, então o padrão é a última semana. Cada vaga é enviada uma vez só, então não há repetição. A Brave só filtra por dia, semana, mês ou ano.

`SITES_EXCLUIDOS_WEB` tira domínios da busca (com `-site:` na consulta da Brave), incluindo subdomínios. LinkedIn e Remotar ficam de fora porque já têm busca própria.

Cada filtro × página também gasta 1 consulta da cota da Brave, somada às publicações do LinkedIn.

**Cota da Brave:** o bot roda a cada 30 min, mas o plano grátis só aguenta ~1.000 consultas por mês. Por isso as buscas na Brave têm intervalo mínimo, guardado na coleção `brave_searches` do PocketBase: `INTERVALO_POSTS_LINKEDIN_MIN = 60` (publicações) e `INTERVALO_WEB_MIN = 180` (web), cerca de 500 consultas por mês no total. Dentro do intervalo, só a busca na Brave é pulada; as outras fontes rodam normalmente. `FOLGA_INTERVALO_BRAVE_MIN = 10` evita pular a busca quando o disparo chega segundos antes de completar o intervalo.

---

#### `FILTROS_INHIRE`

A InHire não publica a lista de empresas: a busca de vagas precisa do subdomínio de cada uma. Por isso as empresas ficam na coleção `inhire_tenants` do PocketBase, preenchida pela **descoberta automática** (ver abaixo).

```python
FILTROS_INHIRE = [
    {"nome": "FLUTTER · REMOTO", "termo": "flutter"},
    {"nome": "MOBILE · REMOTO",  "termo": "mobile"},
    {"nome": "BACKEND · REMOTO",  "grupo": job_track.Track.BACKEND},
]
```

| Campo | Descrição | Valores válidos |
|---|---|---|
| `termo` | Termo buscado no título da vaga (palavra inteira) | qualquer string |
| `grupo` | No lugar de `termo`: aceita o título que o `job_track.py` põe nesse grupo (todas as grafias de back-end) | `job_track.Track.BACKEND` (ou outro grupo) |

Só entram vagas remotas da InHire. O código fica em `inhire.py` (vagas) e `inhire_discovery.py` (empresas); o `main.py` só passa as configurações.

> Para incluir uma empresa na mão: crie um registro na coleção `inhire_tenants` pelo painel do PocketBase (`/_/`, local ou pelo túnel SSH), com `slug` = subdomínio de `empresa.inhire.app`.

#### Descoberta automática de empresas da InHire

O bot pesquisa páginas `*.inhire.app` no Yahoo (grátis) e, opcionalmente, na Brave (`USAR_BRAVE_DESCOBERTA_INHIRE = True`, requer `BRAVE_API_KEY`). Cada subdomínio achado fica salvo na coleção `inhire_tenants` do PocketBase, então a lista cresce a cada rodada. Subdomínios que a InHire não reconhece são removidos sozinhos.

```python
TERMOS_DESCOBERTA_INHIRE = [
    "site:inhire.app vagas",
    "site:inhire.app flutter",
    # Mais termos = mais empresas encontradas
]
DIAS_DESCOBERTA_INHIRE = 7  # intervalo entre descobertas
USAR_BRAVE_DESCOBERTA_INHIRE = False  # Brave: mais empresas, mas gasta cota
```

A busca de vagas continua em toda execução; só a descoberta respeita o intervalo. Com a Brave ativa, cada termo gasta até 10 consultas da cota por descoberta.

Se a descoberta não achar nenhuma empresa (site de busca bloqueou), o bot tenta de novo no dia seguinte, e não em toda execução.

**Aviso de erros no Telegram:** problemas na varredura da InHire entram no aviso de erros — busca que falhou, cota da Brave esgotada, empresas que não responderam (cada uma é consultada duas vezes antes de contar como erro). `LIMITE_ITENS_NO_AVISO` limita quantas empresas aparecem nele (veja [Avisos de erro](#avisos-de-erro)). Uma empresa só é apagada do banco quando a InHire responde que ela não existe, e no máximo `MAX_REMOCOES_INHIRE` por execução: acima disso, é mais provável uma mudança na InHire, então nada é apagado e chega um aviso.

---

#### `FILTROS_SOLIDES`

```python
FILTROS_SOLIDES = [
    {"nome": "FLUTTER · REMOTO", "params": {'title': 'flutter', 'take': 14}},
    {"nome": "MOBILE · REMOTO",  "params": {'title': 'mobile',  'take': 14}},
]
```

| Campo | Descrição | Valores válidos |
|---|---|---|
| `title` | Termo de busca no título | qualquer string |
| `take` | Vagas por página | inteiro (máx. recomendado: 14) |

O código fica em `solides.py`; o `main.py` só passa as configurações.

---

### B. Perfil — filtros que bloqueiam vagas

#### Título: Flutter, mobile ou back-end (`job_track.py`)

O **título** da vaga precisa ser de Flutter, de mobile ou de back-end, em todas as fontes. Vaga sem nenhum dos termos é descartada. A comparação é por palavra inteira e ignora maiúsculas: `"flutter"` aceita "Desenvolvedor FLUTTER Pleno", mas não "Flutterwave Analyst"; `"ios"` não pega "Negócios".

```python
FLUTTER_TITLE_TERMS = ("flutter",)
MOBILE_TITLE_TERMS = ("mobile", "android", "kotlin", "ios", "swift", "react native", "react-native")
# "back" + separador opcional (hífen, hífen tipográfico, travessão, sublinhado ou espaço) + "end"
BACKEND_TITLE_PATTERN = r"back[-\u2010\u2011\u2012\u2013\u2014_ ]?end"
```

Back-end é só a palavra, em qualquer grafia (`backend`, `back-end`, `back end`, `back_end`): título só com "Java" ou "Node" não conta. A prioridade é Flutter > mobile > back-end: "Fullstack Flutter + Back-end" é Flutter e "Back-end Kotlin" é mobile.

Só Flutter vai para o grupo do Telegram, com o cabeçalho do filtro (`FLUTTER · REMOTO`...). **Vaga de mobile e de back-end não vai ao Telegram**: o bot guarda a vaga na tabela `analysis_only_jobs` (para não processá-la de novo) e busca a descrição, só para a análise. Cada grupo tem a sua análise (veja "Análise das vagas").

---

#### `EMPRESAS_IGNORADAS`

Lista de empresas cujas vagas serão ignoradas em **todas as fontes**.

```python
EMPRESAS_IGNORADAS = [
    "hired",          # bloqueia "Hired", "Hired Feed", etc.
    "Jobgether",
    "Quik Hire Staffing",
    # Adicione consultorias ou plataformas que você não quer ver
]
```

> A comparação é **parcial e case-insensitive**: `"hired"` também bloqueia `"Hired Feed"`.

---

## 🤖 Configurando o GitHub Actions

> **Produção na VPS:** o bot também pode rodar na VPS, por um timer do systemd e pelo WARP. Veja [docs/vps.md](docs/vps.md). Nesse modo o GitHub Actions fica só como reserva manual. Como no workflow, os sites só guardam as vagas na fila e o envio acontece no fim da rodada, sem repetir a mesma vaga achada em dois sites.

O bot roda via GitHub Actions. O agendamento principal é feito por um Cloudflare Worker, e o workflow tem um agendamento de reserva com poucos horários.

### 1. Adicione os secrets no repositório

Vá em **Settings → Secrets and variables → Actions → New repository secret** e adicione:

| Secret | Valor |
|---|---|
| `TELEGRAM_TOKEN` | Token gerado pelo [@BotFather](https://t.me/botfather) |
| `CHAT_ID_GRUPO` | ID do seu grupo ou canal do Telegram |
| `BRAVE_API_KEY` | (Opcional) Chave da Brave Search API, para as publicações do LinkedIn e a busca na web |
| `LINKEDIN_LI_AT` | (Opcional) Cookie `li_at` do LinkedIn, para buscar publicações com login. O navegador do Playwright só é instalado no workflow quando este secret existe |
| `PB_BOT_EMAIL` | E-mail da conta do bot no PocketBase |
| `PB_BOT_PASSWORD` | Senha da conta do bot no PocketBase |

`PB_URL` é uma **variável**, não um secret (**Settings → Secrets and variables → Actions → Variables**), com o endereço da API do PocketBase. Só os passos que rodam o bot recebem as três.

### 2. Ative o workflow

Após o fork, vá em **Actions** no seu repositório e clique em **"I understand my workflows, go ahead and enable them"** se aparecer o aviso de workflows desabilitados.

### 3. Horários de execução

**Hoje o bot roda na VPS**, pelo timer `vagas-bot.timer` (horários em Brasília, direto na unit; veja [docs/vps.md](docs/vps.md)). O Worker está publicado **sem horários** e o workflow **sem `schedule`**: pelo GitHub, só roda à mão (**Actions → Vagas Bot → Run workflow**), como reserva se a VPS cair. O que segue descreve como era o agendamento pelo GitHub, para voltar a ele se preciso.

O agendamento nativo do GitHub Actions atrasa ou pula execuções. Por isso, o horário principal fica num Cloudflare Worker (grátis), que dispara o workflow no minuto certo:
- **Segunda a sexta:** a cada 2h, das 8h às 20h (BRT)
- **Sábado e domingo:** a cada 4h, às 10h, 14h e 18h (BRT)

Como **reserva**, o próprio workflow roda às 9h23, 13h23 e 17h23 (BRT), todo dia. Se o Worker parar (por exemplo, com o token vencido), o bot continua rodando, só que menos vezes. Execuções extras não duplicam vagas, porque o banco guarda o que já foi enviado.

O Worker fica na pasta `scheduler/` deste repositório. Para alterar os horários principais, edite os `crons` em `scheduler/wrangler.jsonc` e publique com `npx wrangler deploy` (dentro de `scheduler/`). Para alterar a reserva, edite `.github/workflows/vagas.yml`. Nos dois arquivos o cron é em UTC (BRT = UTC-3).

Em um fork, sem o Worker, o bot roda só nos horários de reserva. Para ter o agendamento preciso, troque o `REPO` em `scheduler/src/index.js` pelo seu repositório e publique o Worker com um token (fine-grained) com permissão **Actions: Read and write** (`npx wrangler secret put GITHUB_TOKEN`).

### Como cada execução roda

Cada site roda num job próprio, todos ao mesmo tempo. Se um site travar ou der erro, os outros seguem normalmente:

1. **Um job por site** (Gupy, LinkedIn, publicações do LinkedIn, InHire, Sólides, Remotar e a busca na web), todos ao mesmo tempo. Cada job só **guarda** as vagas que acha na fila do PocketBase (coleção `queued_jobs`), sem enviar ao grupo; cada job grava direto no banco central. Cada um tem **15 min** contados do início (instalação incluída); quem passar disso é interrompido, mas as vagas que já guardou são enviadas.
2. **Envio, por último:** **envia todas as vagas da fila** de uma vez e **um aviso só** com os problemas de todos. Roda mesmo quando algum job de busca falhou. O workflow só lê o repositório: não grava nada nele.

Como o envio acontece num lugar só, a mesma vaga achada em dois sites chega uma vez só ao grupo (vale a mensagem do site dedicado, que vem antes da web). Vaga que o Telegram recusar fica na fila e é enviada na próxima execução, a não ser que a cópia de outro site chegue na mesma rodada: aí ela sai da fila. Se o banco falhar num job de busca, o bot avisa o grupo na hora e o job fica vermelho, sem um segundo aviso de busca interrompida. Job que falha antes de rodar o bot (ex.: instalação quebrada) não manda aviso próprio, só aparece vermelho no GitHub.

Para rodar localmente, `python main.py` continua buscando em todos os sites, um depois do outro. Para um site só: `python main.py --source gupy` (opções em `python main.py --help`).

Descrições das vagas:

```bash
python main.py --fetch-descriptions     # busca e guarda a descrição das vagas pendentes (até 40 por vez, pelo WARP)
python main.py --backfill-descriptions  # cria pendências para vagas enviadas antes desta função; rode uma vez
```

As descrições das vagas antigas chegam nas rodadas seguintes.

---

## 📊 Análise das vagas

O comando lê as descrições salvas no banco, ranqueia tecnologias, habilidades e responsabilidades, compara com o currículo e grava `reports/analise-vagas-AAAA-MM-DD-HHMM.md` e `.csv`. A pasta `reports/` não é versionada.

```bash
uv run analyze_descriptions.py --resume <caminho do .tex>
```

Rode da raiz do repositório. Opções:

- `--track flutter|mobile|backend`: grupo de vagas analisado (padrão `flutter`). `mobile` pega as vagas com mobile, Android, iOS, Kotlin, Swift ou React Native no título e sem "flutter", e grava em `reports/analise-vagas-mobile-AAAA-MM-DD-HHMM.md` e `.csv`. `backend` pega as vagas com back-end no título e sem Flutter nem mobile, e grava em `reports/analise-vagas-backend-AAAA-MM-DD-HHMM.md` e `.csv`. As vagas antigas, de antes da busca de mobile, ficam em `flutter`.
- `--since-days N`: só descrições salvas nos últimos N dias.
- `--seniority TEXTO`: filtra por senioridade (ex.: `pleno`); procura na senioridade e no título.
- `--max-new N`: teto de vagas novas enviadas à IA por análise (padrão 400); o resto fica para a próxima.
- `--env-file PATH`: arquivo de configuração (padrão `/etc/vagas-bot/bot.env`; sem ele, o `.env` ao lado do script).

Sem `--resume`, usa o `RESUME_PATH` desse arquivo; se estiver vazio, o relatório sai sem comparação com o currículo.

Antes de ler o currículo, o script roda `git pull --ff-only` na pasta do `.tex`, para comparar sempre com a versão mais nova do repositório. Se o pull falhar (sem rede, mudança local, pasta que não é clone), ele avisa e segue com o arquivo que já está lá.

A chave `ANTHROPIC_API_KEY` fica no arquivo de configuração. Sem ela, o comando para antes de ler o banco.

**Custo:** a API do Claude é paga por uso. O Haiku roda uma vez por vaga nova, e o Sonnet em poucas chamadas por análise (agrupar rótulos, comparar o currículo, classificar expressões). O cache em `reports/cache/` evita pagar de novo pela mesma vaga.

O relatório só sugere: nunca altera o `.tex`. Inclua um item ausente só se você tiver essa experiência.

Na VPS a análise roda sozinha toda segunda às 8h (Brasília); a instalação está em [`docs/vps.md`](docs/vps.md). Se falhar, o aviso chega no Telegram na rodada seguinte.

---

## 📸 Exemplo de alerta

```
🟣 GUPY — FLUTTER · REMOTO

💼 Vaga: Desenvolvedor Mobile Flutter Sênior
🏢 Empresa: Empresa X
📍 Local: Qualquer lugar (Remoto)
💻 Modelo: Remoto
📄 Tipo: Efetivo
♿ PCD: Não informado
📅 Data: 12/06/2026 às 09:15

🔗 Aplicar na Gupy
```

### Avisos de erro

Quando algo dá errado, o bot avisa no próprio grupo. Os problemas de todas as fontes vão **numa mensagem só**, no fim da execução, e no máximo **uma a cada 20 minutos** (`INTERVALO_AVISOS_MIN`). O que acontecer dentro do intervalo fica guardado no banco e vai junto no próximo aviso. Problema repetido aparece uma vez, com a contagem, como "(3x)".

O que entra no aviso:

- **Busca recusada ou sem resposta** em qualquer fonte (Gupy, LinkedIn, InHire, Solides, Remotar, web). Ex.: página da Solides que mudou de formato. Quando o LinkedIn pede uma pausa (excesso de buscas), o bot tenta de novo até 3 vezes, com pausas crescentes (`PAUSAS_NOVA_TENTATIVA_LINKEDIN`: 10, 30 e 60 s, ou o tempo que o LinkedIn pedir, até 60 s) antes de avisar; a espera somada na execução não passa de `PAUSA_TOTAL_MAXIMA_LINKEDIN` segundos, e entre uma página e outra o bot espera `PAUSA_ENTRE_PAGINAS_LINKEDIN` segundos. Quando a página da Solides chega sem a lista de vagas (`initialData`), o bot espera `PAUSA_NOVA_TENTATIVA_SOLIDES` segundos e tenta de novo uma vez antes de avisar.
- **Cota da Brave esgotada** nas publicações do LinkedIn e na busca na web.
- **Login do LinkedIn expirado** (`LINKEDIN_LI_AT`): avisa na hora e de novo a cada 24h, se a nova tentativa também falhar.
- **Página de publicações do LinkedIn bloqueada ou diferente do esperado** (busca com login): quando o LinkedIn recusa a página ou ela não mostra nem publicações nem "nenhum resultado". Assim uma mudança no site não passa por "dia sem publicações".
- **Erro inesperado**: a fonte para e as outras continuam rodando.
- **Vagas que o Telegram não entregou**: não ficam marcadas como enviadas e voltam na próxima execução (a não ser que a cópia de outro site chegue na mesma rodada). Quando o Telegram pede para esperar (limite de 20 mensagens por minuto num grupo), o bot espera e tenta de novo; entre uma vaga e outra ele já espera `PAUSA_ENTRE_VAGAS` segundos.
- **beautifulsoup4 não instalado**: O LinkedIn fica desligado.
- **Banco de vagas fora do ar** (o PocketBase não respondeu ou recusou o login do bot): nenhuma busca é feita e o aviso sai na hora.

```
⚠️ Problemas na varredura

LINKEDIN
• FLUTTER · REMOTO: o LinkedIn recusou a busca (429). (2x)

SOLIDES
• FLUTTER · REMOTO: a página mudou de formato e o bot não conseguiu ler as vagas.
```

`LIMITE_ITENS_NO_AVISO` limita quantos itens (empresas, vagas) aparecem em cada linha do aviso.

---

## 🙏 Créditos

Projeto originalmente desenvolvido por **[Lucas Nunes](https://github.com/lucasnunestrabalho99-sudo)** — obrigado por tornar o código público e inspirar esta evolução.

---

**Desenvolvido com ☕ por Carlos André Couto**
