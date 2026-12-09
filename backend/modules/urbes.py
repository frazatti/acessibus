import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
import requests
from modules.time_utils import now_br

_cache_lock = threading.Lock()
_cache_mem: Optional[Dict[str, Any]] = None

URBES_URL = "https://www.urbes.com.br/consulta-horarios"
URBES_ITINERARIO_URL = "https://www.urbes.com.br/views/tools/itinerarios.php"
USER_AGENT = "AcessiBus-Uniso/1.0 (Projeto de Extensao Acessibilidade)"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
CACHE_PATH = os.path.join(SESSIONS_DIR, "urbes_cache.json")

LINES_INDEX_TTL_SEC = 7 * 24 * 3600  # 7 dias para índice de linhas
SCHEDULE_TTL_SEC = 24 * 3600         # 24 horas para tabela de horários de cada linha
ITINERARY_TTL_SEC = 7 * 24 * 3600    # 7 dias para itinerário / plataforma / ponto

DAY_KEYS = ["dias_uteis", "sabado", "domingo", "especiais"]


def _normalize_line_code(code: str) -> str:
    """Normaliza código de linha: '06' -> '6', ' 52 ' -> '52', 'A181' -> 'A181'."""
    s = re.sub(r"\s+", "", (code or "").upper())
    # Remove zeros à esquerda se for puramente numérico (ex: '06' -> '6')
    if s.isdigit():
        s = str(int(s))
    return s


