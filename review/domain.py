"""Regras puras do painel de revisão de documentos. Nenhuma ferramenta externa."""
from __future__ import annotations

import hashlib
import json
import os
import re
from urllib.parse import urlsplit

ROLES = {"reviewer": "Revisor", "auditor2_shadow": "Auditor independente",
         "consolidator": "Consolidador"}
MODES = {"guided_review": tuple(ROLES), "review_pipeline": tuple(ROLES),
         "reviewer": ("reviewer",), "auditor2_shadow": ("auditor2_shadow",),
         "conditional": tuple(ROLES)[:2], "diagnostic": tuple(ROLES)}
DEFAULTS = {"reviewer": ("anthropic", "claude-opus-5"),
            "auditor2_shadow": ("refuseless", "minimax-m3.1-flash"),
            "consolidator": ("anthropic", "claude-sonnet-4-6")}
PROVIDERS = ("anthropic", "custom", "muse", "refuseless", "local")
DECISIONS = {"arquivar": "Arquivar", "reportar": "Preparar relatório manual",
             "evidencia_insuficiente": "Evidência insuficiente"}
TERMINAL = {"error", "simulated", "done", "cancelled", "checked", "expired"}


class Problem(Exception):
    def __init__(self, message, code="invalid", status=400):
        super().__init__(message)
        self.code, self.status = code, status


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(value).hexdigest()


def field(value, limit, label="Campo"):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Problem(f"{label} deve conter de 1 a {limit} caracteres.")
    return value.strip()


def validate_models(raw):
    if not isinstance(raw, dict) or set(raw) != set(ROLES):
        raise Problem("Defina apenas os três papéis documentais.")
    result = {}
    for role, spec in raw.items():
        if not isinstance(spec, dict) or set(spec) != {"provider", "model"}:
            raise Problem("O perfil aceita somente provedor e modelo.")
        model = field(spec["model"], 128, "Modelo")
        if spec["provider"] not in PROVIDERS or not re.fullmatch(r"[\w./:-]+", model):
            raise Problem("Provedor ou modelo desconhecido.")
        if spec["provider"] == "local" and not re.fullmatch(r"[\w][\w./:-]*", model):
            raise Problem("Informe o nome do modelo instalado no servidor local.")
        result[role] = dict(model=model, provider=spec["provider"])
    return result


def initial_models():
    data = {}
    for key, (provider, model) in DEFAULTS.items():
        prefix = "AGENT_" + key.upper()
        data[key] = {"provider": os.getenv(prefix + "_PROVIDER", provider).strip().lower(),
                     "model": os.getenv(prefix + "_MODEL", model).strip()}
    return validate_models(data)


def local_only():
    value = os.getenv("REVIEW_LOCAL_ONLY", "0").strip().lower()
    if value not in {"0", "false", "no", "1", "true", "yes"}:
        raise Problem("Valor de REVIEW_LOCAL_ONLY inválido. Use 0 ou 1.", "configuration", 409)
    return value in {"1", "true", "yes"}


def local_url():
    port = os.getenv("REVIEW_LOCAL_PORT", "11434").strip()
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1024 <= int(port) <= 65535:
        raise Problem("Defina REVIEW_LOCAL_PORT entre 1024 e 65535.", "configuration", 409)
    return f"http://127.0.0.1:{int(port)}/v1/chat/completions"


def destination(provider):
    if provider not in PROVIDERS:
        raise Problem("Provedor inválido.")
    if provider == "local":
        return local_url(), None
    if local_only():
        raise Problem("O painel aceita somente modelos locais. Selecione um perfil local.",
                      "local_only", 409)
    base = ("https://api.anthropic.com/v1" if provider == "anthropic"
            else os.getenv(provider.upper() + "_BASE_URL", "").strip().rstrip("/"))
    try:
        url = urlsplit(base)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.password is not None or url.fragment or url.query or url.port not in (None, 443)
                or not re.fullmatch(r"[a-zA-Z0-9.-]+", url.hostname)
                or not re.fullmatch(r"[/a-zA-Z0-9_.-]*", url.path)):
            raise ValueError()
    except ValueError:
        raise Problem(f"Configure uma URL HTTPS válida no servidor para {provider}.",
                      "configuration", 409) from None
    key = os.getenv(provider.upper() + "_API_KEY", "").strip()
    if not key:
        raise Problem(f"Falta a credencial de {provider}. Use a demonstração ou configure o servidor.",
                      "configuration", 409)
    return base + ("/messages" if provider == "anthropic" else "/chat/completions"), key


