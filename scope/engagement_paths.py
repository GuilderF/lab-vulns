"""Imprime os caminhos do engajamento ativo (5 linhas) para scripts shell."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import engagements


def main() -> int:
    print(engagements.active_code())
    print(engagements.snapshot_path())
    print(engagements.manual_hosts_path())
    print(engagements.raw_hosts_path())
    print(engagements.evidence_root())
    return 0


if __name__ == "__main__":
    sys.exit(main())
