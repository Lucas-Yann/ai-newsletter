#!/usr/bin/env python3
"""AI-powered daily newsletter — Gemini + Google Search + Gmail SMTP."""

import json
import logging
import os
import re
import smtplib
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from google import genai
from google.genai import types

# ==========================================================================
#  PERSONALIZE AQUI — configure a SUA newsletter
# ==========================================================================

NEWSLETTER_NAME = "My Daily Brief"

# URL de uma imagem para o header do email (recomendado: 600x150px).
# Deixe "" para usar header de cor sólida.
HEADER_IMAGE_URL = ""

# Fuso horário (BRT = UTC-3). Ajuste para o seu.
TZ = timezone(timedelta(hours=-3))

# Google Form para feedback (opcional). Deixe "" para desabilitar.
# Veja o README para instruções de como obter esses IDs.
GOOGLE_FORM_ID = ""
FORM_FIELD_NOTA = ""
FORM_FIELD_DATA = ""

# Perfil musical para a recomendação diária. Coloque seus artistas/gêneros.
MUSIC_PROFILE = (
    "Top artistas: Radiohead, Kendrick Lamar, Pink Floyd, Tame Impala, "
    "Bon Iver, Frank Ocean, Gorillaz, Daft Punk, Massive Attack.\n"
    "Top gêneros: alternative rock, hip-hop, electronic, indie, trip-hop."
)

# Time de futebol para acompanhar (card com próximo jogo). Deixe "" para desabilitar.
FOOTBALL_TEAM = ""  # ex: "Grêmio FBPA", "Flamengo", "Corinthians"

# --------------------------------------------------------------------------
# Seções da newsletter.
# Cada seção gera um bloco de notícias. Ajuste, remova ou adicione conforme quiser.
# Tipos: "news" (notícias), "agenda" (eventos), "music" (recomendação musical)
# --------------------------------------------------------------------------
SECTIONS = [
    {
        "key": "brasil",
        "emoji": "🇧🇷",
        "title": "BRASIL",
        "query": "principais notícias Brasil hoje {data}",
        "type": "news",
    },
    {
        "key": "mundo",
        "emoji": "🌍",
        "title": "MUNDO",
        "query": "top world news today {data}",
        "type": "news",
    },
    {
        "key": "tech",
        "emoji": "⚡",
        "title": "TECH",
        "query": "technology news today AI startups software gadgets {data}",
        "type": "tech",
    },
    {
        "key": "negocios",
        "emoji": "💼",
        "title": "NEGÓCIOS",
        "query": "business news today {data}",
        "type": "news",
    },
    # Descomente e edite para adicionar uma seção de time de futebol:
    # {
    #     "key": "futebol",
    #     "emoji": "⚽",
    #     "title": "MEU TIME",
    #     "query": f"{FOOTBALL_TEAM} notícias hoje {{data}}",
    #     "type": "news",
    # },
    {
        "key": "agenda",
        "emoji": "🎯",
        "title": "AGENDA",
        "query": "eventos tech negócios shows Brasil próximas semanas {data}",
        "type": "agenda",
    },
    {
        "key": "musica",
        "emoji": "🎵",
        "title": "RECOMENDAÇÃO DO DIA",
        "query": "recomendação musical do dia",
        "type": "music",
    },
]

# Cards "interstitiais" entre seções. Mapeamento: seção -> tipo de card.
# Cards disponíveis: "dollar", "bitcoin", "music", "agenda", "next_match"
INTERSTITIAL_AFTER = {
    "brasil": "dollar",
    "mundo": "bitcoin",
    "tech": "music",
    "negocios": "agenda",
    # "futebol": "next_match",  # descomente se tiver a seção de futebol
}

# ==========================================================================
#  FIM DA PERSONALIZAÇÃO — o resto é o motor da newsletter
# ==========================================================================

MODEL = "gemini-2.5-flash"
MAX_WORKERS = 5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("newsletter")

SEARCH_TOOL = types.Tool(google_search=types.GoogleSearch())

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------
NEWS_SYSTEM = (
    "Você é um curador de notícias com tom descontraído, direto e levemente irônico.\n"
    "Hoje é {data}.\n"
    "Sua tarefa: buscar as notícias mais relevantes e recentes (últimas 24-48h) sobre o tema dado.\n"
    "Regras:\n"
    "- Só inclua notícias genuinamente novas. Se não houver nada relevante, retorne array vazio.\n"
    "- Contexto: UMA frase curta (máximo 25 palavras). Tom casual, irônico quando couber. Nunca formal.\n"
    "- Retorne SOMENTE JSON válido, sem markdown, sem texto extra.\n"
    "Formato JSON:\n"
    '[{"headline":"...","context":"uma frase curta de contexto","url":"url real da fonte","source":"nome do veículo"}]'
)

