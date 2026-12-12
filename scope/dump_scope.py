"""Imprime os hosts autorizados (um por linha) para as allowlists root-owned.

Uso: scope/dump_scope.py [--code programa-autorizado]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.scope_rules import load_scope_rules


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", default=None)
    args = parser.parse_args()
    rules = load_scope_rules(code=args.code)
    for host in rules.hosts():
        print(host)
    return 0


if __name__ == "__main__":
    sys.exit(main())
