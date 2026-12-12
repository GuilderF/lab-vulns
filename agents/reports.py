"""Gerador de relatórios de vulnerabilidade em Markdown.

Cada achado vira um arquivo em reports/ chamado
YYYYMMDD_HHMMSS_<asset>_<severity>.md. As evidências (saídas de comandos,
requests/responses, screenshots) ficam em reports/attachments/ e são
referenciadas no relatório por link relativo (attachments/<arquivo>).
"""
import json
import re
import threading
from datetime import datetime

from werkzeug.utils import secure_filename

from config import BASE_DIR

REPORTS_DIR = BASE_DIR / "reports"
ATTACH_DIR = REPORTS_DIR / "attachments"
SEVERITIES = ("Critical", "High", "Medium", "Low")
_SEV_ALIASES = {
    "critical": "Critical", "critica": "Critical", "crítica": "Critical",
    "high": "High", "alta": "High",
    "medium": "Medium", "moderate": "Medium", "media": "Medium", "média": "Medium",
    "low": "Low", "baixa": "Low", "info": "Low", "informational": "Low", "informativa": "Low",
}
_HEADER_RE = re.compile(r"^\*\*(Data|Asset|Weakness|Severity):\*\*\s*(.*)$")
_ATTACH_LINK_RE = re.compile(r"\]\(attachments/([^)\s]+)\)")
_lock = threading.Lock()


def ensure_dirs():
    ATTACH_DIR.mkdir(parents=True, exist_ok=True)


def safe_name(text, default="unknown", maxlen=60):
    """Trecho seguro para nome de arquivo: só letras, dígitos, ponto e hífen."""
    s = re.sub(r"[^A-Za-z0-9.-]+", "_", str(text or "")).strip("._-")
    return s[:maxlen].rstrip("._-") or default


def normalize_severity(value):
    """Devolve Critical/High/Medium/Low ou None se não reconhecer."""
    return _SEV_ALIASES.get(str(value or "").strip().lower())


def normalize_weakness(value, name=""):
    """Formata como 'CWE-XXX - nome'. Aceita '89', 'CWE-89', 'CWE-89: SQL Injection'..."""
    text = " ".join(str(value or "").split())
    m = re.match(r"^(?:CWE)?[\s-]*(\d+)\s*(?:[-:–—]\s*)?(.*)$", text, re.I)
    if m:
        label = (m.group(2) or name or "").strip()
        return f"CWE-{m.group(1)} - {label}" if label else f"CWE-{m.group(1)}"
    return text or (name or "CWE-NA - Não classificado")


def _unique(directory, stem, ext):
    path = directory / f"{stem}{ext}"
    n = 2
    while path.exists():
        path = directory / f"{stem}_{n}{ext}"
        n += 1
    return path


def _one_line(text):
    return " ".join(str(text or "").split())


# ---------- evidências ----------
def save_attachment(content, hint="evidence", ext=".txt", when=None):
    """Salva bytes/texto em reports/attachments e devolve o nome do arquivo."""
    ensure_dirs()
    when = when or datetime.now()
    ext = ext if ext.startswith(".") else f".{ext}"
    data = content.encode("utf-8") if isinstance(content, str) else content
    with _lock:
        path = _unique(ATTACH_DIR, f"{when:%Y%m%d_%H%M%S}_{safe_name(hint, 'evidence')}", ext)
        path.write_bytes(data)
    return path.name


def save_upload(storage, when=None):
    """Salva um arquivo enviado (werkzeug FileStorage) mantendo o nome original."""
    ensure_dirs()
    when = when or datetime.now()
    original = secure_filename(storage.filename or "") or "upload.bin"
    stem, dot, ext = original.rpartition(".")
    if not dot:
        stem, ext = original, "bin"
    with _lock:
        path = _unique(ATTACH_DIR, f"{when:%Y%m%d_%H%M%S}_{safe_name(stem, 'upload')}",
                       f".{safe_name(ext, 'bin', 10)}")
        storage.save(path)
    return path.name


