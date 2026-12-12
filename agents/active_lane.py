"""Lane ativa: ações de ferramenta tipadas, validadas e executadas no netns.

A autoridade de validação é o wrapper root (/usr/local/sbin/vulnlab-run), que
reconstrói o argv a partir do perfil — o app nunca passa flags cruas. Aqui ficam
o preview, a validação de escopo e a coleta de evidência.
"""
from __future__ import annotations

import ipaddress
import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .scope_rules import ScopeRules

PROJECT_ROOT = Path(__file__).resolve().parent.parent
JOBS_DIR = Path("/var/lib/vulnlab/jobs")
EVIDENCE_ROOT = PROJECT_ROOT / "data" / "active_evidence"
RAW_TARGETS_FILE = Path("/etc/vulnlab/raw_targets.txt")
WRAPPER = "/usr/local/sbin/vulnlab-run"
PROXY_URL = "http://10.200.0.1:3128"

PORTS_RE = re.compile(r"^[0-9,\-]{1,80}$")
SLUG_RE = re.compile(r"[^a-z0-9._-]+")

PROFILES = {
    "nmap_tcp": {
        "description": "nmap connect scan (-sT) contra IP dedicado autorizado",
        "raw": True,
        "options": ("ports", "rate"),
    },
    "curl_get": {
        "description": "GET HTTPS via proxy de allowlist, headers + corpo",
        "raw": False,
        "options": (),
    },
    "nuclei_web": {
        "description": "nuclei (exposures/misconfig/cves) via proxy de allowlist",
        "raw": False,
        "options": (),
    },
}


def load_raw_targets(path: Path | str = RAW_TARGETS_FILE) -> set[str]:
    file = Path(path)
    if not file.is_file():
        return set()
    ips = set()
    for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            ips.add(str(ipaddress.ip_address(line)))
        except ValueError:
            continue
    return ips


def _slug(value: str) -> str:
    return SLUG_RE.sub("_", value.lower())[:80].strip("_") or "target"


def validate_action(action: dict, rules: ScopeRules, raw_targets: set[str]) -> dict:
    if not isinstance(action, dict):
        raise ValueError("ação inválida")
    action_id = str(action.get("id") or "").strip()
    if not re.fullmatch(r"a[0-9]{1,2}", action_id):
        raise ValueError("id inválido")
    profile = str(action.get("profile") or "").strip().lower()
    if profile not in PROFILES:
        raise ValueError(f"perfil não permitido: {profile or '(vazio)'}")
    target = str(action.get("target") or "").strip()
    if not target or len(target) > 2048:
        raise ValueError(f"{action_id}: alvo ausente")

    options = {}
    if PROFILES[profile]["raw"]:
        try:
            ip = ipaddress.ip_address(target)
        except ValueError:
            raise ValueError(f"{action_id}: lane raw exige IP literal") from None
        if ip.version != 4:
            raise ValueError(f"{action_id}: apenas IPv4 na lane raw")
        if str(ip) not in raw_targets:
            raise ValueError(f"{action_id}: IP não autorizado na lane raw")
        opts = action.get("options") or {}
        if not isinstance(opts, dict):
            raise ValueError(f"{action_id}: options inválido")
        ports = str(action.get("ports") or opts.get("ports") or "1-10000")
        if not PORTS_RE.match(ports):
            raise ValueError(f"{action_id}: lista de portas inválida")
        try:
            rate = int(action.get("rate") or opts.get("rate") or 500)
        except (TypeError, ValueError):
            raise ValueError(f"{action_id}: rate inválido") from None
        if not 1 <= rate <= 5000:
            raise ValueError(f"{action_id}: rate deve ficar entre 1 e 5000")
        try:
            host_timeout = int(action.get("host_timeout") or opts.get("host_timeout") or 300)
        except (TypeError, ValueError):
            raise ValueError(f"{action_id}: host_timeout inválido") from None
        if not 10 <= host_timeout <= 1800:
            raise ValueError(f"{action_id}: host_timeout deve ficar entre 10 e 1800")
        target = str(ip)
        options = {"ports": ports, "rate": rate, "host_timeout": host_timeout}
    else:
        parsed = urlsplit(target)
        if parsed.fragment:
            raise ValueError(f"{action_id}: fragmento não é enviado")
        allowed, reason = rules.is_allowed(target)
        if not allowed:
            raise ValueError(f"{action_id}: {reason}")

    return {
        "id": action_id,
        "profile": profile,
        "target": target,
        "options": options,
        "reason": str(action.get("reason") or "")[:200],
        "approval": "pending",
    }


