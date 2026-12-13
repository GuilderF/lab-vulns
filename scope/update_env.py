"""Atualiza .env do VulnLab: auth do painel + engajamento de exemplo fictício.

Uso:
    VULNLAB_DASH_PASSWORD='...' .venv/bin/python scope/update_env.py

A senha vem da variável de ambiente e nunca é gravada neste arquivo. Sem a
variável, a senha já presente no .env é preservada.
Faz backup .env.bak-<timestamp> antes de gravar.
"""
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"

SET = {
    "DASHBOARD_USER": "seu-usuario",
    "ENGAGEMENT_NAME": "Programa de bug bounty autorizado (exemplo fictício)",
    "ENGAGEMENT_TYPE": "bug_bounty",
    "MODEL_PRESET": "general",
    "PASSIVE_COLLECTOR_ENABLED": "true",
    "PASSIVE_MAX_ACTIONS": "12",
    "PASSIVE_MIN_INTERVAL": "1.0",
    "PASSIVE_TIMEOUT": "15",
    "PASSIVE_FOLLOW_REDIRECTS": "true",
    "PASSIVE_UA": "VulnLab-Research/1.0 (bugcrowd:seu-usuario)",
    "EXECUTOR_ALLOW_COMMANDS": "false",
    "LAB_ALLOWED_TARGETS": "127.0.0.1/32,192.168.0.0/24",
    "LAB_ALLOWED_DOMAINS": ",".join([
        "exemplo.com", "app.exemplo.com", "console.exemplo.com", "api.exemplo.com",
        "host-de-exemplo.e.exemplo.com",
        "github.com", "codeload.github.com", "raw.githubusercontent.com",
        "crt.sh", "otx.alienvault.com", "api.shodan.io", "virustotal.com",
    ]),
}
REMOVE = ("TARGET_SOFTWARE", "TARGET_VERSION", "AUTO_CYCLE_INTERVAL_MIN")


def main() -> int:
    if not ENV.is_file():
        print("sem .env", file=sys.stderr)
        return 1
    password = os.getenv("VULNLAB_DASH_PASSWORD", "").strip()
    settings = dict(SET)
    if password:
        settings["DASHBOARD_PASSWORD"] = password

    lines = ENV.read_text(encoding="utf-8").splitlines()
    seen = set()
    out = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            out.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in REMOVE:
            continue
        if key in settings:
            if key in seen:
                continue
            out.append(f"{key}={settings[key]}")
            seen.add(key)
            continue
        out.append(line)
    missing = [key for key in settings if key not in seen]
    if missing:
        out.extend(["", "# --- hardening programa-autorizado (adicionado automaticamente) ---"])
        out.extend(f"{key}={settings[key]}" for key in missing)

    backup = ENV.with_name(f".env.bak-{time.strftime('%Y%m%d_%H%M%S')}")
    shutil.copy2(ENV, backup)
    ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"ok; backup={backup.name}; chaves={len(settings)}; removidas={len(REMOVE)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
