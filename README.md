# AI Newsletter Generator

Newsletter diária personalizada, gerada automaticamente com IA (Google Gemini) e enviada por email. Zero custo de API.

**Stack:** Python 3.11 · Google Gemini 2.5 Flash (free tier) · Google Search grounding · Gmail SMTP · GitHub Actions · Google Sheets (opcional)

---

## Como funciona

Todo dia no horário que você configurar, o GitHub Actions roda `newsletter.py`, que:

1. Faz chamadas paralelas ao Gemini com Google Search em tempo real para cada seção
2. Usa uma abordagem "two-step" inteligente: se o modelo retorna texto livre em vez de JSON, uma segunda chamada barata converte para o formato estruturado
3. Gera um resumo da edição como abertura
4. Monta um email HTML responsivo e mobile-friendly com cards interstitiais (cotações, música, agenda, etc.)
5. Envia via Gmail SMTP
6. (Opcional) Registra o envio no Google Sheets

### Seções padrão

| # | Seção | Conteúdo |
|---|---|---|
| 1 | 🇧🇷 Brasil | Notícias do dia |
| 2 | 🌍 Mundo | Notícias globais |
| 3 | ⚡ Tech | IA, startups, gadgets, software |
| 4 | 💼 Negócios | Business news |
| 5 | 🎯 Agenda | Eventos (tech, shows, conferências) |
| 6 | 🎵 Recomendação | Música do dia com link Spotify |

**Cards interstitiais** entre seções: 💵 cotação do dólar, ₿ bitcoin, 🎵 música, 🎯 agenda, ⚽ próximo jogo.

> Todas as seções são customizáveis. Você pode adicionar, remover ou editar qualquer uma no topo do `newsletter.py`.

---

## Custo

**R$ 0.** O Gemini 2.5 Flash tem free tier generoso. Uma newsletter completa usa ~10 chamadas por dia, bem abaixo do limite gratuito.

---

## Setup rápido (15 minutos)

### 1. Fork este repositório

Clique em **Fork** no canto superior direito desta página.

### 2. Obter a API Key do Gemini (grátis)

1. Acesse [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
2. Clique **Create API Key**
3. Copie a chave — será o secret `GEMINI_API_KEY`

### 3. Criar senha de app do Gmail

1. Acesse [myaccount.google.com](https://myaccount.google.com) → **Segurança**
2. Ative a **verificação em duas etapas** (se não tiver)
3. Segurança → **Senhas de app** → criar nova → copiar os 16 caracteres
4. Será o secret `GMAIL_APP_PASSWORD`

### 4. Configurar GitHub Secrets

No seu fork: **Settings** → **Secrets and variables** → **Actions** → **New repository secret**

| Secret | Valor | Obrigatório |
|---|---|---|
| `GEMINI_API_KEY` | Chave da API do Gemini | ✅ |
| `GMAIL_USER` | Seu email Gmail (ex: `voce@gmail.com`) | ✅ |
| `GMAIL_APP_PASSWORD` | Senha de app (16 caracteres) | ✅ |
| `RECIPIENT_EMAIL` | Email de destino da newsletter | ✅ |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | JSON da service account (para logging) | Opcional |
| `GOOGLE_SHEET_ID` | ID da planilha de logs | Opcional |

### 5. Personalizar o conteúdo

Edite o bloco `PERSONALIZE AQUI` no topo de `newsletter.py`:

```python
NEWSLETTER_NAME = "Meu Brief Diário"
HEADER_IMAGE_URL = "https://url-da-sua-imagem.png"  # ou "" para cor sólida
MUSIC_PROFILE = "seus artistas e gêneros favoritos aqui"
FOOTBALL_TEAM = "Grêmio FBPA"  # ou "" para desabilitar
```

Adicione, remova ou edite seções na lista `SECTIONS`:

```python
SECTIONS = [
    {
        "key": "brasil",
        "emoji": "🇧🇷",
        "title": "BRASIL",
        "query": "principais notícias Brasil hoje {data}",
        "type": "news",
    },
    # adicione as suas aqui...
]
```

### 6. Testar

1. Vá em **Actions** → **AI Newsletter — Daily Send** → **Run workflow**
2. Acompanhe os logs em tempo real
3. Verifique seu email

### 7. Ajustar horário (opcional)

Edite `.github/workflows/newsletter.yml`:

```yaml
schedule:
  - cron: "0 10 * * *"  # UTC — ajuste para seu fuso
```

---

## Feedback via Google Form (opcional)

O email pode incluir um bloco de avaliação (1-5). Para configurar:

1. Crie um [Google Form](https://forms.google.com) com campos:
   - **Nota** — escala linear 1 a 5
   - **Data da edição** — data
2. Abra em modo preview (ícone de olho) e inspecione o HTML (F12)
3. Busque por `entry.` — anote os IDs dos campos Nota e Data
4. Copie o ID do form da URL (entre `/d/` e `/viewform`)
5. Preencha no `newsletter.py`:

```python
GOOGLE_FORM_ID = "seu_form_id"
FORM_FIELD_NOTA = "1234567890"
FORM_FIELD_DATA = "0987654321"
```

---

## Logging no Google Sheets (opcional)

Para registrar cada envio numa planilha:

1. Acesse [console.cloud.google.com](https://console.cloud.google.com) → criar ou usar projeto
2. Habilitar **Google Sheets API** e **Google Drive API**
3. Criar **Service Account** → gerar chave JSON
4. Criar uma planilha no Google Sheets e compartilhar com o email da service account
5. Adicionar os secrets `GOOGLE_SERVICE_ACCOUNT_JSON` (conteúdo do JSON) e `GOOGLE_SHEET_ID` (ID da planilha)

---

## Desenvolvimento local

```bash
pip install -r requirements.txt

export GEMINI_API_KEY="sua-chave"
export GMAIL_USER="seu@gmail.com"
export GMAIL_APP_PASSWORD="xxxx xxxx xxxx xxxx"
export RECIPIENT_EMAIL="destino@email.com"

python newsletter.py
```

---

## Arquitetura

```
├── .github/workflows/newsletter.yml   # GitHub Actions (cron diário)
├── newsletter.py                       # Script principal (tudo em 1 arquivo)
├── requirements.txt                    # Dependências Python
└── README.md
```

### Fluxo de execução

```
GitHub Actions (cron)
  → newsletter.py
    → Gemini API (parallel) ─── Seções de notícias (com Google Search)
    │                        ├── Cotações USD/BRL e BTC/USD
    │                        ├── Recomendação musical
    │                        ├── Agenda de eventos
    │                        └── Próximo jogo (opcional)
    → Gemini API (sequential) ── Resumo da edição (sem thinking)
    → Monta HTML responsivo
    → Gmail SMTP → email
    → Google Sheets → log (opcional)
```

### Two-step JSON fallback

O Gemini com Google Search grounding às vezes retorna texto livre em vez de JSON. A solução:

1. **Passo 1**: Chamada com search grounding → tenta extrair JSON
2. **Passo 2**: Se falhar, faz uma segunda chamada (sem search, barata) pedindo só a conversão para JSON

Isso garante ~99% de sucesso na extração de dados estruturados.

---

## Contribuições

PRs são bem-vindos! Algumas ideias:
- Suporte a outros idiomas
- Mais tipos de cards interstitiais
- Temas visuais alternativos
- Suporte a múltiplos destinatários

---

## Licença

MIT
