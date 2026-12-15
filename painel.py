"""Ponto de entrada local do painel, sem carregar agentes operacionais."""
import argparse
import os
from pathlib import Path
import secrets
import tempfile

from review.web import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Sessão isolada, fictícia e sem provedores.")
    parser.add_argument("--port", type=int, default=5050)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if args.demo:
        tmp = tempfile.TemporaryDirectory(prefix="labvulns-")
        root = Path(tmp.name)
        username, password = "demo", secrets.token_hex(5)
        print("Demonstração local. Usuário demo. Senha temporária", password, flush=True)
    else:
        from dotenv import load_dotenv
        load_dotenv(root / ".env")
        username = os.getenv("DASHBOARD_USER", "admin").strip()
        password = os.getenv("DASHBOARD_PASSWORD", "").strip()
        if not username or not password:
            parser.error("Configure DASHBOARD_USER e DASHBOARD_PASSWORD ou use --demo.")
    app = create_app(root, username, password, demo_only=args.demo)
    app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
