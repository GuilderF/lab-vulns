"""CLI da lane ativa: valida, mostra o preview, pede confirmação e executa.

Uso:
    .venv/bin/python scripts/active_run.py --profile nmap_tcp \
        --target <ip-do-alvo-autorizado> --ports 1-10000 --rate 300 --yes

    .venv/bin/python scripts/active_run.py --profile curl_get \
        --target https://falcon-...e.exemplo.com/ --yes
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.active_lane import (PROFILES, load_raw_targets, preview_argv,
                                run_action, validate_action)
from agents.scope_rules import load_scope_rules


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=sorted(PROFILES))
    parser.add_argument("--target")
    parser.add_argument("--ports", default="1-10000")
    parser.add_argument("--rate", default="300")
    parser.add_argument("--host-timeout", default="300")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    if args.list:
        for name, meta in PROFILES.items():
            print(f"{name:12s} {meta['description']}")
        return 0
    if not args.profile or not args.target:
        parser.error("--profile e --target são obrigatórios")

    action = {"id": "a1", "profile": args.profile, "target": args.target,
              "ports": args.ports, "rate": args.rate, "host_timeout": args.host_timeout}
    rules = load_scope_rules()
    raw = load_raw_targets()
    try:
        normalized = validate_action(action, rules, raw)
    except ValueError as exc:
        print(f"REJEITADO: {exc}", file=sys.stderr)
        return 2

    print("AÇÃO VALIDADA")
    print(f"  perfil .... {normalized['profile']}")
    print(f"  alvo ...... {normalized['target']}")
    print(f"  opções .... {normalized['options']}")
    print(f"  comando ... {' '.join(preview_argv(normalized))}")

    if args.dry_run:
        return 0
    if not args.yes:
        answer = input("Executar no netns vulnlab-egress? [digite 'sim'] ").strip().lower()
        if answer != "sim":
            print("cancelado")
            return 1

    evidence = run_action(normalized, rules, raw, timeout=args.timeout)
    meta = evidence["meta"]
    print("\nRESULTADO")
    print(f"  exit ......... {meta['exit']}")
    print(f"  elapsed ...... {meta['elapsed_s']}s")
    print(f"  stdout ....... {meta['stdout_bytes']} bytes")
    print(f"  stderr ....... {meta['stderr_bytes']} bytes")
    print(f"  evidência .... {meta['evidence_dir']}")
    if evidence["stdout"]:
        print("\n--- stdout (primeiras 60 linhas) ---")
        print("\n".join(evidence["stdout"].splitlines()[:60]))
    if evidence["stderr"]:
        print("\n--- stderr (primeiras 20 linhas) ---")
        print("\n".join(evidence["stderr"].splitlines()[:20]))
    return 0 if meta["exit"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