def preview_argv(action: dict) -> list[str]:
    profile, target = action["profile"], action["target"]
    if profile == "nmap_tcp":
        options = action.get("options") or {}
        return ["nmap", "-sT", "-Pn", "-n", "-T3", "--max-rate",
                str(options.get("rate", 500)), "--max-retries", "2",
                "--host-timeout", f"{options.get('host_timeout', 300)}s",
                "-p", options.get("ports", "1-10000"), target]
    if profile == "curl_get":
        return ["curl", "-sS", "-L", "--max-redirs", "3", "--max-time", "30",
                "-D", "-", "-o", "-", "--proxy", PROXY_URL, target]
    if profile == "nuclei_web":
        return ["nuclei", "-u", target, "-silent", "-rl", "20", "-timeout", "10",
                "-duc", "-nc", "-severity", "medium,high,critical",
                "-proxy", PROXY_URL,
                "-H", "User-Agent: VulnLab-Research/1.0 (bugcrowd:seu-usuario)",
                "-t", "/opt/nuclei-templates/http/exposures/",
                "-t", "/opt/nuclei-templates/http/misconfiguration/",
                "-t", "/opt/nuclei-templates/http/cves/"]
    raise ValueError("perfil desconhecido")


def build_job(action: dict, timeout: int = 900) -> dict:
    return {
        "profile": action["profile"],
        "target": action["target"],
        "options": action.get("options") or {},
        "timeout": int(timeout),
    }


def run_job(job: dict, *, job_dir: Path | str = JOBS_DIR, wrapper: str = WRAPPER,
            use_sudo: bool = True, runner=subprocess.run) -> dict:
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = job_dir / f"job-{stamp}-{_slug(job['profile'])}-{_slug(job['target'])}.json"
    path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    path.chmod(0o600)

    argv = (["sudo", "-n"] if use_sudo else []) + [wrapper, "--job", str(path)]
    proc = runner(argv, capture_output=True, text=True, timeout=job["timeout"] + 120)
    if proc.returncode != 0:
        raise RuntimeError(f"wrapper falhou ({proc.returncode}): {(proc.stderr or proc.stdout)[:300]}")
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError(f"wrapper devolveu saída inválida: {proc.stdout[:200]}") from None
    result["job_path"] = str(path)
    return result


def collect_evidence(action: dict, result: dict, *, root: Path | str = EVIDENCE_ROOT) -> dict:
    root = Path(root)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = root / f"{stamp}-{action['profile']}-{_slug(action['target'])}"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    (folder / "job.json").write_text(
        json.dumps({"action": action, "job": build_job(action)}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    def _read(key: str, name: str) -> str:
        source = Path(result.get(key) or "")
        if source.is_file():
            data = source.read_text(encoding="utf-8", errors="replace")
            (folder / name).write_text(data, encoding="utf-8")
            return data
        return ""

    stdout = _read("out", "stdout.txt")
    stderr = _read("err", "stderr.txt")
    meta = {
        "profile": action["profile"],
        "target": action["target"],
        "options": action.get("options") or {},
        "exit": result.get("exit"),
        "ok": result.get("ok"),
        "cmd": result.get("cmd"),
        "finished_at": stamp,
        "stdout_bytes": len(stdout),
        "stderr_bytes": len(stderr),
        "evidence_dir": str(folder),
    }
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    return {"meta": meta, "stdout": stdout, "stderr": stderr, "dir": str(folder)}


def run_action(action: dict, rules: ScopeRules, raw_targets: set[str], *,
               timeout: int = 900, use_sudo: bool = True, runner=subprocess.run) -> dict:
    normalized = validate_action(action, rules, raw_targets)
    started = time.time()
    result = run_job(build_job(normalized, timeout), use_sudo=use_sudo, runner=runner)
    evidence = collect_evidence(normalized, result)
    evidence["meta"]["elapsed_s"] = round(time.time() - started, 1)
    return evidence