TECH_SYSTEM = (
    "Você é um curador de notícias de tecnologia com tom descontraído, direto e levemente irônico.\n"
    "Hoje é {data}.\n"
    "Sua tarefa: buscar as notícias de tech mais relevantes e recentes (últimas 24-48h).\n"
    "Regras:\n"
    "- Cubra o espectro amplo: IA, startups, software, gadgets, wearables, AR/VR, smart devices, etc.\n"
    "- NÃO concentre tudo em uma só empresa. Máximo 1 notícia de Apple, 1 de Google, etc.\n"
    "- Só inclua notícias genuinamente novas. Se não houver nada relevante, retorne array vazio.\n"
    "- Contexto: UMA frase curta (máximo 25 palavras). Tom casual, irônico quando couber. Nunca formal.\n"
    "- Retorne SOMENTE JSON válido, sem markdown, sem texto extra.\n"
    "Formato JSON:\n"
    '[{"headline":"...","context":"uma frase curta de contexto","url":"url real da fonte","source":"nome do veículo"}]'
)

AGENDA_SYSTEM = (
    "Você é um curador de eventos com tom descontraído e direto.\n"
    "Hoje é {data}.\n"
    "Sua tarefa: buscar eventos relevantes no Brasil nos próximos 30 dias.\n"
    "Tipos: conferências, meetups, lançamentos, shows, festivais.\n"
    "Regras:\n"
    "- Só inclua eventos reais com data e local confirmados.\n"
    "- Se não houver nada relevante, retorne array vazio.\n"
    "- Retorne SOMENTE JSON válido, sem markdown, sem texto extra.\n"
    "Formato JSON:\n"
    '[{"name":"...","date":"DD/MM","location":"...","url":"...","type":"show | tech | business"}]'
)

MUSIC_SYSTEM = (
    "Você é um curador musical com gosto apurado e tom casual.\n"
    "Sua tarefa: recomendar UMA música ou álbum para o dia com base no perfil musical do usuário.\n"
    f"Perfil: {MUSIC_PROFILE}\n"
    "Regras:\n"
    "- Pode ser algo novo, um clássico esquecido, um deep cut, uma descoberta lateral.\n"
    "- Busque o link real do Spotify.\n"
    "- O campo 'reason' deve ter NO MÁXIMO 15 palavras.\n"
    "- Retorne SOMENTE JSON válido, sem markdown, sem texto extra.\n"
    'Formato: {"artist":"...","title":"...","type":"track | album","reason":"frase curta","spotify_url":"https://open.spotify.com/..."}'
)

MARKET_SYSTEM = (
    "Você busca cotações financeiras atualizadas.\n"
    "Hoje é {data}.\n"
    "Sua tarefa: buscar a cotação atual do dólar (USD/BRL) e do Bitcoin (BTC/USD).\n"
    "Para cada um, informe o valor atual e a variação percentual do dia.\n"
    "Retorne SOMENTE JSON válido, sem markdown, sem texto extra.\n"
    'Formato: {"usd_brl":{"value":"5.12","change":"+0.3%","trend":"up"},'
    '"btc_usd":{"value":"87,234","change":"-1.2%","trend":"down"}}'
)

NEXT_MATCH_SYSTEM = (
    "Você busca informações sobre o próximo jogo de um time de futebol.\n"
    "Hoje é {data}.\n"
    "Time: {team}.\n"
    "Sua tarefa: encontrar o PRÓXIMO jogo agendado desse time.\n"
    "Preencha TODOS os campos com dados reais encontrados na busca.\n"
    "Retorne SOMENTE JSON válido, sem markdown, sem texto extra.\n"
    'Exemplo: {"opponent":"Adversário FC","date":"26/03","time":"19:00",'
    '"home_away":"casa","stadium":"Estádio X","competition":"Campeonato Y"}'
)