# Camada de redução de dados. A prévia ainda exige conferência humana.
_MASKS = [
    r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|\Z)",
    r"""(?im)\b(?:authorization|set-cookie|cookie|x-api-key|api[_-]?key|access[_-]?token|token|password|senha|secret|client_secret|cpf|telefone|phone|e-?mail)\b['"]?\s*[:=][^\r\n]*""",
    r"(?i)\b(?:bearer|basic)\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_)[\w.-]{6,}",
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b",
    r"(?i)(?:[a-z]:[\\/]|(?<![\w:/])/(?:home|users|root|tmp|etc|opt|var)/)[^\s]+",
    r"(?i)https?://[^\s/]+:[^/\s]+@[^\s]+",
]


def clean(text):
    for pattern in _MASKS:
        text = re.sub(pattern, "[removido]", text)
    return text.replace("\x00", "")


def validate_claims(value, docs):
    """Vincula cada citação ao excerto autorizado, e não ao arquivo completo."""
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        raise Problem("O provedor não devolveu JSON válido.", "invalid", 502) from None
    claims = data.get("claims") if isinstance(data, dict) else None
    if not isinstance(claims, list) or not 1 <= len(claims) <= 30:
        raise Problem("O parecer não contém afirmações válidas.", "invalid", 502)
    result = []
    for row in claims:
        if not isinstance(row, dict) or row.get("status") not in (
                "sustentada", "contradita", "inconclusiva"):
            raise Problem("Classificação de evidência inválida.", "invalid", 502)
        claim = clean(field(row.get("claim"), 1200, "Afirmação"))
        doc = row.get("doc")
        quote = row.get("quote", "")
        first, last = row.get("start"), row.get("end")
        if not isinstance(quote, str) or len(quote) > 1200 or not isinstance(doc, str):
            raise Problem("Citação inválida.", "invalid", 502)
        lines = docs.get(doc, "").splitlines()
        valid = (type(first) is int and type(last) is int and 1 <= first <= last <= len(lines)
                 and bool(quote.strip()) and "[removido]" not in quote
                 and quote in "\n".join(lines[first - 1:last]))
        # Uma citação parcial pode inverter o sentido (por exemplo, omitir um "não").
        # Só uma transcrição integral dispensa a segunda leitura no modo condicional.
        passage = "\n".join(lines[first - 1:last]).strip() if valid else ""
        exact = valid and len(passage) >= 12 and passage == quote.strip() == claim
        result.append({"claim": claim, "model_status": row["status"],
                       "status": row["status"] if exact else "inconclusiva",
                       "support": "literal" if exact else "review" if valid else "missing",
                       "doc": doc if valid else "", "quote": clean(quote) if valid else "",
                       "start": first if valid else None, "end": last if valid else None,
                       "verified": valid, "gap": "" if valid else "Sem citação literal verificável."})
    return result


def needs_audit(task):
    claims = task["results"]["reviewer"]
    return (any(c["status"] != "sustentada" or c.get("support") != "literal" for c in claims)
            or any(d["state"] != "incluído" for d in task["manifest"])
            or set(task["documents"]) != {c["doc"] for c in claims})


def compare_opinions(results):
    """Compara enunciados iguais. Não infere equivalência entre paráfrases."""
    reviewer, auditor = (results.get(role, []) for role in ("reviewer", "auditor2_shadow"))
    if not reviewer or not auditor:
        return None
    def by_text(rows):
        groups = {}
        for item in rows:
            stance = item.get("model_status", item["status"]) if item["verified"] else "inconclusiva"
            groups.setdefault(" ".join(item["claim"].split()), set()).add(stance)
        return groups
    a, b = by_text(reviewer), by_text(auditor)
    common = a.keys() & b.keys()
    conflict = sorted(k for k in common if len(a[k] | b[k]) > 1)
    return dict(divergences=conflict, unmatched=len(a.keys() ^ b.keys()),
                corroborated=sum(a[k] == b[k] == {"sustentada"} for k in common))