# ---------- relatórios ----------
def build_markdown(title, asset, weakness, severity, description, impact,
                   attachments=(), when=None):
    when = when or datetime.now()
    lines = [
        f"# {_one_line(title) or 'Vulnerabilidade sem título'}",
        f"**Data:** {when:%Y-%m-%d %H:%M}",
        f"**Asset:** {_one_line(asset) or 'unknown'}",
        f"**Weakness:** {_one_line(weakness)}",
        f"**Severity:** {severity}",
        "",
        "## Description",
        str(description or "").strip() or "Sem descrição.",
        "",
        "## Impact",
        str(impact or "").strip() or "Não avaliado.",
        "",
        "## Attachments",
    ]
    if attachments:
        lines += [f"- [{a}](attachments/{a})" for a in attachments]
    else:
        lines.append("- Nenhum")
    return "\n".join(lines) + "\n"


def save_report(title, asset, weakness, severity, description, impact,
                attachments=(), when=None):
    """Grava o relatório e devolve o nome do arquivo .md."""
    sev = normalize_severity(severity)
    if not sev:
        raise ValueError(f"Severity inválida: {severity!r} (use {', '.join(SEVERITIES)})")
    ensure_dirs()
    when = when or datetime.now()
    attachments = [a for a in attachments if a and (ATTACH_DIR / a).is_file()]
    body = build_markdown(title, asset, normalize_weakness(weakness), sev,
                          description, impact, attachments, when)
    with _lock:
        path = _unique(REPORTS_DIR, f"{when:%Y%m%d_%H%M%S}_{safe_name(asset)}_{sev}", ".md")
        path.write_text(body, encoding="utf-8")
    return path.name


def read_report(path):
    info = {"filename": path.name, "title": path.stem, "size": path.stat().st_size,
            "date": "", "asset": "", "weakness": "", "severity": "", "attachments": []}
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        if line.startswith("# ") and info["title"] == path.stem:
            info["title"] = line[2:].strip()
        m = _HEADER_RE.match(line)
        if m:
            info[{"Data": "date"}.get(m.group(1), m.group(1).lower())] = m.group(2).strip()
    info["attachments"] = [a for a in _ATTACH_LINK_RE.findall(text)
                           if (ATTACH_DIR / a).is_file()]
    return info


def list_reports():
    ensure_dirs()
    files = sorted(REPORTS_DIR.glob("*.md"), key=lambda p: p.name, reverse=True)
    return [read_report(p) for p in files]


# ---------- achados vindos dos modelos ----------
FINDINGS_PROMPT = (
    "Com base em todo o contexto, liste as vulnerabilidades CONFIRMADAS ou fortemente indicadas "
    "pelas evidências. Responda SOMENTE com JSON válido, sem texto fora dele, no formato:\n"
    '{"findings": [{"title": "...", "asset": "host, IP ou URL afetado", '
    '"weakness": "CWE-XXX - nome", "severity": "Critical|High|Medium|Low", '
    '"description": "descrição técnica com passos de reprodução", "impact": "impacto", '
    '"evidence": ["nomes de arquivos de evidência relevantes"]}]}\n'
    'Se não houver achados, responda {"findings": []}.'
)


def parse_findings(text):
    """Extrai a lista de achados do texto do modelo (tolera ```json e texto extra)."""
    text = str(text or "")
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    candidates = [fence.group(1)] if fence else []
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start, end = text.find(open_c), text.rfind(close_c)
        if start != -1 and end > start:
            candidates.append(text[start:end + 1])
    for raw in candidates:
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        items = data.get("findings", []) if isinstance(data, dict) else data
        if isinstance(items, list):
            return [i for i in items if isinstance(i, dict) and i.get("title")]
    return None  # não veio JSON utilizável
