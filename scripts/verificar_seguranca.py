#!/usr/bin/env python3
"""Auditor de segurança para impedir vazamento de chaves e dados privados no Git.

Uso:
  - Automático via hook `.git/hooks/pre-commit` (verifica arquivos staged: `--staged`)
  - Manual no projeto inteiro rastreado: `.venv/bin/python scripts/verificar_seguranca.py`
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ARQUIVOS_PROIBIDOS = [
    re.compile(r"(^|/)\.env($|\.(?!example$).+)", re.IGNORECASE),
    re.compile(r"\.(db|db-wal|db-shm|db-journal|sqlite|sqlite3|pem|key|p12|pfx|jks)$", re.IGNORECASE),
    re.compile(r"(firebase-adminsdk|service-?account|credentials).*\.json$", re.IGNORECASE),
    re.compile(r"^(referencias|backups|credenciais|secrets|dados/fotos_produtos)/", re.IGNORECASE),
]

PADROES_SEGREDOS: list[tuple[str, re.Pattern[str]]] = [
    ("Chave API Google/Gemini (AIza...)", re.compile(r"AIza[0-9A-Za-z\-_]{30,}")),
    ("Chave Secreta Supabase (sb_secret_...)", re.compile(r"sb_secret_[0-9A-Za-z\-_]{10,}")),
    ("Chave Publicável Supabase (sb_publishable_...)", re.compile(r"sb_publishable_[0-9A-Za-z\-_]{10,}")),
    ("Token JWT (service_role/anon)", re.compile(r"eyJ[A-Za-z0-9\-_]{20,}\.[A-Za-z0-9\-_]{20,}\.[A-Za-z0-9\-_]{20,}")),
    ("Chave Privada PEM", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Token GitHub", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("Chave secreta sk-...", re.compile(r"\bsk-[A-Za-z0-9]{20,}")),
    ("URL específica de projeto Supabase", re.compile(r"https://[a-z0-9]{15,}\.supabase\.co")),
    ("IP de rede local privada", re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b")),
]

EXTENSOES_BINARIAS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".pdf", ".woff", ".woff2"}
ARQUIVOS_IGNORAR_CONTEUDO = {"scripts/verificar_seguranca.py"}


def listar_arquivos(apenas_staged: bool) -> list[str]:
    if apenas_staged:
        cmd = ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"]
    else:
        cmd = ["git", "ls-files"]
    out = subprocess.check_output(cmd, text=True)
    return [linha.strip() for linha in out.splitlines() if linha.strip()]


def ler_conteudo(caminho: str, apenas_staged: bool) -> str:
    if apenas_staged:
        return subprocess.check_output(["git", "show", f":{caminho}"], text=True, errors="ignore")
    return Path(caminho).read_text(encoding="utf-8", errors="ignore")


def main() -> int:
    apenas_staged = "--staged" in sys.argv
    arquivos = listar_arquivos(apenas_staged)
    alertas: list[str] = []

    for arq in arquivos:
        for rx in ARQUIVOS_PROIBIDOS:
            if rx.search(arq):
                alertas.append(f"[ARQUIVO PROIBIDO] {arq}")
                break

        if arq in ARQUIVOS_IGNORAR_CONTEUDO or Path(arq).suffix.lower() in EXTENSOES_BINARIAS:
            continue

        try:
            texto = ler_conteudo(arq, apenas_staged)
        except Exception:
            continue

        for rotulo, rx in PADROES_SEGREDOS:
            if rx.search(texto):
                alertas.append(f"[POSSÍVEL SEGREDO] {arq} -> {rotulo}")

    if alertas:
        print("\n=== BLOQUEIO DE SEGURANÇA (Panificadora São Pedro) ===", file=sys.stderr)
        for a in alertas:
            print(f"  ✗ {a}", file=sys.stderr)
        print("Corrija ou remova os arquivos/segredos acima antes de commitar.\n", file=sys.stderr)
        return 1

    print(f"[Segurança OK] {len(arquivos)} arquivo(s) verificado(s), nenhum segredo ou dado sensível encontrado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