def _load_cache() -> Dict[str, Any]:
    global _cache_mem
    with _cache_lock:
        if _cache_mem is not None:
            return _cache_mem
        if os.path.exists(CACHE_PATH):
            try:
                with open(CACHE_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("lines_index", {})
                    data.setdefault("lines_index_ts", 0)
                    data.setdefault("schedules", {})
                    data.setdefault("itineraries", {})
                    _cache_mem = data
                    return _cache_mem
            except Exception:
                pass
        _cache_mem = {"lines_index": {}, "lines_index_ts": 0, "schedules": {}, "itineraries": {}}
        return _cache_mem


def _save_cache(data: Dict[str, Any]) -> None:
    global _cache_mem
    with _cache_lock:
        _cache_mem = data
        try:
            os.makedirs(SESSIONS_DIR, exist_ok=True)
            tmp_path = f"{CACHE_PATH}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, CACHE_PATH)
        except Exception as e:
            print(f"[Urbes] Aviso ao salvar cache: {e}", flush=True)


def _fetch_lines_index(cache: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """Mapeia código normalizado da linha (ex: '52', 'A181', '48/2') -> {'value': '52', 'nome': '...'}."""
    now = time.time()
    if cache.get("lines_index") and (now - cache.get("lines_index_ts", 0)) < LINES_INDEX_TTL_SEC:
        return cache["lines_index"]

    try:
        resp = requests.get(URBES_URL, timeout=10, headers={"User-Agent": USER_AGENT})
        if resp.status_code != 200:
            return cache.get("lines_index") or {}

        index: Dict[str, Dict[str, str]] = {}
        for val, label in re.findall(r'<option[^>]*value=["\']([^"\']*)["\'][^>]*>([^<]+)</option>', resp.text, re.I):
            val = val.strip()
            label = label.strip()
            if not val or val == "-1":
                continue
            # Extrai o código entre parênteses no final, ex: "Cidade Universitária ( 52 )"
            m = re.search(r"\(\s*([^)]+?)\s*\)\s*$", label)
            code_raw = m.group(1) if m else val
            norm_code = _normalize_line_code(code_raw)
            entry = {"value": val, "codigo": code_raw.strip(), "nome": label}
            index[norm_code] = entry
            # Também indexa pelo value direto caso difira
            norm_val = _normalize_line_code(val)
            if norm_val not in index:
                index[norm_val] = entry

        if index:
            cache["lines_index"] = index
            cache["lines_index_ts"] = now
            _save_cache(cache)
        return index
    except Exception as e:
        print(f"[Urbes] Erro ao carregar índice de linhas: {e}", flush=True)
        return cache.get("lines_index") or {}


def _parse_schedule_html(html: str) -> Dict[str, Dict[str, List[str]]]:
    """Extrai horários de cada tabela (dias_uteis, sabado, domingo, especiais) agrupados por coluna (Terminal/Bairro)."""
    tables = list(re.finditer(r'<table[^>]*class="table table-bordered table-hover"[^>]*>(.*?)</table>', html, re.S | re.I))
    parsed: Dict[str, Dict[str, List[str]]] = {}

    for idx, match in enumerate(tables):
        if idx >= len(DAY_KEYS):
            break
        day_key = DAY_KEYS[idx]
        table_html = match.group(1)

        thead_m = re.search(r"<thead>(.*?)</thead>", table_html, re.S | re.I)
        tbody_m = re.search(r"<tbody>(.*?)</tbody>", table_html, re.S | re.I)
        if not thead_m or not tbody_m:
            parsed[day_key] = {}
            continue

        headers = [
            re.sub(r"<[^>]+>", "", h).strip()
            for h in re.findall(r"<td[^>]*>(.*?)</td>", thead_m.group(1), re.S | re.I)
        ]

        cols: Dict[str, set] = {}
        for row_html in re.findall(r"<tr[^>]*>(.*?)</tr>", tbody_m.group(1), re.S | re.I):
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S | re.I)
            for col_i, cell_html in enumerate(cells):
                if col_i >= len(headers):
                    continue
                col_name = headers[col_i] or f"Origem_{col_i}"
                text = re.sub(r"<[^>]+>", "", cell_html).strip()
                time_m = re.search(r"\b(\d{2}:\d{2})\b", text)
                if time_m:
                    cols.setdefault(col_name, set()).add(time_m.group(1))

        parsed[day_key] = {k: sorted(v) for k, v in cols.items()}

    return parsed


FIXED_HOLIDAYS_SOROCABA: Dict[Tuple[int, int], str] = {
    (1, 1): "Confraternização Universal (Ano Novo)",
    (4, 21): "Tiradentes",
    (5, 1): "Dia do Trabalho",
    (7, 9): "Revolução Constitucionalista (SP)",
    (8, 15): "Aniversário de Sorocaba (Feriado Municipal)",
    (9, 7): "Independência do Brasil",
    (10, 12): "Nossa Senhora Aparecida",
    (11, 2): "Finados",
    (11, 15): "Proclamação da República",
    (11, 20): "Dia da Consciência Negra",
    (12, 25): "Natal",
}


def _easter_date(year: int) -> date:
    """Calcula a data da Páscoa pelo algoritmo gregoriano de Meeus/Jones/Butcher."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def get_holiday_name(d: date) -> Optional[str]:
    """Retorna o nome do feriado nacional, estadual (SP) ou municipal (Sorocaba), ou None."""
    fixed = FIXED_HOLIDAYS_SOROCABA.get((d.month, d.day))
    if fixed:
        return fixed
    easter = _easter_date(d.year)
    if d == easter - timedelta(days=2):
        return "Sexta-feira Santa"
    if d == easter + timedelta(days=60):
        return "Corpus Christi"
    return None


def _get_current_day_key(now: Optional[datetime] = None) -> Tuple[str, Optional[str]]:
    dt = now or now_br()
    holiday = get_holiday_name(dt.date())
    if holiday:
        return "domingo", holiday
    wd = dt.weekday()  # 0=seg .. 5=sab, 6=dom
    if wd == 5:
        return "sabado", None
    if wd == 6:
        return "domingo", None
    return "dias_uteis", None


def _filter_upcoming(times: List[str], ref_hhmm: str, limit: int = 4) -> List[str]:
    upcoming = [t for t in times if t >= ref_hhmm]
    return upcoming[:limit]


def _lookup_line_meta(index: Dict[str, Dict[str, str]], linha: str) -> Optional[Dict[str, str]]:
    """Busca a linha no índice da Urbes; se o Google Maps enviar prefixo extra (ex: 'T30' -> '30'), faz fallback sem a letra."""
    norm = _normalize_line_code(linha)
    if not norm:
        return None
    meta = index.get(norm)
    if meta:
        return meta
    # Fallback para prefixos do GTFS do Google Maps que não existem na Urbes (ex: 'T30' -> '30')
    m = re.match(r"^[A-Z](\d+(?:/\d+)?)$", norm)
    if m:
        stripped = _normalize_line_code(m.group(1))
        return index.get(stripped)
    return None


def get_urbes_line_schedule(linha: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Retorna os próximos horários oficiais da Urbes para uma linha (com cache em disco de 24h)."""
    if not _normalize_line_code(linha):
        return None

    cache = _load_cache()
    index = _fetch_lines_index(cache)
    line_meta = _lookup_line_meta(index, linha)
    if not line_meta:
        return None

    line_value = line_meta["value"]
    schedules = cache.get("schedules", {})
    cached = schedules.get(line_value)
    ts_now = time.time()

    if cached and (ts_now - cached.get("ts", 0)) < SCHEDULE_TTL_SEC:
        table = cached["data"]
        source = "cache"
    else:
        try:
            t0 = time.perf_counter()
            resp = requests.post(
                URBES_URL,
                data={"linha": line_value},
                timeout=10,
                headers={"User-Agent": USER_AGENT},
            )
            try:
                from modules.admin import record_latency
                record_latency("urbes", (time.perf_counter() - t0) * 1000.0)
            except Exception:
                pass
            if resp.status_code != 200:
                return None
            table = _parse_schedule_html(resp.text)
            schedules[line_value] = {"ts": ts_now, "nome": line_meta["nome"], "data": table}
            cache["schedules"] = schedules
            _save_cache(cache)
            source = "urbes_live"
            print(f"[Urbes] Horários da linha {line_meta['codigo']} sincronizados e cacheados por 24h.", flush=True)
        except Exception as e:
            print(f"[Urbes] Erro ao buscar linha {line_value}: {e}", flush=True)
            if cached:
                table = cached["data"]
                source = "cache_stale"
            else:
                return None

    dt = now or now_br()
    day_key, holiday_name = _get_current_day_key(dt)
    ref_hhmm = dt.strftime("%H:%M")
    day_table = table.get(day_key) or {}

    proximas = {
        origem: _filter_upcoming(horarios, ref_hhmm, limit=4)
        for origem, horarios in day_table.items()
    }

    res: Dict[str, Any] = {
        "fonte": f"urbes ({source})",
        "linha": line_meta["codigo"],
        "nome_linha": line_meta["nome"],
        "tipo_dia": day_key,
        "hora_referencia": ref_hhmm,
        "proximas_saidas": proximas,
        "total_horarios_dia": {k: len(v) for k, v in day_table.items()},
    }
    if holiday_name:
        res["feriado"] = holiday_name
    return res


def _clean_html_text(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", text).strip()


def _parse_itinerary_html(html: str) -> Dict[str, Any]:
    """Extrai terminal, plataforma, ponto, empresa e listas de ruas (ida e volta) de itinerarios.php."""
    meta: Dict[str, str] = {}
    tables = re.findall(r"<table[^>]*>(.*?)</table>", html, re.S | re.I)

    if tables:
        # Tabela 1: metadados (Terminal, Plataforma, Ponto, Empresa)
        cells = [_clean_html_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tables[0], re.S | re.I)]
        for i in range(0, len(cells) - 1, 2):
            key = cells[i].rstrip(":").strip().lower()
            val = cells[i + 1].strip()
            if key in ("terminal", "plataforma", "ponto", "empresa", "atendimento") and val:
                meta[key] = val

    ida: List[str] = []
    volta: List[str] = []
    header_ida = "Sentido Ida"
    header_volta = "Sentido Volta"

    if len(tables) >= 2:
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tables[1], re.S | re.I)
        for idx, row_html in enumerate(rows):
            tds = [_clean_html_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S | re.I)]
            if len(tds) < 2:
                continue
            if idx == 0:
                header_ida = tds[0] or header_ida
                header_volta = tds[1] or header_volta
                continue
            if tds[0]:
                ida.append(tds[0])
            if tds[1]:
                volta.append(tds[1])

    return {
        "terminal": meta.get("terminal", ""),
        "plataforma": meta.get("plataforma", ""),
        "ponto": meta.get("ponto", ""),
        "empresa": meta.get("empresa", ""),
        "sentido_ida": header_ida,
        "ruas_ida": ida,
        "sentido_volta": header_volta,
        "ruas_volta": volta,
    }