HEADER_SYSTEM = (
    "Você escreve o resumo de abertura de uma newsletter diária. Hoje é {data}.\n"
    "Leia as manchetes abaixo e escreva um parágrafo de resumo com EXATAMENTE 2 ou 3 frases completas.\n"
    "Cada frase deve citar um tema diferente das manchetes.\n"
    "Entre 30 e 50 palavras no total. Tom casual, direto, irônico quando couber.\n"
    "Tudo em caixa baixa. Sem saudação.\n"
    "RESPONDA SOMENTE COM O PARÁGRAFO PRONTO."
)

SYSTEM_MAP = {
    "news": NEWS_SYSTEM,
    "tech": TECH_SYSTEM,
    "agenda": AGENDA_SYSTEM,
    "music": MUSIC_SYSTEM,
}


# ---------------------------------------------------------------------------
# Gemini helpers
# ---------------------------------------------------------------------------
def get_client() -> genai.Client:
    return genai.Client(api_key=os.environ["GEMINI_API_KEY"])


def _try_parse(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    repaired = re.sub(r"'(\w)", r'"\1', re.sub(r"(\w)'", r'\1"', text))
    repaired = repaired.replace("':", '":').replace(",'", ',"').replace("['", '["').replace("']", '"]')
    try:
        return json.loads(repaired)
    except json.JSONDecodeError:
        pass
    return None


def extract_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```\s*$", "", text)

    result = _try_parse(text)
    if result is not None:
        return result

    start_arr = text.find("[")
    start_obj = text.find("{")
    if start_arr >= 0 and (start_obj < 0 or start_arr < start_obj):
        end = text.rfind("]")
        if end > start_arr:
            result = _try_parse(text[start_arr:end + 1])
            if result is not None:
                return result
    if start_obj >= 0:
        end = text.rfind("}")
        if end > start_obj:
            result = _try_parse(text[start_obj:end + 1])
            if result is not None:
                return result

    raise json.JSONDecodeError("Could not extract JSON", text, 0)


def text_to_json(client: genai.Client, raw_text: str, json_format: str) -> dict | list | None:
    """Second-pass: convert free-form text to JSON (no search, cheap call)."""
    prompt = (
        "Converta o texto abaixo em JSON válido no formato especificado.\n"
        "Retorne SOMENTE o JSON, sem markdown, sem explicação.\n\n"
        f"Formato esperado:\n{json_format}\n\n"
        f"Texto:\n{raw_text}"
    )
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                max_output_tokens=2048,
                temperature=0.1,
            ),
        )
        out = response.text.strip() if response.text else ""
        if out:
            return extract_json(out)
    except Exception as exc:
        log.warning("text_to_json falhou: %s", exc)
    return None


JSON_FORMATS = {
    "news": '[{"headline":"título","context":"contexto curto","url":"https://...","source":"veículo"}]',
    "tech": '[{"headline":"título","context":"contexto curto","url":"https://...","source":"veículo"}]',
    "agenda": '[{"name":"evento","date":"DD/MM","location":"local","url":"https://...","type":"show ou tech ou business"}]',
    "music": '{"artist":"artista","title":"música","type":"track ou album","reason":"frase curta","spotify_url":"https://open.spotify.com/..."}',
}


def call_section(client: genai.Client, section: dict, data_str: str,
                 _retry: int = 0):
    system_tpl = SYSTEM_MAP.get(section["type"], NEWS_SYSTEM)
    system = system_tpl.replace("{data}", data_str)
    query = section["query"].replace("{data}", data_str)

    log.info("Buscando: %s%s", section["title"],
             f" (tentativa {_retry + 1})" if _retry else "")
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=query,
            config=types.GenerateContentConfig(
                system_instruction=system,
                tools=[SEARCH_TOOL],
                max_output_tokens=2048,
                temperature=0.7,
            ),
        )

        raw = response.text.strip() if response.text else ""
        if not raw:
            log.warning("Seção %s retornou vazio", section["key"])
            if _retry < 1:
                return call_section(client, section, data_str, _retry + 1)
            return section["key"], None

        try:
            data = extract_json(raw)
        except json.JSONDecodeError:
            fmt = JSON_FORMATS.get(section["type"], JSON_FORMATS["news"])
            log.info("Seção %s: JSON direto falhou, tentando two-step...", section["key"])
            data = text_to_json(client, raw, fmt)
            if data is None:
                if _retry < 1:
                    return call_section(client, section, data_str, _retry + 1)
                return section["key"], None

        log.info("Seção %s: OK (%s itens)", section["key"],
                 len(data) if isinstance(data, list) else 1)
        return section["key"], data

    except Exception as exc:
        if _retry < 1:
            log.warning("Seção %s falhou (%s), retentando...", section["key"], exc)
            return call_section(client, section, data_str, _retry + 1)
        log.error("Erro na seção %s: %s", section["key"], exc)
        return section["key"], None


def call_market(client: genai.Client, data_str: str,
                _retry: int = 0) -> dict | None:
    system = MARKET_SYSTEM.replace("{data}", data_str)
    log.info("Buscando: COTAÇÕES%s",
             f" (tentativa {_retry + 1})" if _retry else "")
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=f"cotação dólar e bitcoin hoje {data_str}",
            config=types.GenerateContentConfig(
                system_instruction=system,
                tools=[SEARCH_TOOL],
                max_output_tokens=300,
                temperature=0.2,
            ),
        )
        raw = response.text.strip() if response.text else ""
        if not raw:
            if _retry < 1:
                return call_market(client, data_str, _retry + 1)
            return None
        try:
            data = extract_json(raw)
        except json.JSONDecodeError:
            log.info("Cotações: JSON direto falhou, tentando two-step...")
            data = text_to_json(client, raw,
                '{"usd_brl":{"value":"5.12","change":"+0.3%","trend":"up"},'
                '"btc_usd":{"value":"87234","change":"-1.2%","trend":"down"}}')
            if data is None:
                if _retry < 1:
                    return call_market(client, data_str, _retry + 1)
                return None
        log.info("Cotações: OK")
        return data
    except Exception as exc:
        if _retry < 1:
            log.warning("Cotações falhou (%s), retentando...", exc)
            return call_market(client, data_str, _retry + 1)
        log.error("Erro nas cotações: %s", exc)
        return None


def call_next_match(client: genai.Client, data_str: str) -> dict | None:
    if not FOOTBALL_TEAM:
        return None
    system = NEXT_MATCH_SYSTEM.replace("{data}", data_str).replace("{team}", FOOTBALL_TEAM)
    log.info("Buscando: PRÓXIMO JOGO %s", FOOTBALL_TEAM)
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=f"próximo jogo do {FOOTBALL_TEAM} agenda {data_str}",
            config=types.GenerateContentConfig(
                system_instruction=system,
                tools=[SEARCH_TOOL],
                max_output_tokens=300,
                temperature=0.2,
            ),
        )
        raw = response.text.strip() if response.text else ""
        if not raw:
            return None
        try:
            data = extract_json(raw)
        except json.JSONDecodeError:
            log.info("Próximo jogo: JSON direto falhou, tentando two-step...")
            data = text_to_json(client, raw,
                '{"opponent":"Rival FC","date":"26/03","time":"19:00",'
                '"home_away":"casa","stadium":"Estádio X","competition":"Campeonato Y"}')
        if data and isinstance(data, dict) and data.get("opponent"):
            log.info("Próximo jogo: OK (%s)", data.get("opponent"))
            return data
        return None
    except Exception as exc:
        log.error("Erro no próximo jogo: %s", exc)
        return None


def call_header(client: genai.Client, data_str: str,
                headlines: list[str] | None = None) -> str:
    if not headlines:
        return "as principais notícias do dia, direto na sua caixa de entrada"

    context = "\nManchetes do dia:\n- " + "\n- ".join(headlines[:10])
    system = HEADER_SYSTEM.replace("{data}", data_str) + context
    no_think = types.ThinkingConfig(thinking_budget=0)

    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=f"escreva o parágrafo de resumo da newsletter de {data_str}",
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    thinking_config=no_think,
                    max_output_tokens=1024,
                    temperature=0.7,
                ),
            )
            raw = response.text.strip() if response.text else ""
            if not raw:
                continue

            raw = re.sub(r"^```.*?```$", "", raw, flags=re.DOTALL).strip()
            raw = raw.strip('"\'*')

            for kw in ["claro", "aqui está", "segue", "pode ser", "sugestão",
                        "com base", "resumo:"]:
                if raw.lower().startswith(kw):
                    rest = raw.split("\n", 1)
                    raw = rest[1].strip() if len(rest) > 1 else raw[len(kw):].strip(": \n")
                    break

            if len(raw.split()) < 15:
                continue

            if len(raw) > 300:
                raw = ". ".join(raw[:300].split(". ")[:-1]) or raw[:297] + "..."

            return raw.lower()

        except Exception as exc:
            log.warning("Erro no cabeçalho (tentativa %d): %s", attempt + 1, exc)

    return "as principais notícias do dia, direto na sua caixa de entrada"


# ---------------------------------------------------------------------------
# HTML components
# ---------------------------------------------------------------------------
def section_header(emoji: str, title: str) -> str:
    return (
        '<tr><td style="padding:28px 0 12px 0;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0">'
        f'<tr><td style="background:#1a1a1a;padding:10px 16px;border-radius:6px;">'
        f'<span style="font-size:13px;font-weight:700;color:#ffffff;text-transform:uppercase;'
        f'letter-spacing:1.5px;">{emoji}&nbsp;&nbsp;{title}</span>'
        '</td></tr></table></td></tr>\n'
    )


def build_news_section(emoji: str, title: str, items: list) -> str:
    if not items:
        return ""
    rows = section_header(emoji, title)
    for i, item in enumerate(items):
        source = item.get("source", "fonte")
        url = item.get("url", "#")
        border = "border-bottom:1px solid #f0f0f0;" if i < len(items) - 1 else ""
        rows += (
            f'<tr><td style="padding:12px 0 12px 16px;font-size:15px;line-height:1.6;'
            f'color:#222;{border}">'
            f'<a href="{url}" style="color:#1a1a1a;text-decoration:none;">'
            f'<strong>{item["headline"]}</strong></a> '
            f'<span style="color:#444;">— {item["context"]}</span> '
            f'<span style="color:#999;font-size:12px;">({source})</span>'
            '</td></tr>\n'
        )
    return rows


def build_agenda_card(items: list | None) -> str:
    if not items:
        return ""
    lines_html = ""
    for item in items[:3]:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        date = item.get("date") or ""
        location = item.get("location") or ""
        url = item.get("url") or "#"
        tag = item.get("type", "evento")
        tag_color = "#2d6a4f" if tag == "show" else "#1a5276"
        meta = " · ".join(p for p in [date, location] if p)
        lines_html += (
            f'<p style="margin:0 0 6px;font-size:13px;color:#222;line-height:1.5;">'
            f'<a href="{url}" style="color:#1a1a1a;text-decoration:none;">'
            f'<strong>{item["name"]}</strong></a>'
            f'{f" — <span style=&quot;color:#666;&quot;>{meta}</span>" if meta else ""}'
            f' <span style="display:inline-block;font-size:10px;padding:1px 6px;border-radius:3px;'
            f'background:{tag_color};color:#fff;vertical-align:middle;">{tag}</span></p>'
        )
    if not lines_html:
        return ""
    return (
        '<tr><td style="padding:20px 0 4px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="background:#f8f9fa;border-radius:8px;border-left:4px solid #e67e22;">'
        '<tr><td style="padding:14px 18px;">'
        '<p style="margin:0 0 8px;font-size:14px;font-weight:700;color:#1a1a1a;">'
        '🎯&nbsp;&nbsp;Agenda</p>'
        f'{lines_html}'
        '</td></tr></table></td></tr>\n'
    )


def build_dollar_card(market: dict | None) -> str:
    if not market or "usd_brl" not in market:
        return ""
    d = market["usd_brl"]
    trend = d.get("trend", "")
    arrow = "▲" if trend == "up" else "▼" if trend == "down" else "–"
    color = "#16a34a" if trend == "up" else "#dc2626" if trend == "down" else "#666"
    return _interstitial_card(
        "💵", "Dólar", f'R$ {d.get("value", "—")}',
        f'{arrow} {d.get("change", "")}', color, "#16a34a")


def build_bitcoin_card(market: dict | None) -> str:
    if not market or "btc_usd" not in market:
        return ""
    b = market["btc_usd"]
    trend = b.get("trend", "")
    arrow = "▲" if trend == "up" else "▼" if trend == "down" else "–"
    color = "#16a34a" if trend == "up" else "#dc2626" if trend == "down" else "#666"
    return _interstitial_card(
        "₿", "Bitcoin", f'US$ {b.get("value", "—")}',
        f'{arrow} {b.get("change", "")}', color, "#f59e0b")


def _interstitial_card(icon, label, value, change, change_color, accent):
    return (
        '<tr><td style="padding:20px 0 4px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="background:#f8f9fa;border-radius:8px;border-left:4px solid {accent};">'
        '<tr><td style="padding:14px 18px;">'
        f'<span style="font-size:18px;vertical-align:middle;">{icon}</span>'
        f'&nbsp;&nbsp;<span style="font-size:14px;font-weight:700;color:#1a1a1a;'
        f'vertical-align:middle;">{label}</span>'
        f'&nbsp;&nbsp;<span style="font-size:15px;color:#1a1a1a;vertical-align:middle;">'
        f'{value}</span>'
        f'&nbsp;&nbsp;<span style="font-size:13px;color:{change_color};font-weight:600;'
        f'vertical-align:middle;">{change}</span>'
        '</td></tr></table></td></tr>\n'
    )


def build_music_card(rec: dict | None) -> str:
    if not rec:
        return ""
    spotify_url = rec.get("spotify_url", "#")
    return (
        '<tr><td style="padding:20px 0 4px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="background:#f8f9fa;border-radius:8px;border-left:4px solid #1DB954;">'
        '<tr><td style="padding:14px 18px;">'
        '<p style="margin:0 0 4px;font-size:15px;font-weight:700;color:#1a1a1a;">'
        f'🎵&nbsp;&nbsp;{rec.get("artist", "")} — {rec.get("title", "")}</p>'
        f'<p style="margin:0 0 8px;font-size:13px;color:#555;line-height:1.4;">'
        f'{rec.get("reason", "")}</p>'
        f'<a href="{spotify_url}" style="display:inline-block;padding:6px 16px;'
        f'background:#1DB954;color:#fff;font-size:13px;font-weight:600;border-radius:16px;'
        f'text-decoration:none;">▶ Ouvir no Spotify</a>'
        '</td></tr></table></td></tr>\n'
    )


def _clean_field(val: str | None) -> str:
    if not val:
        return ""
    placeholders = ["dd/mm", "hh:mm", "nome do", "estádio", "campeonato",
                     "adversário", "cidade", "local", "...", "___"]
    if any(p in val.lower() for p in placeholders):
        return ""
    return val.strip()


def build_next_match_card(match: dict | None) -> str:
    if not match or not _clean_field(match.get("opponent")) or not FOOTBALL_TEAM:
        return ""
    opp = _clean_field(match.get("opponent"))
    date = _clean_field(match.get("date"))
    time = _clean_field(match.get("time"))
    ha = _clean_field(match.get("home_away"))
    stadium = _clean_field(match.get("stadium"))
    comp = _clean_field(match.get("competition"))
    ha_label = "🏠 Casa" if ha and "casa" in ha.lower() else "✈️ Fora" if ha and "fora" in ha.lower() else ""
    parts = [p for p in [date, time, stadium, ha_label, comp] if p]
    meta = " · ".join(parts)
    team_short = FOOTBALL_TEAM.split()[0]
    return (
        '<tr><td style="padding:20px 0 4px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="background:#f8f9fa;border-radius:8px;border-left:4px solid #0d47a1;">'
        '<tr><td style="padding:14px 18px;">'
        f'<p style="margin:0 0 6px;font-size:14px;font-weight:700;color:#1a1a1a;">'
        f'⚽&nbsp;&nbsp;Próximo jogo</p>'
        f'<p style="margin:0 0 3px;font-size:15px;color:#222;">'
        f'<strong>{team_short} x {opp}</strong></p>'
        f'{f"<p style=&quot;margin:0;font-size:13px;color:#666;&quot;>{meta}</p>" if meta else ""}'
        '</td></tr></table></td></tr>\n'
    )


# ---------------------------------------------------------------------------
# Feedback block (optional — only rendered if GOOGLE_FORM_ID is set)
# ---------------------------------------------------------------------------
def feedback_block(data_str: str, now: datetime) -> str:
    if not GOOGLE_FORM_ID or not FORM_FIELD_NOTA or not FORM_FIELD_DATA:
        return ""
    date_params = (
        f"entry.{FORM_FIELD_DATA}_year={now.year}"
        f"&entry.{FORM_FIELD_DATA}_month={now.month}"
        f"&entry.{FORM_FIELD_DATA}_day={now.day}"
    )
    base = (
        f"https://docs.google.com/forms/d/{GOOGLE_FORM_ID}/viewform"
        f"?usp=pp_url&{date_params}"
    )
    buttons = ""
    for n in range(1, 6):
        url = f"{base}&entry.{FORM_FIELD_NOTA}={n}"
        buttons += (
            f'<a href="{url}" style="display:inline-block;width:38px;height:38px;'
            f'line-height:38px;text-align:center;background:#e8e8e8;border-radius:50%;'
            f'color:#333;font-size:15px;font-weight:700;text-decoration:none;'
            f'margin:0 5px;">{n}</a>'
        )
    return (
        '<tr><td style="padding:0;">'
        '<div style="margin:32px 0;padding:24px 20px;background:#f8f9fa;'
        'border-radius:10px;text-align:center;">'
        '<p style="margin:0 0 16px;font-size:14px;color:#444;font-weight:600;">'
        'como foi o brief de hoje?</p>'
        f'<div>{buttons}</div>'
        '<p style="margin:16px 0 0;font-size:12px;color:#999;">'
        'clica no número · 10 segundos · vai ajudar a melhorar</p>'
        '</div></td></tr>\n'
    )


# ---------------------------------------------------------------------------
# Email builder
# ---------------------------------------------------------------------------
def build_email(results, header_line, data_extenso, data_str, now, market,
                next_match=None):
    interstitial_builders = {
        "dollar": lambda: build_dollar_card(market),
        "bitcoin": lambda: build_bitcoin_card(market),
        "music": lambda: build_music_card(results.get("musica")),
        "agenda": lambda: build_agenda_card(results.get("agenda")),
        "next_match": lambda: build_next_match_card(next_match),
    }

    body_rows = ""
    rendered_sections = []

    for sec in SECTIONS:
        key = sec["key"]
        data = results.get(key)
        if data is None:
            continue
        if sec["type"] in ("music", "agenda"):
            continue

        body_rows += build_news_section(sec["emoji"], sec["title"], data)
        rendered_sections.append(key)

        if key in INTERSTITIAL_AFTER:
            card_key = INTERSTITIAL_AFTER[key]
            if card_key in interstitial_builders:
                body_rows += interstitial_builders[card_key]()

    for card_key in ["dollar", "bitcoin", "music", "agenda", "next_match"]:
        needed_after = [k for k, v in INTERSTITIAL_AFTER.items() if v == card_key]
        if not any(k in rendered_sections for k in needed_after):
            if card_key in interstitial_builders:
                card_html = interstitial_builders[card_key]()
                if card_html:
                    body_rows += card_html

    body_rows += feedback_block(data_str, now)

    header_bg = (
        f"background-image:url('{HEADER_IMAGE_URL}');background-size:cover;"
        f"background-position:center;background-color:#d4d0c8;"
        if HEADER_IMAGE_URL else "background:#1a1a1a;"
    )

    return f"""\
<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#f4f4f4;font-family:-apple-system,BlinkMacSystemFont,\
'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f4f4f4;">
<tr><td align="center" style="padding:24px 12px;">
<table width="600" cellpadding="0" cellspacing="0" border="0" \
style="max-width:600px;width:100%;background:#ffffff;border-radius:12px;\
overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,0.06);">

  <!-- Header -->
  <tr><td style="{header_bg}">
    <table width="100%" cellpadding="0" cellspacing="0" border="0">
    <tr><td style="padding:28px 24px 32px;background:rgba(0,0,0,0.35);">
      <p style="margin:0;font-size:13px;color:rgba(255,255,255,0.8);\
font-weight:500;">{data_extenso}</p>
    </td></tr></table>
  </td></tr>

  <!-- Summary -->
  <tr><td style="padding:20px 24px 4px;">
    <div style="border-left:3px solid #ccc;padding:10px 16px;background:#fafafa;\
border-radius:0 6px 6px 0;">
      <p style="margin:0;font-size:14px;color:#444;font-style:italic;\
line-height:1.6;">{header_line}</p>
    </div>
  </td></tr>

  <!-- Body -->
  <tr><td style="padding:0 24px 8px;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0">
  {body_rows}
  </table>
  </td></tr>

  <!-- Footer -->
  <tr><td style="background:#f8f9fa;padding:20px 24px;text-align:center;\
font-size:12px;color:#999;border-top:1px solid #eee;">
    {NEWSLETTER_NAME} · {data_str} · gerado automaticamente
  </td></tr>

</table>
</td></tr></table>
</body></html>"""


# ---------------------------------------------------------------------------
# Email sender
# ---------------------------------------------------------------------------
def send_email(html: str, data_extenso: str):
    sender = os.environ["GMAIL_USER"]
    password = os.environ["GMAIL_APP_PASSWORD"]
    recipient = os.environ["RECIPIENT_EMAIL"]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"📰 {NEWSLETTER_NAME} — {data_extenso}"
    msg["From"] = f"{NEWSLETTER_NAME} <{sender}>"
    msg["To"] = recipient
    msg.attach(MIMEText(html, "html", "utf-8"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender, password)
        server.sendmail(sender, recipient, msg.as_string())

    log.info("Email enviado para %s", recipient)


# ---------------------------------------------------------------------------
# Google Sheets logging (optional)
# ---------------------------------------------------------------------------
def log_to_sheets(data_str, results, rec, market, status):
    sheet_id = os.environ.get("GOOGLE_SHEET_ID", "")
    sa_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    if not sheet_id or not sa_json:
        return
    try:
        import gspread
        from google.oauth2.service_account import Credentials

        creds = Credentials.from_service_account_info(
            json.loads(sa_json),
            scopes=["https://www.googleapis.com/auth/spreadsheets",
                     "https://www.googleapis.com/auth/drive"])
        gc = gspread.authorize(creds)
        spreadsheet = gc.open_by_key(sheet_id)

        try:
            ws = spreadsheet.worksheet("log_envios")
        except Exception:
            ws = spreadsheet.add_worksheet(title="log_envios", rows=1000, cols=8)
            ws.append_row(["timestamp", "data_edicao", "secoes_enviadas",
                           "total_itens", "recomendacao", "usd_brl", "btc_usd", "status"])

        secoes, total = [], 0
        for s in SECTIONS:
            d = results.get(s["key"])
            if d is None or s["key"] == "musica":
                continue
            secoes.append(s["title"])
            if isinstance(d, list):
                total += len(d)

        rec_label = ""
        if rec:
            rec_label = f'{rec.get("artist", "")} — {rec.get("title", "")}'
            total += 1

        usd = btc = ""
        if market:
            ud = market.get("usd_brl", {})
            bd = market.get("btc_usd", {})
            usd = f'R$ {ud.get("value", "")} ({ud.get("change", "")})'
            btc = f'US$ {bd.get("value", "")} ({bd.get("change", "")})'

        ws.append_row([datetime.now(TZ).isoformat(), data_str,
                        ", ".join(secoes), total, rec_label, usd, btc, status])
        log.info("Log registrado no Sheets")
    except Exception as exc:
        log.error("Falha ao logar no Sheets (não-fatal): %s", exc)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    now = datetime.now(TZ)
    data_str = now.strftime("%d/%m/%Y")
    data_extenso = now.strftime("%A, %d de %B de %Y")

    locale_map = {
        "Monday": "segunda-feira", "Tuesday": "terça-feira",
        "Wednesday": "quarta-feira", "Thursday": "quinta-feira",
        "Friday": "sexta-feira", "Saturday": "sábado", "Sunday": "domingo",
        "January": "janeiro", "February": "fevereiro", "March": "março",
        "April": "abril", "May": "maio", "June": "junho",
        "July": "julho", "August": "agosto", "September": "setembro",
        "October": "outubro", "November": "novembro", "December": "dezembro",
    }
    for en, pt in locale_map.items():
        data_extenso = data_extenso.replace(en, pt)

    log.info("=== %s — %s ===", NEWSLETTER_NAME, data_str)

    client = get_client()
    results: dict = {}

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {
            pool.submit(call_section, client, sec, data_str): sec["key"]
            for sec in SECTIONS
        }
        market_future = pool.submit(call_market, client, data_str)
        match_future = pool.submit(call_next_match, client, data_str)

        for future in as_completed(futures):
            key, data = future.result()
            results[key] = data

        market = market_future.result()
        next_match = match_future.result()

    all_headlines = []
    for sec in SECTIONS:
        items = results.get(sec["key"])
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and "headline" in item:
                    all_headlines.append(item["headline"])

    header_line = call_header(client, data_str, all_headlines or None)

    news_keys = [s["key"] for s in SECTIONS if s["type"] in ("news", "tech")]
    if not any(results.get(k) for k in news_keys):
        log.error("Nenhuma seção retornou conteúdo. Email não será enviado.")
        log_to_sheets(data_str, results, None, market, "erro: nenhum conteúdo")
        sys.exit(1)

    html = build_email(results, header_line, data_extenso, data_str, now,
                       market, next_match)
    rec = results.get("musica")

    try:
        send_email(html, data_extenso)
        log_to_sheets(data_str, results, rec, market, "enviado")
    except Exception as exc:
        log.error("Falha ao enviar email: %s", exc)
        log_to_sheets(data_str, results, rec, market, f"erro: {exc}")
        sys.exit(1)

    log.info("Concluído com sucesso.")


if __name__ == "__main__":
    main()