def get_urbes_itinerary(linha: str) -> Optional[Dict[str, Any]]:
    """Retorna terminal, plataforma, ponto e itinerário completo (ida/volta) da Urbes com cache de 7 dias."""
    if not _normalize_line_code(linha):
        return None

    cache = _load_cache()
    index = _fetch_lines_index(cache)
    line_meta = _lookup_line_meta(index, linha)
    if not line_meta:
        return None

    line_value = line_meta["value"]
    itineraries = cache.get("itineraries", {})
    cached = itineraries.get(line_value)
    ts_now = time.time()

    if cached and (ts_now - cached.get("ts", 0)) < ITINERARY_TTL_SEC:
        data = cached["data"]
        source = "cache"
    else:
        try:
            resp = requests.get(
                URBES_ITINERARIO_URL,
                params={"linha": line_value},
                timeout=10,
                headers={"User-Agent": USER_AGENT, "X-Requested-With": "XMLHttpRequest"},
            )
            if resp.status_code != 200:
                return None
            data = _parse_itinerary_html(resp.text)
            itineraries[line_value] = {"ts": ts_now, "nome": line_meta["nome"], "data": data}
            cache["itineraries"] = itineraries
            _save_cache(cache)
            source = "urbes_live"
            print(f"[Urbes] Itinerário/plataforma da linha {line_meta['codigo']} sincronizado e cacheado por 7d.", flush=True)
        except Exception as e:
            print(f"[Urbes] Erro ao buscar itinerário da linha {line_value}: {e}", flush=True)
            if cached:
                data = cached["data"]
                source = "cache_stale"
            else:
                return None

    return {
        "fonte": f"urbes ({source})",
        "linha": line_meta["codigo"],
        "nome_linha": line_meta["nome"],
        **data,
    }


def warmup_urbes_index() -> int:
    """Pré-carrega o índice de linhas da Urbes em memória/disco no startup (evita cold-start no 1º pedido)."""
    cache = _load_cache()
    index = _fetch_lines_index(cache)
    return len(index)


def clear_urbes_cache() -> None:
    global _cache_mem
    with _cache_lock:
        _cache_mem = None
        try:
            if os.path.exists(CACHE_PATH):
                os.remove(CACHE_PATH)
        except Exception:
            pass
