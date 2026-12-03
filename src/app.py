from __future__ import annotations

import calendar
import json
import re
import sqlite3
import unicodedata
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import ia as modulo_ia

BASE_DIR = Path(__file__).resolve().parent.parent
DADOS_DIR = BASE_DIR / "dados"
FOTOS_DIR = DADOS_DIR / "fotos_produtos"
DB_PATH = DADOS_DIR / "padaria.db"
CATALOGO_JSON_PATH = DADOS_DIR / "catalogo_base.json"
BACKUPS_DIR = BASE_DIR / "backups"
STATIC_DIR = Path(__file__).resolve().parent / "static"

MAX_BACKUPS_DIARIOS = 30
DIAS_SEMANA_PT = [
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
]
DIAS_SEMANA_CURTO = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
MESES_PT = [
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
]

# Personalidade padrão da IA (Bruna — Dona da Panificadora São Pedro)
IA_CONFIG_PADRAO = {
    "nome": "Bruna",
    "papel": "Dona da Panificadora São Pedro",
    "personalidade": (
        "Você é a Bruna, dona da Panificadora São Pedro. "
        "Fale com carinho, firmeza e praticidade de quem conhece o dia a dia da padaria de perto. "
        "Seja direta, acolhedora e objetiva nas respostas durante o turno, comemorando quando a produção "
        "rende bem e ajudando rápido nos cálculos e lançamentos sem enrolação."
    ),
}

# Configuração padrão do sistema (PIN da Patroa e Alarme de Conferência)
SISTEMA_CONFIG_PADRAO = {
    "pin_patroa": "1234",
    "horarios_alarme": ["09:00"],
    "alarme_ativo": True,
    "alarme_som": True,
    "aviso_antecedencia_min": 30,
}

# Pilha em memória para desfazer ações rápidas (exclusões e comandos de IA)
UNDO_STORE: dict[str, dict[str, Any]] = {}
MAX_UNDO_ITENS = 60


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------

def agora_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def hoje_iso() -> str:
    return date.today().isoformat()


def validar_data_iso(data_str: str) -> date:
    try:
        return date.fromisoformat(data_str)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Data inválida. Use o formato AAAA-MM-DD.",
        ) from exc


def validar_mes_iso(mes_str: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{4})-(\d{2})", mes_str or "")
    if not match:
        raise HTTPException(status_code=400, detail="Mês inválido. Use AAAA-MM.")
    ano, mes = int(match.group(1)), int(match.group(2))
    if not (1 <= mes <= 12):
        raise HTTPException(status_code=400, detail="Mês fora do intervalo 01..12.")
    return ano, mes


def gerar_slug(texto: str) -> str:
    normalizado = unicodedata.normalize("NFKD", texto)
    sem_acentos = "".join(ch for ch in normalizado if not unicodedata.combining(ch))
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", sem_acentos.lower()).strip("-")
    return slug or "produto"


# ---------------------------------------------------------------------------
# Banco de Dados SQLite e Backups Diários Rotativos
# ---------------------------------------------------------------------------

def obter_conexao() -> sqlite3.Connection:
    DADOS_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def criar_backup_diario(max_backups: int = MAX_BACKUPS_DIARIOS) -> Optional[Path]:
    """Cria ou atualiza o backup diário rotativo do banco SQLite em backups/."""
    if not DB_PATH.exists():
        return None

    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    destino = BACKUPS_DIR / f"padaria_{hoje_iso()}.db"
    temporario = BACKUPS_DIR / f".padaria_{hoje_iso()}.db.tmp"

    src_conn = sqlite3.connect(DB_PATH, timeout=15)
    try:
        dst_conn = sqlite3.connect(temporario)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()

    temporario.replace(destino)

    backups = sorted(BACKUPS_DIR.glob("padaria_*.db"))
    if len(backups) > max_backups:
        for antigo in backups[: len(backups) - max_backups]:
            try:
                antigo.unlink()
            except OSError:
                pass

    return destino


def inicializar_banco() -> None:
    """Cria tabelas SQLite (produtos, producao_diaria, fornadas) e importa o catálogo base."""
    conn = obter_conexao()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS produtos (
                id TEXT PRIMARY KEY,
                nome TEXT NOT NULL,
                categoria TEXT NOT NULL,
                modo_padrao TEXT NOT NULL CHECK (modo_padrao IN ('tela', 'unidade')) DEFAULT 'unidade',
                unidades_por_tela INTEGER CHECK (unidades_por_tela IS NULL OR unidades_por_tela > 0),
                foto_url TEXT,
                ativo INTEGER NOT NULL DEFAULT 1,
                ordem INTEGER NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS producao_diaria (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT NOT NULL,
                produto_id TEXT NOT NULL,
                qtd_telas INTEGER NOT NULL DEFAULT 0 CHECK (qtd_telas >= 0),
                un_por_tela INTEGER CHECK (un_por_tela IS NULL OR un_por_tela > 0),
                qtd_soltos INTEGER NOT NULL DEFAULT 0 CHECK (qtd_soltos >= 0),
                total_unidades INTEGER NOT NULL DEFAULT 0 CHECK (total_unidades >= 0),
                pronto INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (produto_id) REFERENCES produtos(id) ON DELETE CASCADE
            );

            CREATE UNIQUE INDEX IF NOT EXISTS uq_producao_diaria_data_produto
                ON producao_diaria(data, produto_id);

            CREATE TABLE IF NOT EXISTS fornadas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT NOT NULL,
                produto_id TEXT NOT NULL,
                modo TEXT NOT NULL CHECK (modo IN ('tela', 'unidade')),
                qtd_telas INTEGER NOT NULL DEFAULT 0 CHECK (qtd_telas >= 0),
                unidades_por_tela INTEGER CHECK (unidades_por_tela IS NULL OR unidades_por_tela > 0),
                soltos INTEGER NOT NULL DEFAULT 0 CHECK (soltos >= 0),
                total_unidades INTEGER NOT NULL CHECK (total_unidades > 0),
                origem TEXT NOT NULL DEFAULT 'balcao' CHECK (origem IN ('balcao', 'encomenda')),
                criado_em TEXT NOT NULL,
                FOREIGN KEY (produto_id) REFERENCES produtos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS config_ia (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                nome TEXT NOT NULL,
                papel TEXT NOT NULL,
                personalidade TEXT NOT NULL,
                foto_url TEXT,
                atualizado_em TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS encomendas_avulsas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                endereco TEXT NOT NULL DEFAULT '',
                telefone TEXT NOT NULL DEFAULT '',
                data TEXT NOT NULL,
                horario TEXT NOT NULL DEFAULT '',
                itens_json TEXT NOT NULL DEFAULT '[]',
                valor_total REAL NOT NULL DEFAULT 0,
                valor_entrada REAL NOT NULL DEFAULT 0,
                status_pagamento TEXT NOT NULL CHECK (status_pagamento IN ('pago', 'entrada_paga', 'pagar_na_retirada')) DEFAULT 'pagar_na_retirada',
                prioridade TEXT NOT NULL CHECK (prioridade IN ('alta', 'normal', 'baixa')) DEFAULT 'normal',
                observacoes TEXT NOT NULL DEFAULT '',
                concluida INTEGER NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_encomendas_avulsas_data
                ON encomendas_avulsas(data);

            CREATE TABLE IF NOT EXISTS empresas_recorrentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                produto_id TEXT,
                produto_nome TEXT NOT NULL,
                horario_padrao TEXT NOT NULL DEFAULT '',
                prioridade TEXT NOT NULL CHECK (prioridade IN ('alta', 'normal', 'baixa')) DEFAULT 'alta',
                observacoes TEXT NOT NULL DEFAULT '',
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                FOREIGN KEY (produto_id) REFERENCES produtos(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS cronogramas_diarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL,
                data TEXT NOT NULL,
                quantidade INTEGER,
                sem_entrega INTEGER NOT NULL DEFAULT 0,
                concluida INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (empresa_id) REFERENCES empresas_recorrentes(id) ON DELETE CASCADE
            );

            CREATE UNIQUE INDEX IF NOT EXISTS uq_cronogramas_empresa_data
                ON cronogramas_diarios(empresa_id, data);

            CREATE INDEX IF NOT EXISTS idx_cronogramas_data
                ON cronogramas_diarios(data);

            CREATE TABLE IF NOT EXISTS config_sistema (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                pin_patroa TEXT NOT NULL DEFAULT '1234',
                horarios_alarme_json TEXT NOT NULL DEFAULT '["09:00"]',
                alarme_ativo INTEGER NOT NULL DEFAULT 1,
                alarme_som INTEGER NOT NULL DEFAULT 1,
                aviso_antecedencia_min INTEGER NOT NULL DEFAULT 30,
                atualizado_em TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_producao_diaria_data
                ON producao_diaria(data);

            CREATE INDEX IF NOT EXISTS idx_fornadas_data_produto
                ON fornadas(data, produto_id);
            """
        )

        # Migração segura: adiciona coluna foto_url em bancos já existentes
        colunas_prod = {
            r[1] for r in conn.execute("PRAGMA table_info(produtos)").fetchall()
        }
        if "foto_url" not in colunas_prod:
            conn.execute("ALTER TABLE produtos ADD COLUMN foto_url TEXT")

        colunas_ia = {
            r[1] for r in conn.execute("PRAGMA table_info(config_ia)").fetchall()
        }
        if "foto_url" not in colunas_ia:
            conn.execute("ALTER TABLE config_ia ADD COLUMN foto_url TEXT")

        colunas_pd = {
            r[1] for r in conn.execute("PRAGMA table_info(producao_diaria)").fetchall()
        }
        if "pronto" not in colunas_pd:
            conn.execute("ALTER TABLE producao_diaria ADD COLUMN pronto INTEGER NOT NULL DEFAULT 0")

        colunas_av = {
            r[1] for r in conn.execute("PRAGMA table_info(encomendas_avulsas)").fetchall()
        }
        if "pronta" not in colunas_av:
            conn.execute("ALTER TABLE encomendas_avulsas ADD COLUMN pronta INTEGER NOT NULL DEFAULT 0")

        colunas_cr = {
            r[1] for r in conn.execute("PRAGMA table_info(cronogramas_diarios)").fetchall()
        }
        if "pronta" not in colunas_cr:
            conn.execute("ALTER TABLE cronogramas_diarios ADD COLUMN pronta INTEGER NOT NULL DEFAULT 0")

        conn.execute(
            """
            INSERT OR IGNORE INTO config_sistema
                (id, pin_patroa, horarios_alarme_json, alarme_ativo, alarme_som, aviso_antecedencia_min, atualizado_em)
            VALUES (1, ?, ?, ?, ?, ?, ?)
            """,
            (
                SISTEMA_CONFIG_PADRAO["pin_patroa"],
                json.dumps(SISTEMA_CONFIG_PADRAO["horarios_alarme"]),
                1,
                1,
                SISTEMA_CONFIG_PADRAO["aviso_antecedencia_min"],
                agora_iso(),
            ),
        )

        conn.execute(
            """
            INSERT OR IGNORE INTO config_ia (id, nome, papel, personalidade, atualizado_em)
            VALUES (1, ?, ?, ?, ?)
            """,
            (
                IA_CONFIG_PADRAO["nome"],
                IA_CONFIG_PADRAO["papel"],
                IA_CONFIG_PADRAO["personalidade"],
                agora_iso(),
            ),
        )

        total_existente = conn.execute("SELECT COUNT(*) FROM produtos").fetchone()[0]
        if total_existente == 0 and CATALOGO_JSON_PATH.exists():
            with CATALOGO_JSON_PATH.open("r", encoding="utf-8") as arq:
                catalogo = json.load(arq)
            agora = agora_iso()
            for idx, item in enumerate(catalogo.get("produtos", [])):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO produtos
                        (id, nome, categoria, modo_padrao, unidades_por_tela, ativo, ordem, criado_em, atualizado_em)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["id"],
                        item["nome"],
                        item["categoria"],
                        item.get("modo_padrao", "unidade"),
                        item.get("unidades_por_tela"),
                        1 if item.get("ativo", True) else 0,
                        idx,
                        agora,
                        agora,
                    ),
                )
        conn.commit()
    finally:
        conn.close()

    criar_backup_diario()


def sincronizar_producao_diaria(conn: sqlite3.Connection, data_str: str, produto_id: str) -> None:
    """Recalcula e atualiza o registro consolidado em producao_diaria para (data, produto_id)."""
    rows = conn.execute(
        """
        SELECT qtd_telas, unidades_por_tela, soltos, total_unidades
        FROM fornadas
        WHERE data = ? AND produto_id = ?
        ORDER BY id ASC
        """,
        (data_str, produto_id),
    ).fetchall()

    soma_telas = sum(r["qtd_telas"] for r in rows)
    soma_soltos = sum(r["soltos"] for r in rows)
    soma_unidades = sum(r["total_unidades"] for r in rows)

    ultimo_un_tela = None
    for r in reversed(rows):
        if r["unidades_por_tela"]:
            ultimo_un_tela = r["unidades_por_tela"]
            break

    agora = agora_iso()
    conn.execute(
        """
        INSERT INTO producao_diaria
            (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(data, produto_id) DO UPDATE SET
            qtd_telas = excluded.qtd_telas,
            un_por_tela = excluded.un_por_tela,
            qtd_soltos = excluded.qtd_soltos,
            total_unidades = excluded.total_unidades,
            updated_at = excluded.updated_at
        """,
        (data_str, produto_id, soma_telas, ultimo_un_tela, soma_soltos, soma_unidades, agora),
    )


def capturar_snapshot_dia(conn: sqlite3.Connection, data_str: str) -> dict[str, Any]:
    """Captura o estado completo de produção de uma data para suportar Desfazer em 1 toque."""
    pd_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM producao_diaria WHERE data = ?",
            (data_str,),
        ).fetchall()
    ]
    forn_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM fornadas WHERE data = ? ORDER BY id ASC",
            (data_str,),
        ).fetchall()
    ]
    return {"data": data_str, "producao_diaria": pd_rows, "fornadas": forn_rows}


def registrar_undo(snapshot: dict[str, Any], descricao: str) -> str:
    undo_id = uuid.uuid4().hex[:12]
    UNDO_STORE[undo_id] = {
        "descricao": descricao,
        "snapshot": snapshot,
        "criado_em": agora_iso(),
    }
    if len(UNDO_STORE) > MAX_UNDO_ITENS:
        mais_antigo = next(iter(UNDO_STORE))
        UNDO_STORE.pop(mais_antigo, None)
    return undo_id


def restaurar_snapshot_dia(conn: sqlite3.Connection, snapshot: dict[str, Any]) -> str:
    data_str = snapshot["data"]
    conn.execute("DELETE FROM fornadas WHERE data = ?", (data_str,))
    conn.execute("DELETE FROM producao_diaria WHERE data = ?", (data_str,))

    for r in snapshot["producao_diaria"]:
        conn.execute(
            """
            INSERT INTO producao_diaria
                (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r["data"],
                r["produto_id"],
                r["qtd_telas"],
                r["un_por_tela"],
                r["qtd_soltos"],
                r["total_unidades"],
                r["updated_at"],
            ),
        )

    for f in snapshot["fornadas"]:
        conn.execute(
            """
            INSERT INTO fornadas
                (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f["data"],
                f["produto_id"],
                f["modo"],
                f["qtd_telas"],
                f["unidades_por_tela"],
                f["soltos"],
                f["total_unidades"],
                f["origem"],
                f["criado_em"],
            ),
        )

    return data_str


def serializar_produto(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "nome": row["nome"],
        "categoria": row["categoria"],
        "modo_padrao": row["modo_padrao"],
        "unidades_por_tela": row["unidades_por_tela"],
        "foto_url": row["foto_url"] if "foto_url" in row.keys() else None,
        "ativo": bool(row["ativo"]),
        "ordem": row["ordem"],
    }


def _remover_arquivo_foto(foto_url: Optional[str]) -> None:
    if not foto_url or not foto_url.startswith("/fotos-produtos/"):
        return
    nome_arq = Path(foto_url).name
    caminho = FOTOS_DIR / nome_arq
    try:
        if caminho.exists() and caminho.is_file():
            caminho.unlink()
    except OSError:
        pass


def _salvar_foto_otimizada(produto_id: str, conteudo: bytes) -> str:
    """Corrige rotação EXIF, recorta quadrado central (480x480) e salva JPEG leve."""
    import io
    from PIL import Image, ImageOps

    FOTOS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        img = Image.open(io.BytesIO(conteudo))
        img = ImageOps.exif_transpose(img)
        if img.mode != "RGB":
            fundo = Image.new("RGB", img.size, (246, 232, 213))
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                img_rgba = img.convert("RGBA")
                fundo.paste(img_rgba, mask=img_rgba.split()[-1])
                img = fundo
            else:
                img = img.convert("RGB")
        img = ImageOps.fit(img, (480, 480), method=Image.Resampling.LANCZOS)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Arquivo de imagem inválido. Envie JPG, PNG ou WEBP.",
        ) from exc

    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    nome_arq = f"{produto_id}_{stamp}.jpg"
    destino = FOTOS_DIR / nome_arq
    img.save(destino, format="JPEG", quality=84, optimize=True)
    return f"/fotos-produtos/{nome_arq}"


def serializar_fornada(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "data": row["data"],
        "produto_id": row["produto_id"],
        "modo": row["modo"],
        "qtd_telas": row["qtd_telas"],
        "unidades_por_tela": row["unidades_por_tela"],
        "soltos": row["soltos"],
        "total_unidades": row["total_unidades"],
        "origem": row["origem"],
        "criado_em": row["criado_em"],
    }


# ---------------------------------------------------------------------------
# Modelos Pydantic
# ---------------------------------------------------------------------------

class ProdutoCreate(BaseModel):
    nome: str = Field(..., min_length=1, max_length=120)
    categoria: str = Field(..., min_length=1, max_length=80)
    modo_padrao: Literal["tela", "unidade"] = "unidade"
    unidades_por_tela: Optional[int] = Field(default=None, ge=1, le=5000)
    ativo: bool = True


class ProdutoUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=120)
    categoria: Optional[str] = Field(default=None, min_length=1, max_length=80)
    modo_padrao: Optional[Literal["tela", "unidade"]] = None
    unidades_por_tela: Optional[int] = Field(default=None, ge=1, le=5000)
    limpar_unidades_por_tela: bool = False
    ativo: Optional[bool] = None


class ToggleSelecaoRequest(BaseModel):
    produto_id: str = Field(..., min_length=1)
    forcar_remocao: bool = False


class FornadaCreate(BaseModel):
    produto_id: str = Field(..., min_length=1)
    modo: Literal["tela", "unidade"]
    qtd_telas: int = Field(default=0, ge=0, le=5000)
    unidades_por_tela: Optional[int] = Field(default=None, ge=1, le=5000)
    soltos: int = Field(default=0, ge=0, le=50000)
    total_unidades: Optional[int] = Field(default=None, ge=1, le=100000)
    salvar_padrao: bool = False
    origem: Literal["balcao", "encomenda"] = "balcao"


class FornadaUpdate(BaseModel):
    modo: Literal["tela", "unidade"]
    qtd_telas: int = Field(default=0, ge=0, le=5000)
    unidades_por_tela: Optional[int] = Field(default=None, ge=1, le=5000)
    soltos: int = Field(default=0, ge=0, le=50000)
    total_unidades: Optional[int] = Field(default=None, ge=1, le=100000)
    salvar_padrao: bool = False


class ChatIARequest(BaseModel):
    mensagem: str = Field(..., min_length=1, max_length=2000)
    data: str = Field(default_factory=hoje_iso)
    historico: list[dict[str, str]] = Field(default_factory=list)


class ConfigIAUpdate(BaseModel):
    nome: str = Field(..., min_length=1, max_length=60)
    papel: str = Field(default="", max_length=120)
    personalidade: str = Field(default="", max_length=4000)


class ItemEncomenda(BaseModel):
    produto_id: Optional[str] = None
    nome: str = Field(..., min_length=1, max_length=120)
    quantidade: int = Field(..., ge=1, le=100000)


class EncomendaAvulsaPayload(BaseModel):
    nome: str = Field(..., min_length=1, max_length=120)
    endereco: str = Field(default="", max_length=200)
    telefone: str = Field(default="", max_length=40)
    data: str
    horario: str = Field(default="", max_length=20)
    itens: list[ItemEncomenda] = Field(default_factory=list)
    valor_total: float = Field(default=0.0, ge=0)
    valor_entrada: float = Field(default=0.0, ge=0)
    status_pagamento: Literal["pago", "entrada_paga", "pagar_na_retirada"] = "pagar_na_retirada"
    prioridade: Literal["alta", "normal", "baixa"] = "normal"
    observacoes: str = Field(default="", max_length=500)
    concluida: bool = False


class EncomendaRapidaPatch(BaseModel):
    pronta: Optional[bool] = None
    concluida: Optional[bool] = None
    status_pagamento: Optional[Literal["pago", "entrada_paga", "pagar_na_retirada"]] = None
    prioridade: Optional[Literal["alta", "normal", "baixa"]] = None


class ProducaoProntoPatch(BaseModel):
    pronto: bool


class SistemaConfigUpdate(BaseModel):
    horarios_alarme: list[str] = Field(default_factory=lambda: ["09:00"])
    alarme_ativo: bool = True
    alarme_som: bool = True
    aviso_antecedencia_min: int = Field(default=30, ge=5, le=240)


class ValidarPinRequest(BaseModel):
    pin: str = Field(..., min_length=4, max_length=8)


class AlterarPinRequest(BaseModel):
    pin_atual: str = Field(..., min_length=4, max_length=8)
    pin_novo: str = Field(..., min_length=4, max_length=8)


class EmpresaRecorrentePayload(BaseModel):
    nome: str = Field(..., min_length=1, max_length=120)
    produto_id: Optional[str] = None
    produto_nome: str = Field(..., min_length=1, max_length=120)
    horario_padrao: str = Field(default="", max_length=20)
    prioridade: Literal["alta", "normal", "baixa"] = "alta"
    observacoes: str = Field(default="", max_length=500)
    ativo: bool = True


class CronogramaDiaPayload(BaseModel):
    quantidade: Optional[int] = Field(default=None, ge=1, le=100000)
    sem_entrega: bool = False
    limpar: bool = False
    pronta: Optional[bool] = None
    concluida: Optional[bool] = None


class CronogramaLoteItem(BaseModel):
    dia: int = Field(..., ge=1, le=31)
    quantidade: Optional[int] = Field(default=None, ge=1, le=100000)
    sem_entrega: bool = False


class CronogramaLotePayload(BaseModel):
    mes: str
    dias: list[CronogramaLoteItem] = Field(default_factory=list)


class ItemFotoConfirmado(BaseModel):
    produto_id: str = Field(..., min_length=1)
    quantidade: Optional[int] = Field(default=None, ge=1, le=100000)


class AplicarFotoRequest(BaseModel):
    data: str = Field(default_factory=hoje_iso)
    itens: list[ItemFotoConfirmado] = Field(default_factory=list)


def calcular_dados_fornada(
    modo: str,
    qtd_telas: int,
    unidades_por_tela: Optional[int],
    soltos: int,
    total_unidades: Optional[int],
) -> tuple[int, Optional[int], int, int]:
    """Valida e calcula (qtd_telas, unidades_por_tela, soltos, total_unidades)."""
    if modo == "tela":
        if qtd_telas > 0 and (unidades_por_tela is None or unidades_por_tela <= 0):
            raise HTTPException(
                status_code=400,
                detail="Informe quantas unidades cabem em cada tela.",
            )
        un_tela = unidades_por_tela if qtd_telas > 0 else (unidades_por_tela or None)
        total = (qtd_telas * (un_tela or 0)) + soltos
        if total <= 0:
            raise HTTPException(
                status_code=400,
                detail="Informe pelo menos 1 tela ou unidades soltas para lançar.",
            )
        return qtd_telas, un_tela, soltos, total

    if total_unidades is None or total_unidades <= 0:
        raise HTTPException(
            status_code=400,
            detail="Informe uma quantidade de unidades maior que zero.",
        )
    return 0, None, 0, total_unidades


def carregar_producao_dia(conn: sqlite3.Connection, data_str: str) -> dict:
    registros_dia = conn.execute(
        """
        SELECT
            pd.id AS registro_id,
            pd.qtd_telas,
            pd.un_por_tela,
            pd.qtd_soltos,
            pd.total_unidades,
            pd.pronto,
            pd.updated_at,
            p.*
        FROM producao_diaria pd
        JOIN produtos p ON p.id = pd.produto_id
        WHERE pd.data = ?
        ORDER BY pd.pronto ASC, p.ordem ASC, p.nome ASC
        """,
        (data_str,),
    ).fetchall()

    fornadas_rows = conn.execute(
        """
        SELECT *
        FROM fornadas
        WHERE data = ?
        ORDER BY id ASC
        """,
        (data_str,),
    ).fetchall()

    fornadas_por_produto: dict[str, list[dict]] = {}
    for row in fornadas_rows:
        f = serializar_fornada(row)
        fornadas_por_produto.setdefault(f["produto_id"], []).append(f)

    itens = []
    total_unidades_dia = 0
    total_telas_dia = 0
    total_soltos_dia = 0
    total_fornadas_dia = 0
    produtos_lancados = 0
    produtos_prontos = 0

    for row in registros_dia:
        fornadas_item = fornadas_por_produto.get(row["id"], [])
        soma_unidades = row["total_unidades"]
        soma_telas = row["qtd_telas"]
        soma_soltos = row["qtd_soltos"]
        eh_pronto = bool(row["pronto"]) if "pronto" in row.keys() else False

        if soma_unidades > 0:
            produtos_lancados += 1
        if eh_pronto:
            produtos_prontos += 1

        total_unidades_dia += soma_unidades
        total_telas_dia += soma_telas
        total_soltos_dia += soma_soltos
        total_fornadas_dia += len(fornadas_item)

        itens.append(
            {
                "registro_id": row["registro_id"],
                "produto": serializar_produto(row),
                "total_unidades": soma_unidades,
                "total_telas": soma_telas,
                "un_por_tela": row["un_por_tela"],
                "total_soltos": soma_soltos,
                "pronto": eh_pronto,
                "qtd_fornadas": len(fornadas_item),
                "updated_at": row["updated_at"],
                "fornadas": fornadas_item,
            }
        )

    return {
        "data": data_str,
        "totais": {
            "produtos_selecionados": len(itens),
            "produtos_lancados": produtos_lancados,
            "produtos_prontos": produtos_prontos,
            "total_unidades": total_unidades_dia,
            "total_telas": total_telas_dia,
            "total_soltos": total_soltos_dia,
            "total_fornadas": total_fornadas_dia,
        },
        "itens": itens,
    }


def formatar_resumo_texto(data_obj: date, producao: dict) -> str:
    data_br = data_obj.strftime("%d/%m/%Y")
    dia_semana = DIAS_SEMANA_PT[data_obj.weekday()]

    itens_produzidos = [item for item in producao["itens"] if item["total_unidades"] > 0]
    linhas = [
        "PANIFICADORA SÃO PEDRO",
        f"Resumo de Produção — {data_br} ({dia_semana})",
        "--------------------------------",
    ]

    if not itens_produzidos:
        linhas.append("Nenhuma produção lançada nesta data.")
        return "\n".join(linhas)

    for item in itens_produzidos:
        nome = item["produto"]["nome"]
        un = item["total_unidades"]
        telas = item["total_telas"]
        soltos = item["total_soltos"]

        detalhe_telas = ""
        if telas > 0:
            rotulo_tela = "tela" if telas == 1 else "telas"
            if soltos > 0:
                rotulo_solto = "solto" if soltos == 1 else "soltos"
                detalhe_telas = f" ({telas} {rotulo_tela} + {soltos} {rotulo_solto})"
            else:
                detalhe_telas = f" ({telas} {rotulo_tela})"

        linhas.append(f"• {nome}: {un} un{detalhe_telas}")

    totais = producao["totais"]
    linhas.append("--------------------------------")
    resumo_total = f"TOTAL DO DIA: {totais['total_unidades']} unidades"
    if totais["total_telas"] > 0:
        rotulo_total_telas = "tela" if totais["total_telas"] == 1 else "telas"
        resumo_total += f" | {totais['total_telas']} {rotulo_total_telas}"
    linhas.append(resumo_total)
    linhas.append(f"Itens produzidos: {totais['produtos_lancados']}")

    return "\n".join(linhas)


def calcular_estatisticas(conn: sqlite3.Connection, mes_str: str, data_ref_str: str) -> dict[str, Any]:
    ano, mes = validar_mes_iso(mes_str)
    data_ref = validar_data_iso(data_ref_str)
    _, num_dias_mes = calendar.monthrange(ano, mes)
    inicio_mes = f"{ano:04d}-{mes:02d}-01"
    fim_mes = f"{ano:04d}-{mes:02d}-{num_dias_mes:02d}"

    # 1. Mapa de calor do mês selecionado
    rows_mes = conn.execute(
        """
        SELECT data, SUM(total_unidades) AS un, SUM(qtd_telas) AS telas
        FROM producao_diaria
        WHERE data BETWEEN ? AND ? AND total_unidades > 0
        GROUP BY data
        """,
        (inicio_mes, fim_mes),
    ).fetchall()
    mapa_por_data = {r["data"]: (r["un"], r["telas"]) for r in rows_mes}
    pico_mes = max((v[0] for v in mapa_por_data.values()), default=0)

    primeiro_weekday = date(ano, mes, 1).weekday()  # 0=Seg .. 6=Dom
    mapa_calor = []
    total_un_mes = 0
    total_telas_mes = 0
    dias_com_producao = 0

    for dia in range(1, num_dias_mes + 1):
        d_obj = date(ano, mes, dia)
        d_iso = d_obj.isoformat()
        un, telas = mapa_por_data.get(d_iso, (0, 0))
        if un > 0:
            dias_com_producao += 1
            total_un_mes += un
            total_telas_mes += telas

        if un <= 0 or pico_mes <= 0:
            nivel = 0
        else:
            ratio = un / pico_mes
            if ratio <= 0.25:
                nivel = 1
            elif ratio <= 0.50:
                nivel = 2
            elif ratio <= 0.75:
                nivel = 3
            else:
                nivel = 4

        mapa_calor.append(
            {
                "data": d_iso,
                "dia": dia,
                "dia_semana_idx": d_obj.weekday(),
                "total_unidades": un,
                "total_telas": telas,
                "nivel": nivel,
            }
        )

    # 2. Volume acumulado e média por dia da semana (todo histórico)
    rows_hist_dias = conn.execute(
        """
        SELECT data, SUM(total_unidades) AS un, SUM(qtd_telas) AS telas
        FROM producao_diaria
        WHERE total_unidades > 0
        GROUP BY data
        """
    ).fetchall()

    soma_wd = [0] * 7
    cont_wd = [0] * 7
    for r in rows_hist_dias:
        try:
            wd = date.fromisoformat(r["data"]).weekday()
        except ValueError:
            continue
        soma_wd[wd] += r["un"]
        cont_wd[wd] += 1

    volume_por_dia_semana = [
        {
            "dia_semana_idx": i,
            "label": DIAS_SEMANA_CURTO[i],
            "nome_completo": DIAS_SEMANA_PT[i],
            "total_unidades": soma_wd[i],
            "dias_registrados": cont_wd[i],
            "media_unidades": round(soma_wd[i] / cont_wd[i]) if cont_wd[i] > 0 else 0,
        }
        for i in range(7)
    ]

    # 3. Média histórica para o dia da semana da data selecionada
    wd_ref = data_ref.weekday()
    rows_prod_hist = conn.execute(
        """
        SELECT pd.data, pd.produto_id, p.nome, pd.total_unidades
        FROM producao_diaria pd
        JOIN produtos p ON p.id = pd.produto_id
        WHERE pd.total_unidades > 0
        """
    ).fetchall()

    prod_wd_soma: dict[str, dict[str, Any]] = {}
    for r in rows_prod_hist:
        try:
            if date.fromisoformat(r["data"]).weekday() != wd_ref:
                continue
        except ValueError:
            continue
        entry = prod_wd_soma.setdefault(
            r["produto_id"],
            {"produto_id": r["produto_id"], "nome": r["nome"], "soma": 0, "dias": 0},
        )
        entry["soma"] += r["total_unidades"]
        entry["dias"] += 1

    por_produto_wd = sorted(
        [
            {
                "produto_id": v["produto_id"],
                "nome": v["nome"],
                "media_unidades": round(v["soma"] / v["dias"]),
                "dias_base": v["dias"],
            }
            for v in prod_wd_soma.values()
        ],
        key=lambda x: (-x["media_unidades"], x["nome"]),
    )[:8]

    media_dia_semana_atual = {
        "data_ref": data_ref_str,
        "dia_semana": DIAS_SEMANA_PT[wd_ref],
        "dia_semana_idx": wd_ref,
        "media_total_unidades": volume_por_dia_semana[wd_ref]["media_unidades"],
        "dias_base": volume_por_dia_semana[wd_ref]["dias_registrados"],
        "por_produto": por_produto_wd,
    }

    # 4. Ranking de saída + Frequência no mês + Tendência (últimos 14 dias vs 14 anteriores)
    rows_ranking = conn.execute(
        """
        SELECT
            pd.produto_id,
            p.nome,
            p.categoria,
            SUM(pd.total_unidades) AS total_unidades,
            SUM(pd.qtd_telas) AS total_telas,
            COUNT(DISTINCT pd.data) AS frequencia_dias
        FROM producao_diaria pd
        JOIN produtos p ON p.id = pd.produto_id
        WHERE pd.data BETWEEN ? AND ? AND pd.total_unidades > 0
        GROUP BY pd.produto_id, p.nome, p.categoria
        ORDER BY total_unidades DESC, p.nome ASC
        """,
        (inicio_mes, fim_mes),
    ).fetchall()

    dt_fim_rec = data_ref
    dt_ini_rec = data_ref - timedelta(days=13)
    dt_fim_ant = dt_ini_rec - timedelta(days=1)
    dt_ini_ant = dt_fim_ant - timedelta(days=13)

    rec_rows = conn.execute(
        """
        SELECT produto_id, SUM(total_unidades) AS total
        FROM producao_diaria
        WHERE data BETWEEN ? AND ? AND total_unidades > 0
        GROUP BY produto_id
        """,
        (dt_ini_rec.isoformat(), dt_fim_rec.isoformat()),
    ).fetchall()
    ant_rows = conn.execute(
        """
        SELECT produto_id, SUM(total_unidades) AS total
        FROM producao_diaria
        WHERE data BETWEEN ? AND ? AND total_unidades > 0
        GROUP BY produto_id
        """,
        (dt_ini_ant.isoformat(), dt_fim_ant.isoformat()),
    ).fetchall()
    mapa_rec = {r["produto_id"]: r["total"] for r in rec_rows}
    mapa_ant = {r["produto_id"]: r["total"] for r in ant_rows}

    ranking_produtos = []
    for r in rows_ranking:
        pid = r["produto_id"]
        recente = mapa_rec.get(pid, 0)
        anterior = mapa_ant.get(pid, 0)
        if anterior == 0:
            tendencia = "estavel"
            variacao_pct = 0
        else:
            diff_pct = round(((recente - anterior) / anterior) * 100)
            variacao_pct = diff_pct
            if diff_pct >= 10:
                tendencia = "subindo"
            elif diff_pct <= -10:
                tendencia = "caindo"
            else:
                tendencia = "estavel"

        ranking_produtos.append(
            {
                "produto_id": pid,
                "nome": r["nome"],
                "categoria": r["categoria"],
                "total_unidades": r["total_unidades"],
                "total_telas": r["total_telas"],
                "frequencia_dias_mes": r["frequencia_dias"],
                "tendencia": tendencia,
                "variacao_pct": variacao_pct,
            }
        )

    # 5. Divisão Balcão vs Encomenda (mês selecionado)
    origem_rows = conn.execute(
        """
        SELECT origem, SUM(total_unidades) AS total
        FROM fornadas
        WHERE data BETWEEN ? AND ?
        GROUP BY origem
        """,
        (inicio_mes, fim_mes),
    ).fetchall()
    mapa_origem = {r["origem"]: r["total"] for r in origem_rows}
    balcao_un = mapa_origem.get("balcao", 0)
    encomenda_un = mapa_origem.get("encomenda", 0)
    soma_origem = balcao_un + encomenda_un
    balcao_pct = round((balcao_un / soma_origem) * 100) if soma_origem > 0 else 0
    encomenda_pct = (100 - balcao_pct) if soma_origem > 0 else 0

    return {
        "mes": mes_str,
        "mes_label": f"{MESES_PT[mes]} / {ano}",
        "primeiro_weekday": primeiro_weekday,
        "resumo_mes": {
            "total_unidades": total_un_mes,
            "total_telas": total_telas_mes,
            "dias_com_producao": dias_com_producao,
            "media_por_dia_ativo": round(total_un_mes / dias_com_producao) if dias_com_producao > 0 else 0,
        },
        "mapa_calor": mapa_calor,
        "volume_por_dia_semana": volume_por_dia_semana,
        "media_dia_semana_atual": media_dia_semana_atual,
        "ranking_produtos": ranking_produtos,
        "balcao_vs_encomenda": {
            "balcao_unidades": balcao_un,
            "encomenda_unidades": encomenda_un,
            "balcao_pct": balcao_pct,
            "encomenda_pct": encomenda_pct,
        },
    }


# ---------------------------------------------------------------------------
# Aplicação FastAPI
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app: FastAPI):
    inicializar_banco()
    yield


app = FastAPI(
    title="Panificadora São Pedro — Controle de Produção",
    version="1.2.0",
    lifespan=lifespan,
)

STATIC_DIR.mkdir(parents=True, exist_ok=True)
FOTOS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/fotos-produtos", StaticFiles(directory=FOTOS_DIR), name="fotos-produtos")


@app.get("/", include_in_schema=False)
def pagina_inicial():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/manifest.json", include_in_schema=False)
def manifesto_pwa():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/api/health")
def health_check():
    return {"status": "ok", "data_servidor": hoje_iso()}


# ---------------------------------------------------------------------------
# Rotas — Catálogo de Produtos
# ---------------------------------------------------------------------------

@app.get("/api/produtos")
def listar_produtos(
    busca: str = Query(default="", max_length=100),
    categoria: str = Query(default="", max_length=80),
    incluir_inativos: bool = Query(default=False),
):
    conn = obter_conexao()
    try:
        condicoes = []
        params: list = []

        if not incluir_inativos:
            condicoes.append("ativo = 1")
        if categoria.strip():
            condicoes.append("categoria = ?")
            params.append(categoria.strip())

        where_sql = f"WHERE {' AND '.join(condicoes)}" if condicoes else ""
        rows = conn.execute(
            f"SELECT * FROM produtos {where_sql} ORDER BY ordem ASC, nome ASC",
            params,
        ).fetchall()

        produtos = [serializar_produto(r) for r in rows]

        termo = busca.strip()
        if termo:
            termo_norm = gerar_slug(termo).replace("-", " ")
            termo_lower = termo.lower()
            produtos = [
                p
                for p in produtos
                if termo_lower in p["nome"].lower()
                or termo_lower in p["categoria"].lower()
                or termo_norm in gerar_slug(p["nome"]).replace("-", " ")
            ]

        cat_rows = conn.execute(
            "SELECT categoria FROM produtos GROUP BY categoria ORDER BY MIN(ordem) ASC, categoria ASC"
        ).fetchall()
        categorias = [r["categoria"] for r in cat_rows]

        return {"categorias": categorias, "produtos": produtos}
    finally:
        conn.close()


@app.post("/api/produtos", status_code=201)
def criar_produto(payload: ProdutoCreate):
    nome = payload.nome.strip()
    categoria = payload.categoria.strip()
    if not nome or not categoria:
        raise HTTPException(status_code=400, detail="Nome e categoria são obrigatórios.")

    conn = obter_conexao()
    try:
        base_id = gerar_slug(nome)
        produto_id = base_id
        contador = 2
        while conn.execute("SELECT 1 FROM produtos WHERE id = ?", (produto_id,)).fetchone():
            produto_id = f"{base_id}-{contador}"
            contador += 1

        max_ordem = conn.execute("SELECT COALESCE(MAX(ordem), 0) FROM produtos").fetchone()[0]
        agora = agora_iso()
        conn.execute(
            """
            INSERT INTO produtos
                (id, nome, categoria, modo_padrao, unidades_por_tela, ativo, ordem, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                produto_id,
                nome,
                categoria,
                payload.modo_padrao,
                payload.unidades_por_tela,
                1 if payload.ativo else 0,
                max_ordem + 1,
                agora,
                agora,
            ),
        )
        conn.commit()
        criado = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
    finally:
        conn.close()

    criar_backup_diario()
    return serializar_produto(criado)


@app.put("/api/produtos/{produto_id}")
def atualizar_produto(produto_id: str, payload: ProdutoUpdate):
    conn = obter_conexao()
    try:
        atual = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")

        nome = payload.nome.strip() if payload.nome is not None else atual["nome"]
        categoria = payload.categoria.strip() if payload.categoria is not None else atual["categoria"]
        if not nome or not categoria:
            raise HTTPException(status_code=400, detail="Nome e categoria não podem ficar vazios.")

        modo_padrao = payload.modo_padrao if payload.modo_padrao is not None else atual["modo_padrao"]
        if payload.limpar_unidades_por_tela:
            unidades_por_tela = None
        elif payload.unidades_por_tela is not None:
            unidades_por_tela = payload.unidades_por_tela
        else:
            unidades_por_tela = atual["unidades_por_tela"]

        ativo = (1 if payload.ativo else 0) if payload.ativo is not None else atual["ativo"]

        conn.execute(
            """
            UPDATE produtos
            SET nome = ?, categoria = ?, modo_padrao = ?, unidades_por_tela = ?, ativo = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (nome, categoria, modo_padrao, unidades_por_tela, ativo, agora_iso(), produto_id),
        )
        conn.commit()
        atualizado = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
    finally:
        conn.close()

    criar_backup_diario()
    return serializar_produto(atualizado)


@app.delete("/api/produtos/{produto_id}")
def excluir_produto(produto_id: str):
    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT id, nome, foto_url FROM produtos WHERE id = ?",
            (produto_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")

        foto_antiga = atual["foto_url"]
        conn.execute("DELETE FROM produtos WHERE id = ?", (produto_id,))
        conn.commit()
    finally:
        conn.close()

    _remover_arquivo_foto(foto_antiga)
    criar_backup_diario()
    return {"excluido": True, "produto_id": produto_id, "nome": atual["nome"]}


@app.post("/api/produtos/{produto_id}/foto")
async def enviar_foto_produto(produto_id: str, file: UploadFile = File(...)):
    conteudo = await file.read()
    if not conteudo:
        raise HTTPException(status_code=400, detail="Selecione uma imagem válida.")
    if len(conteudo) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Imagem muito grande (máximo 15 MB).")

    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT id, foto_url FROM produtos WHERE id = ?",
            (produto_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")

        foto_antiga = atual["foto_url"]
        nova_url = _salvar_foto_otimizada(produto_id, conteudo)

        conn.execute(
            "UPDATE produtos SET foto_url = ?, atualizado_em = ? WHERE id = ?",
            (nova_url, agora_iso(), produto_id),
        )
        conn.commit()
        atualizado = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
    finally:
        conn.close()

    _remover_arquivo_foto(foto_antiga)
    criar_backup_diario()
    return serializar_produto(atualizado)


@app.delete("/api/produtos/{produto_id}/foto")
def remover_foto_produto(produto_id: str):
    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT id, foto_url FROM produtos WHERE id = ?",
            (produto_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")

        foto_antiga = atual["foto_url"]
        conn.execute(
            "UPDATE produtos SET foto_url = NULL, atualizado_em = ? WHERE id = ?",
            (agora_iso(), produto_id),
        )
        conn.commit()
        atualizado = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
    finally:
        conn.close()

    _remover_arquivo_foto(foto_antiga)
    criar_backup_diario()
    return serializar_produto(atualizado)


# ---------------------------------------------------------------------------
# Rotas — Produção Diária e Desfazer
# ---------------------------------------------------------------------------

@app.get("/api/producao/{data_str}")
def obter_producao_dia(data_str: str):
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        return carregar_producao_dia(conn, data_str)
    finally:
        conn.close()


@app.post("/api/producao/{data_str}/selecao/toggle")
def alternar_produto_do_dia(data_str: str, payload: ToggleSelecaoRequest):
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        prod = conn.execute("SELECT id, nome FROM produtos WHERE id = ?", (payload.produto_id,)).fetchone()
        if not prod:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")

        registro = conn.execute(
            "SELECT id, total_unidades FROM producao_diaria WHERE data = ? AND produto_id = ?",
            (data_str, payload.produto_id),
        ).fetchone()

        undo_id = None
        if registro:
            if registro["total_unidades"] > 0 and not payload.forcar_remocao:
                raise HTTPException(
                    status_code=409,
                    detail="Este produto já possui fornadas lançadas hoje. Zere as fornadas ou confirme a remoção.",
                )

            snapshot = capturar_snapshot_dia(conn, data_str)
            conn.execute(
                "DELETE FROM fornadas WHERE data = ? AND produto_id = ?",
                (data_str, payload.produto_id),
            )
            conn.execute(
                "DELETE FROM producao_diaria WHERE data = ? AND produto_id = ?",
                (data_str, payload.produto_id),
            )
            undo_id = registrar_undo(snapshot, f"Remoção de {prod['nome']}")
            selecionado = False
        else:
            conn.execute(
                """
                INSERT INTO producao_diaria
                    (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, updated_at)
                VALUES (?, ?, 0, NULL, 0, 0, ?)
                """,
                (data_str, payload.produto_id, agora_iso()),
            )
            selecionado = True

        conn.commit()
    finally:
        conn.close()

    criar_backup_diario()
    return {
        "data": data_str,
        "produto_id": payload.produto_id,
        "selecionado": selecionado,
        "undo_id": undo_id,
    }


@app.delete("/api/producao/{data_str}/produtos/{produto_id}")
def remover_produto_do_dia(data_str: str, produto_id: str):
    """Remove diretamente um produto (e suas fornadas do dia) com suporte a Desfazer em 1 toque."""
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        prod = conn.execute("SELECT nome FROM produtos WHERE id = ?", (produto_id,)).fetchone()
        snapshot = capturar_snapshot_dia(conn, data_str)

        conn.execute(
            "DELETE FROM fornadas WHERE data = ? AND produto_id = ?",
            (data_str, produto_id),
        )
        conn.execute(
            "DELETE FROM producao_diaria WHERE data = ? AND produto_id = ?",
            (data_str, produto_id),
        )
        conn.commit()

        nome_prod = prod["nome"] if prod else produto_id
        undo_id = registrar_undo(snapshot, f"Remoção de {nome_prod}")
        producao_atualizada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {
        "removido": True,
        "produto_id": produto_id,
        "undo_id": undo_id,
        "producao": producao_atualizada,
    }


@app.post("/api/producao/{data_str}/fornadas", status_code=201)
def lancar_fornada(data_str: str, payload: FornadaCreate):
    validar_data_iso(data_str)
    qtd_telas, un_tela, soltos, total_unidades = calcular_dados_fornada(
        modo=payload.modo,
        qtd_telas=payload.qtd_telas,
        unidades_por_tela=payload.unidades_por_tela,
        soltos=payload.soltos,
        total_unidades=payload.total_unidades,
    )

    conn = obter_conexao()
    try:
        prod = conn.execute("SELECT * FROM produtos WHERE id = ?", (payload.produto_id,)).fetchone()
        if not prod:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")

        snapshot = capturar_snapshot_dia(conn, data_str)
        agora = agora_iso()
        cursor = conn.execute(
            """
            INSERT INTO fornadas
                (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data_str,
                payload.produto_id,
                payload.modo,
                qtd_telas,
                un_tela,
                soltos,
                total_unidades,
                payload.origem,
                agora,
            ),
        )

        sincronizar_producao_diaria(conn, data_str, payload.produto_id)

        if payload.salvar_padrao and payload.modo == "tela" and payload.unidades_por_tela:
            conn.execute(
                """
                UPDATE produtos
                SET unidades_por_tela = ?, modo_padrao = 'tela', atualizado_em = ?
                WHERE id = ?
                """,
                (payload.unidades_por_tela, agora, payload.produto_id),
            )

        conn.commit()
        undo_id = registrar_undo(snapshot, f"Lançamento em {prod['nome']}")
        fornada_row = conn.execute(
            "SELECT * FROM fornadas WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
        producao_atualizada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {
        "fornada": serializar_fornada(fornada_row),
        "undo_id": undo_id,
        "producao": producao_atualizada,
    }


@app.put("/api/fornadas/{fornada_id}")
def editar_fornada(fornada_id: int, payload: FornadaUpdate):
    qtd_telas, un_tela, soltos, total_unidades = calcular_dados_fornada(
        modo=payload.modo,
        qtd_telas=payload.qtd_telas,
        unidades_por_tela=payload.unidades_por_tela,
        soltos=payload.soltos,
        total_unidades=payload.total_unidades,
    )

    conn = obter_conexao()
    try:
        atual = conn.execute("SELECT * FROM fornadas WHERE id = ?", (fornada_id,)).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Fornada não encontrada.")

        snapshot = capturar_snapshot_dia(conn, atual["data"])
        conn.execute(
            """
            UPDATE fornadas
            SET modo = ?, qtd_telas = ?, unidades_por_tela = ?, soltos = ?, total_unidades = ?
            WHERE id = ?
            """,
            (payload.modo, qtd_telas, un_tela, soltos, total_unidades, fornada_id),
        )

        sincronizar_producao_diaria(conn, atual["data"], atual["produto_id"])

        if payload.salvar_padrao and payload.modo == "tela" and payload.unidades_por_tela:
            conn.execute(
                """
                UPDATE produtos
                SET unidades_por_tela = ?, modo_padrao = 'tela', atualizado_em = ?
                WHERE id = ?
                """,
                (payload.unidades_por_tela, agora_iso(), atual["produto_id"]),
            )

        conn.commit()
        undo_id = registrar_undo(snapshot, "Edição de fornada")
        atualizada = conn.execute("SELECT * FROM fornadas WHERE id = ?", (fornada_id,)).fetchone()
        producao_atualizada = carregar_producao_dia(conn, atual["data"])
    finally:
        conn.close()

    criar_backup_diario()
    return {
        "fornada": serializar_fornada(atualizada),
        "undo_id": undo_id,
        "producao": producao_atualizada,
    }


@app.delete("/api/fornadas/{fornada_id}")
def excluir_fornada(fornada_id: int):
    conn = obter_conexao()
    try:
        atual = conn.execute("SELECT * FROM fornadas WHERE id = ?", (fornada_id,)).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Fornada não encontrada.")

        data_str = atual["data"]
        produto_id = atual["produto_id"]
        snapshot = capturar_snapshot_dia(conn, data_str)

        conn.execute("DELETE FROM fornadas WHERE id = ?", (fornada_id,))
        sincronizar_producao_diaria(conn, data_str, produto_id)
        conn.commit()

        undo_id = registrar_undo(snapshot, "Exclusão de fornada")
        producao_atualizada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {"excluida_id": fornada_id, "undo_id": undo_id, "producao": producao_atualizada}


@app.delete("/api/producao/{data_str}/produtos/{produto_id}/fornadas")
def zerar_fornadas_produto(data_str: str, produto_id: str):
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        snapshot = capturar_snapshot_dia(conn, data_str)
        conn.execute(
            "DELETE FROM fornadas WHERE data = ? AND produto_id = ?",
            (data_str, produto_id),
        )
        sincronizar_producao_diaria(conn, data_str, produto_id)
        conn.commit()
        undo_id = registrar_undo(snapshot, "Zerar produção do item")
        producao_atualizada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {"zerado": True, "undo_id": undo_id, "producao": producao_atualizada}


@app.patch("/api/producao/{data_str}/produtos/{produto_id}/pronto")
def alternar_pronto_produto(data_str: str, produto_id: str, payload: ProducaoProntoPatch):
    """Marca ou desmarca um produto da lista do dia como Pronto (conferência)."""
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        conn.execute(
            """
            INSERT INTO producao_diaria
                (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, pronto, updated_at)
            VALUES (?, ?, 0, NULL, 0, 0, ?, ?)
            ON CONFLICT(data, produto_id) DO UPDATE SET
                pronto = excluded.pronto,
                updated_at = excluded.updated_at
            """,
            (data_str, produto_id, 1 if payload.pronto else 0, agora_iso()),
        )
        conn.commit()
        producao_atualizada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {"pronto": payload.pronto, "producao": producao_atualizada}


@app.post("/api/undo/{undo_id}")
def desfazer_acao(undo_id: str):
    registro = UNDO_STORE.pop(undo_id, None)
    if not registro:
        raise HTTPException(status_code=404, detail="Ação já desfeita ou expirada.")

    conn = obter_conexao()
    try:
        data_str = restaurar_snapshot_dia(conn, registro["snapshot"])
        conn.commit()
        producao_restaurada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {
        "desfeito": True,
        "descricao": registro["descricao"],
        "data": data_str,
        "producao": producao_restaurada,
    }


# ---------------------------------------------------------------------------
# Rotas — Resumo, Estatísticas e Backups
# ---------------------------------------------------------------------------

@app.get("/api/resumo/{data_str}")
def obter_resumo_dia(data_str: str):
    data_obj = validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        producao = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    itens_produzidos = [item for item in producao["itens"] if item["total_unidades"] > 0]
    return {
        "data": data_str,
        "data_formatada": data_obj.strftime("%d/%m/%Y"),
        "dia_semana": DIAS_SEMANA_PT[data_obj.weekday()],
        "totais": producao["totais"],
        "itens": itens_produzidos,
        "texto": formatar_resumo_texto(data_obj, producao),
    }


@app.get("/api/estatisticas")
def obter_estatisticas(
    mes: Optional[str] = Query(default=None),
    data_ref: Optional[str] = Query(default=None),
):
    data_base = data_ref or hoje_iso()
    validar_data_iso(data_base)
    mes_base = mes or data_base[:7]
    validar_mes_iso(mes_base)

    conn = obter_conexao()
    try:
        return calcular_estatisticas(conn, mes_base, data_base)
    finally:
        conn.close()


@app.get("/api/backups")
def listar_backups():
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    arquivos = sorted(BACKUPS_DIR.glob("padaria_*.db"), reverse=True)
    return {
        "total": len(arquivos),
        "backups": [
            {
                "arquivo": arq.name,
                "tamanho_bytes": arq.stat().st_size,
            }
            for arq in arquivos
        ],
    }


# ---------------------------------------------------------------------------
# Rotas — Camada de IA (Gemini API)
# ---------------------------------------------------------------------------

def carregar_config_ia(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM config_ia WHERE id = 1").fetchone()
    if not row:
        return {
            **IA_CONFIG_PADRAO,
            "foto_url": None,
            "atualizado_em": agora_iso(),
        }
    return {
        "nome": row["nome"],
        "papel": row["papel"],
        "personalidade": row["personalidade"],
        "foto_url": row["foto_url"] if "foto_url" in row.keys() else None,
        "atualizado_em": row["atualizado_em"],
    }


@app.get("/api/ia/status")
def obter_status_ia():
    conn = obter_conexao()
    try:
        cfg = carregar_config_ia(conn)
    finally:
        conn.close()
    return {**modulo_ia.status_ia(), "config": cfg}


@app.get("/api/ia/config")
def obter_config_ia():
    conn = obter_conexao()
    try:
        cfg = carregar_config_ia(conn)
    finally:
        conn.close()
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.put("/api/ia/config")
def atualizar_config_ia(payload: ConfigIAUpdate):
    nome = payload.nome.strip()
    papel = payload.papel.strip()
    personalidade = payload.personalidade.strip()
    if not nome:
        raise HTTPException(status_code=400, detail="Informe o nome da assistente.")

    conn = obter_conexao()
    try:
        agora = agora_iso()
        conn.execute(
            """
            INSERT INTO config_ia (id, nome, papel, personalidade, atualizado_em)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                nome = excluded.nome,
                papel = excluded.papel,
                personalidade = excluded.personalidade,
                atualizado_em = excluded.atualizado_em
            """,
            (nome, papel, personalidade, agora),
        )
        conn.commit()
        cfg = carregar_config_ia(conn)
    finally:
        conn.close()

    criar_backup_diario()
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.post("/api/ia/config/restaurar")
def restaurar_config_ia():
    conn = obter_conexao()
    try:
        agora = agora_iso()
        conn.execute(
            """
            INSERT INTO config_ia (id, nome, papel, personalidade, atualizado_em)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                nome = excluded.nome,
                papel = excluded.papel,
                personalidade = excluded.personalidade,
                atualizado_em = excluded.atualizado_em
            """,
            (
                IA_CONFIG_PADRAO["nome"],
                IA_CONFIG_PADRAO["papel"],
                IA_CONFIG_PADRAO["personalidade"],
                agora,
            ),
        )
        conn.commit()
        cfg = carregar_config_ia(conn)
    finally:
        conn.close()

    criar_backup_diario()
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.post("/api/ia/config/foto")
async def enviar_foto_perfil_ia(file: UploadFile = File(...)):
    conteudo = await file.read()
    if not conteudo:
        raise HTTPException(status_code=400, detail="Selecione uma imagem válida.")
    if len(conteudo) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Imagem muito grande (máximo 15 MB).")

    conn = obter_conexao()
    try:
        atual = carregar_config_ia(conn)
        foto_antiga = atual.get("foto_url")
        nova_url = _salvar_foto_otimizada("perfil-bruna", conteudo)

        conn.execute(
            "UPDATE config_ia SET foto_url = ?, atualizado_em = ? WHERE id = 1",
            (nova_url, agora_iso()),
        )
        conn.commit()
        cfg = carregar_config_ia(conn)
    finally:
        conn.close()

    _remover_arquivo_foto(foto_antiga)
    criar_backup_diario()
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.delete("/api/ia/config/foto")
def remover_foto_perfil_ia():
    conn = obter_conexao()
    try:
        atual = carregar_config_ia(conn)
        foto_antiga = atual.get("foto_url")
        conn.execute(
            "UPDATE config_ia SET foto_url = NULL, atualizado_em = ? WHERE id = 1",
            (agora_iso(),),
        )
        conn.commit()
        cfg = carregar_config_ia(conn)
    finally:
        conn.close()

    _remover_arquivo_foto(foto_antiga)
    criar_backup_diario()
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.post("/api/ia/chat")
def chat_ia(payload: ChatIARequest):
    validar_data_iso(payload.data)
    conn = obter_conexao()
    try:
        catalogo = [
            serializar_produto(r)
            for r in conn.execute("SELECT * FROM produtos ORDER BY ordem ASC, nome ASC").fetchall()
        ]
        producao_atual = carregar_producao_dia(conn, payload.data)
        config_ia = carregar_config_ia(conn)
    finally:
        conn.close()

    try:
        resultado = modulo_ia.conversar_com_ia(
            mensagem=payload.mensagem,
            data_str=payload.data,
            catalogo=catalogo,
            producao_dia=producao_atual,
            historico=payload.historico,
            config_ia=config_ia,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Não foi possível conectar ao Gemini: {exc}",
        ) from exc

    acoes_brutas = resultado.get("acoes") or []
    acoes_executadas: list[str] = []
    undo_id = None

    if acoes_brutas:
        conn = obter_conexao()
        try:
            snapshot = capturar_snapshot_dia(conn, payload.data)
            agora = agora_iso()
            mapa_produtos = {
                r["id"]: r
                for r in conn.execute("SELECT * FROM produtos").fetchall()
            }

            for acao in acoes_brutas:
                if not isinstance(acao, dict):
                    continue
                tipo = acao.get("tipo")
                pid = acao.get("produto_id")
                if pid not in mapa_produtos:
                    continue
                prod = mapa_produtos[pid]

                if tipo == "selecionar_produto":
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO producao_diaria
                            (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, updated_at)
                        VALUES (?, ?, 0, NULL, 0, 0, ?)
                        """,
                        (payload.data, pid, agora),
                    )
                    acoes_executadas.append(f"Selecionado: {prod['nome']}")

                elif tipo == "remover_produto_dia":
                    conn.execute(
                        "DELETE FROM fornadas WHERE data = ? AND produto_id = ?",
                        (payload.data, pid),
                    )
                    conn.execute(
                        "DELETE FROM producao_diaria WHERE data = ? AND produto_id = ?",
                        (payload.data, pid),
                    )
                    acoes_executadas.append(f"Removido do dia: {prod['nome']}")

                elif tipo == "zerar_produto_dia":
                    conn.execute(
                        "DELETE FROM fornadas WHERE data = ? AND produto_id = ?",
                        (payload.data, pid),
                    )
                    sincronizar_producao_diaria(conn, payload.data, pid)
                    acoes_executadas.append(f"Zerado no dia: {prod['nome']}")

                elif tipo == "lancar_fornada":
                    modo = acao.get("modo") if acao.get("modo") in ("tela", "unidade") else "unidade"
                    qtd_telas = int(acao.get("qtd_telas") or 0)
                    un_tela = acao.get("unidades_por_tela")
                    if un_tela is not None:
                        un_tela = int(un_tela)
                    elif modo == "tela":
                        un_tela = prod["unidades_por_tela"]
                    soltos = int(acao.get("soltos") or 0)
                    total_un = int(acao.get("total_unidades") or 0)

                    if modo == "tela":
                        if qtd_telas > 0 and (not un_tela or un_tela <= 0):
                            continue
                        total_calc = qtd_telas * (un_tela or 0) + soltos
                        if total_calc <= 0:
                            continue
                        conn.execute(
                            """
                            INSERT INTO fornadas
                                (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em)
                            VALUES (?, ?, 'tela', ?, ?, ?, ?, 'balcao', ?)
                            """,
                            (payload.data, pid, qtd_telas, un_tela, soltos, total_calc, agora),
                        )
                        if acao.get("salvar_padrao") and un_tela:
                            conn.execute(
                                "UPDATE produtos SET unidades_por_tela = ?, modo_padrao = 'tela', atualizado_em = ? WHERE id = ?",
                                (un_tela, agora, pid),
                            )
                        sincronizar_producao_diaria(conn, payload.data, pid)
                        acoes_executadas.append(f"+{total_calc} un em {prod['nome']} ({qtd_telas} telas)")
                    else:
                        if total_un <= 0:
                            continue
                        conn.execute(
                            """
                            INSERT INTO fornadas
                                (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em)
                            VALUES (?, ?, 'unidade', 0, NULL, 0, ?, 'balcao', ?)
                            """,
                            (payload.data, pid, total_un, agora),
                        )
                        sincronizar_producao_diaria(conn, payload.data, pid)
                        acoes_executadas.append(f"+{total_un} un em {prod['nome']}")

            if acoes_executadas:
                conn.commit()
                undo_id = registrar_undo(snapshot, "Comando da IA")
                producao_atual = carregar_producao_dia(conn, payload.data)
        finally:
            conn.close()

        if acoes_executadas:
            criar_backup_diario()

    return {
        "resposta": resultado["resposta"],
        "acoes_executadas": acoes_executadas,
        "undo_id": undo_id,
        "producao": producao_atual,
    }


@app.post("/api/ia/ler-foto")
async def ler_foto_ia(
    file: UploadFile = File(...),
    data: str = Form(default_factory=hoje_iso),
):
    validar_data_iso(data)
    conteudo = await file.read()
    if not conteudo:
        raise HTTPException(status_code=400, detail="Envie uma imagem válida.")

    conn = obter_conexao()
    try:
        catalogo = [
            serializar_produto(r)
            for r in conn.execute("SELECT * FROM produtos ORDER BY ordem ASC, nome ASC").fetchall()
        ]
    finally:
        conn.close()

    try:
        leitura = modulo_ia.ler_foto_producao(conteudo, catalogo)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Não foi possível ler a foto com o Gemini: {exc}",
        ) from exc

    return {"data": data, **leitura}


@app.post("/api/ia/aplicar-foto")
def aplicar_itens_foto(payload: AplicarFotoRequest):
    validar_data_iso(payload.data)
    if not payload.itens:
        raise HTTPException(status_code=400, detail="Selecione ao menos 1 item para aplicar.")

    conn = obter_conexao()
    try:
        snapshot = capturar_snapshot_dia(conn, payload.data)
        agora = agora_iso()
        aplicados = 0

        for item in payload.itens:
            prod = conn.execute("SELECT * FROM produtos WHERE id = ?", (item.produto_id,)).fetchone()
            if not prod:
                continue

            conn.execute(
                """
                INSERT OR IGNORE INTO producao_diaria
                    (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, updated_at)
                VALUES (?, ?, 0, NULL, 0, 0, ?)
                """,
                (payload.data, item.produto_id, agora),
            )

            if item.quantidade and item.quantidade > 0:
                conn.execute(
                    """
                    INSERT INTO fornadas
                        (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em)
                    VALUES (?, ?, 'unidade', 0, NULL, 0, ?, 'balcao', ?)
                    """,
                    (payload.data, item.produto_id, item.quantidade, agora),
                )
                sincronizar_producao_diaria(conn, payload.data, item.produto_id)

            aplicados += 1

        conn.commit()
        undo_id = registrar_undo(snapshot, f"Aplicar foto ({aplicados} itens)")
        producao_atual = carregar_producao_dia(conn, payload.data)
    finally:
        conn.close()

    criar_backup_diario()
    return {
        "aplicados": aplicados,
        "undo_id": undo_id,
        "producao": producao_atual,
    }


# ---------------------------------------------------------------------------
# Rotas — Encomendas (Talão Avulso + Empresas Fixas + Ordem de Importância)
# ---------------------------------------------------------------------------

PRIORIDADE_PESO = {"alta": 0, "normal": 1, "baixa": 2}


def _normalizar_horario_ordem(horario: str) -> str:
    txt = (horario or "").strip().lower()
    if not txt:
        return "99:99"
    m = re.match(r"^(\d{1,2})(?::|h)?(\d{2})?", txt)
    if not m:
        return "98:00"
    hh = int(m.group(1))
    mm = int(m.group(2) or 0)
    return f"{hh:02d}:{mm:02d}"


def _classificar_urgencia_entrega(
    data_item: str,
    horario_item: str,
    concluida: bool,
    pronta: bool,
    data_ref: str,
) -> tuple[str, bool, Optional[int]]:
    """Calcula urgência automática exclusivamente pela Data + Horário combinado com o cliente."""
    hoje_real = hoje_iso()
    agora_dt = datetime.now()
    hora_norm = _normalizar_horario_ordem(horario_item)

    if concluida:
        return "entregue", False, None

    if data_item < data_ref:
        return "atrasada", True, -9999

    amanha_iso = (date.fromisoformat(data_ref) + timedelta(days=1)).isoformat()
    if data_item == data_ref:
        minutos_restantes = None
        if data_item == hoje_real and hora_norm < "90:00":
            try:
                hh, mm = map(int, hora_norm.split(":"))
                alvo_dt = agora_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
                minutos_restantes = int((alvo_dt - agora_dt).total_seconds() // 60)
                if minutos_restantes < 0 and not pronta:
                    return "atrasada", True, minutos_restantes
                if minutos_restantes <= 120:
                    return "proxima", False, minutos_restantes
            except ValueError:
                pass
        return "hoje", False, minutos_restantes

    if data_item == amanha_iso:
        return "amanha", False, None

    return "futura", False, None


def _serializar_avulsa(row: sqlite3.Row, data_ref: str) -> dict[str, Any]:
    try:
        itens = json.loads(row["itens_json"] or "[]")
    except json.JSONDecodeError:
        itens = []

    concluida = bool(row["concluida"])
    pronta = bool(row["pronta"]) if "pronta" in row.keys() else False
    if concluida:
        pronta = True
    urgencia, atrasada, minutos_restantes = _classificar_urgencia_entrega(
        row["data"], row["horario"], concluida, pronta, data_ref
    )
    eh_hoje = row["data"] == data_ref

    return {
        "tipo": "avulsa",
        "id": row["id"],
        "chave": f"avulsa-{row['id']}",
        "nome": row["nome"],
        "endereco": row["endereco"],
        "telefone": row["telefone"],
        "data": row["data"],
        "horario": row["horario"],
        "itens": itens,
        "total_unidades": sum(int(i.get("quantidade") or 0) for i in itens),
        "valor_total": float(row["valor_total"] or 0),
        "valor_entrada": float(row["valor_entrada"] or 0),
        "status_pagamento": row["status_pagamento"],
        "prioridade": row["prioridade"],
        "urgencia": urgencia,
        "minutos_restantes": minutos_restantes,
        "observacoes": row["observacoes"],
        "pronta": pronta,
        "concluida": concluida,
        "atrasada": atrasada,
        "eh_hoje": eh_hoje,
        "atualizado_em": row["atualizado_em"],
    }


def _serializar_empresa(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "nome": row["nome"],
        "produto_id": row["produto_id"],
        "produto_nome": row["produto_nome"],
        "horario_padrao": row["horario_padrao"],
        "prioridade": row["prioridade"],
        "observacoes": row["observacoes"],
        "ativo": bool(row["ativo"]),
    }


def _chave_ordem_importancia(item: dict[str, Any], data_ref: str) -> tuple:
    """Prioridade automática estritamente por entrega pendente > atrasada > Data > Horário de retirada."""
    concluida_peso = 1 if item["concluida"] else 0
    atrasada_peso = 0 if item.get("atrasada") else 1
    hora_norm = _normalizar_horario_ordem(item.get("horario", ""))
    pronta_peso = 1 if item.get("pronta") else 0
    return (concluida_peso, atrasada_peso, item["data"], hora_norm, pronta_peso, item["nome"].lower())


def _carregar_encomendas_unificadas(
    conn: sqlite3.Connection,
    data_ref: str,
    apenas_data: Optional[str] = None,
) -> list[dict[str, Any]]:
    # 1. Talões avulsos
    if apenas_data:
        avulsas_rows = conn.execute(
            "SELECT * FROM encomendas_avulsas WHERE data = ?",
            (apenas_data,),
        ).fetchall()
    else:
        avulsas_rows = conn.execute("SELECT * FROM encomendas_avulsas").fetchall()

    unificadas = [_serializar_avulsa(r, data_ref) for r in avulsas_rows]

    # 2. Cronogramas recorrentes de empresas (ignora dias "NÃO" / sem_entrega = 1)
    if apenas_data:
        cron_rows = conn.execute(
            """
            SELECT c.*, e.nome AS empresa_nome, e.produto_id, e.produto_nome,
                   e.horario_padrao, e.prioridade, e.observacoes
            FROM cronogramas_diarios c
            JOIN empresas_recorrentes e ON e.id = c.empresa_id
            WHERE e.ativo = 1 AND c.sem_entrega = 0 AND c.quantidade > 0 AND c.data = ?
            """,
            (apenas_data,),
        ).fetchall()
    else:
        limite_passado = (date.fromisoformat(data_ref) - timedelta(days=3)).isoformat()
        limite_futuro = (date.fromisoformat(data_ref) + timedelta(days=31)).isoformat()
        cron_rows = conn.execute(
            """
            SELECT c.*, e.nome AS empresa_nome, e.produto_id, e.produto_nome,
                   e.horario_padrao, e.prioridade, e.observacoes
            FROM cronogramas_diarios c
            JOIN empresas_recorrentes e ON e.id = c.empresa_id
            WHERE e.ativo = 1 AND c.sem_entrega = 0 AND c.quantidade > 0
              AND c.data BETWEEN ? AND ?
            """,
            (limite_passado, limite_futuro),
        ).fetchall()

    for r in cron_rows:
        concluida = bool(r["concluida"])
        pronta = bool(r["pronta"]) if "pronta" in r.keys() else False
        if concluida:
            pronta = True
        urgencia, atrasada, minutos_restantes = _classificar_urgencia_entrega(
            r["data"], r["horario_padrao"], concluida, pronta, data_ref
        )
        unificadas.append(
            {
                "tipo": "recorrente",
                "id": r["id"],
                "empresa_id": r["empresa_id"],
                "chave": f"rec-{r['empresa_id']}-{r['data']}",
                "nome": r["empresa_nome"],
                "endereco": "",
                "telefone": "",
                "data": r["data"],
                "horario": r["horario_padrao"],
                "itens": [
                    {
                        "produto_id": r["produto_id"],
                        "nome": r["produto_nome"],
                        "quantidade": int(r["quantidade"]),
                    }
                ],
                "total_unidades": int(r["quantidade"]),
                "valor_total": 0.0,
                "valor_entrada": 0.0,
                "status_pagamento": "pago",
                "prioridade": r["prioridade"],
                "urgencia": urgencia,
                "minutos_restantes": minutos_restantes,
                "observacoes": r["observacoes"],
                "pronta": pronta,
                "concluida": concluida,
                "atrasada": atrasada,
                "eh_hoje": r["data"] == data_ref,
                "atualizado_em": r["updated_at"],
            }
        )

    unificadas.sort(key=lambda it: _chave_ordem_importancia(it, data_ref))
    return unificadas


@app.get("/api/encomendas/agenda")
def listar_agenda_encomendas(
    data_ref: Optional[str] = Query(default=None),
    filtro: Literal["ativas", "hoje", "urgentes", "concluidas"] = Query(default="ativas"),
):
    ref = data_ref or hoje_iso()
    validar_data_iso(ref)

    conn = obter_conexao()
    try:
        todas = _carregar_encomendas_unificadas(conn, ref)
    finally:
        conn.close()

    ativas = [i for i in todas if not i["concluida"]]
    pendentes_hoje = [i for i in ativas if i["data"] == ref]
    atrasadas = [i for i in ativas if i["atrasada"]]
    urgentes = [i for i in ativas if i["urgencia"] in ("atrasada", "proxima", "hoje")]

    if filtro == "hoje":
        filtradas = [i for i in todas if i["data"] == ref]
    elif filtro == "urgentes":
        filtradas = urgentes
    elif filtro == "concluidas":
        filtradas = [i for i in todas if i["concluida"]]
        filtradas.sort(key=lambda x: (x["data"], x["horario"]), reverse=True)
    else:
        filtradas = ativas

    return {
        "data_ref": ref,
        "filtro": filtro,
        "contadores": {
            "total_ativas": len(ativas),
            "pendentes_hoje": len(pendentes_hoje),
            "atrasadas": len(atrasadas),
            "urgentes": len(urgentes),
            "concluidas": len(todas) - len(ativas),
        },
        "encomendas": filtradas,
    }


@app.get("/api/encomendas/dia/{data_str}")
def listar_encomendas_do_dia(data_str: str):
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        itens = _carregar_encomendas_unificadas(conn, data_str, apenas_data=data_str)
    finally:
        conn.close()

    pendentes = [i for i in itens if not i["concluida"]]
    return {
        "data": data_str,
        "total": len(itens),
        "pendentes": len(pendentes),
        "total_unidades": sum(i["total_unidades"] for i in itens),
        "encomendas": itens,
    }


@app.post("/api/encomendas/avulsas", status_code=201)
def criar_encomenda_avulsa(payload: EncomendaAvulsaPayload):
    validar_data_iso(payload.data)
    if not payload.itens:
        raise HTTPException(status_code=400, detail="Adicione pelo menos 1 produto na encomenda.")

    conn = obter_conexao()
    try:
        agora = agora_iso()
        itens_json = json.dumps([i.model_dump() for i in payload.itens], ensure_ascii=False)
        cursor = conn.execute(
            """
            INSERT INTO encomendas_avulsas
                (nome, endereco, telefone, data, horario, itens_json, valor_total, valor_entrada,
                 status_pagamento, prioridade, observacoes, concluida, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.nome.strip(),
                payload.endereco.strip(),
                payload.telefone.strip(),
                payload.data,
                payload.horario.strip(),
                itens_json,
                payload.valor_total,
                payload.valor_entrada,
                payload.status_pagamento,
                payload.prioridade,
                payload.observacoes.strip(),
                1 if payload.concluida else 0,
                agora,
                agora,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM encomendas_avulsas WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    finally:
        conn.close()

    criar_backup_diario()
    return _serializar_avulsa(row, hoje_iso())


@app.put("/api/encomendas/avulsas/{encomenda_id}")
def atualizar_encomenda_avulsa(encomenda_id: int, payload: EncomendaAvulsaPayload):
    validar_data_iso(payload.data)
    if not payload.itens:
        raise HTTPException(status_code=400, detail="Adicione pelo menos 1 produto na encomenda.")

    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT id FROM encomendas_avulsas WHERE id = ?",
            (encomenda_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")

        itens_json = json.dumps([i.model_dump() for i in payload.itens], ensure_ascii=False)
        conn.execute(
            """
            UPDATE encomendas_avulsas
            SET nome = ?, endereco = ?, telefone = ?, data = ?, horario = ?, itens_json = ?,
                valor_total = ?, valor_entrada = ?, status_pagamento = ?, prioridade = ?,
                observacoes = ?, concluida = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (
                payload.nome.strip(),
                payload.endereco.strip(),
                payload.telefone.strip(),
                payload.data,
                payload.horario.strip(),
                itens_json,
                payload.valor_total,
                payload.valor_entrada,
                payload.status_pagamento,
                payload.prioridade,
                payload.observacoes.strip(),
                1 if payload.concluida else 0,
                agora_iso(),
                encomenda_id,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM encomendas_avulsas WHERE id = ?",
            (encomenda_id,),
        ).fetchone()
    finally:
        conn.close()

    criar_backup_diario()
    return _serializar_avulsa(row, hoje_iso())


@app.patch("/api/encomendas/avulsas/{encomenda_id}/rapido")
def atualizar_encomenda_avulsa_rapido(encomenda_id: int, payload: EncomendaRapidaPatch):
    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT * FROM encomendas_avulsas WHERE id = ?",
            (encomenda_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")

        concluida = (1 if payload.concluida else 0) if payload.concluida is not None else atual["concluida"]
        pronta_atual = atual["pronta"] if "pronta" in atual.keys() else 0
        if payload.pronta is not None:
            pronta = 1 if payload.pronta else 0
        elif payload.concluida is True:
            pronta = 1
        else:
            pronta = pronta_atual
        status_pag = payload.status_pagamento or atual["status_pagamento"]
        prioridade = payload.prioridade or atual["prioridade"]

        conn.execute(
            """
            UPDATE encomendas_avulsas
            SET pronta = ?, concluida = ?, status_pagamento = ?, prioridade = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (pronta, concluida, status_pag, prioridade, agora_iso(), encomenda_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM encomendas_avulsas WHERE id = ?",
            (encomenda_id,),
        ).fetchone()
    finally:
        conn.close()

    criar_backup_diario()
    return _serializar_avulsa(row, hoje_iso())


@app.delete("/api/encomendas/avulsas/{encomenda_id}")
def excluir_encomenda_avulsa(encomenda_id: int):
    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT id FROM encomendas_avulsas WHERE id = ?",
            (encomenda_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
        conn.execute("DELETE FROM encomendas_avulsas WHERE id = ?", (encomenda_id,))
        conn.commit()
    finally:
        conn.close()

    criar_backup_diario()
    return {"excluida": True, "id": encomenda_id}


@app.get("/api/empresas")
def listar_empresas():
    conn = obter_conexao()
    try:
        rows = conn.execute(
            "SELECT * FROM empresas_recorrentes ORDER BY ativo DESC, nome ASC"
        ).fetchall()
        return {"empresas": [_serializar_empresa(r) for r in rows]}
    finally:
        conn.close()


@app.post("/api/empresas", status_code=201)
def criar_empresa(payload: EmpresaRecorrentePayload):
    conn = obter_conexao()
    try:
        agora = agora_iso()
        cursor = conn.execute(
            """
            INSERT INTO empresas_recorrentes
                (nome, produto_id, produto_nome, horario_padrao, prioridade, observacoes, ativo, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.nome.strip(),
                payload.produto_id or None,
                payload.produto_nome.strip(),
                payload.horario_padrao.strip(),
                payload.prioridade,
                payload.observacoes.strip(),
                1 if payload.ativo else 0,
                agora,
                agora,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM empresas_recorrentes WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    finally:
        conn.close()

    criar_backup_diario()
    return _serializar_empresa(row)


@app.put("/api/empresas/{empresa_id}")
def atualizar_empresa(empresa_id: int, payload: EmpresaRecorrentePayload):
    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT id FROM empresas_recorrentes WHERE id = ?",
            (empresa_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")

        conn.execute(
            """
            UPDATE empresas_recorrentes
            SET nome = ?, produto_id = ?, produto_nome = ?, horario_padrao = ?,
                prioridade = ?, observacoes = ?, ativo = ?, atualizado_em = ?
            WHERE id = ?
            """,
            (
                payload.nome.strip(),
                payload.produto_id or None,
                payload.produto_nome.strip(),
                payload.horario_padrao.strip(),
                payload.prioridade,
                payload.observacoes.strip(),
                1 if payload.ativo else 0,
                agora_iso(),
                empresa_id,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM empresas_recorrentes WHERE id = ?",
            (empresa_id,),
        ).fetchone()
    finally:
        conn.close()

    criar_backup_diario()
    return _serializar_empresa(row)


@app.delete("/api/empresas/{empresa_id}")
def excluir_empresa(empresa_id: int):
    conn = obter_conexao()
    try:
        atual = conn.execute(
            "SELECT id FROM empresas_recorrentes WHERE id = ?",
            (empresa_id,),
        ).fetchone()
        if not atual:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        conn.execute("DELETE FROM empresas_recorrentes WHERE id = ?", (empresa_id,))
        conn.commit()
    finally:
        conn.close()

    criar_backup_diario()
    return {"excluida": True, "id": empresa_id}


@app.get("/api/empresas/{empresa_id}/grade")
def obter_grade_empresa(empresa_id: int, mes: Optional[str] = Query(default=None)):
    mes_base = mes or hoje_iso()[:7]
    ano, mes_num = validar_mes_iso(mes_base)
    _, num_dias = calendar.monthrange(ano, mes_num)
    inicio = f"{ano:04d}-{mes_num:02d}-01"
    fim = f"{ano:04d}-{mes_num:02d}-{num_dias:02d}"

    conn = obter_conexao()
    try:
        emp = conn.execute(
            "SELECT * FROM empresas_recorrentes WHERE id = ?",
            (empresa_id,),
        ).fetchone()
        if not emp:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")

        rows = conn.execute(
            """
            SELECT * FROM cronogramas_diarios
            WHERE empresa_id = ? AND data BETWEEN ? AND ?
            """,
            (empresa_id, inicio, fim),
        ).fetchall()
    finally:
        conn.close()

    mapa = {r["data"]: r for r in rows}
    dias = []
    for dia in range(1, num_dias + 1):
        d_obj = date(ano, mes_num, dia)
        d_iso = d_obj.isoformat()
        reg = mapa.get(d_iso)
        dias.append(
            {
                "dia": dia,
                "data": d_iso,
                "dia_semana": DIAS_SEMANA_CURTO[d_obj.weekday()],
                "quantidade": reg["quantidade"] if reg else None,
                "sem_entrega": bool(reg["sem_entrega"]) if reg else False,
                "concluida": bool(reg["concluida"]) if reg else False,
            }
        )

    return {
        "empresa": _serializar_empresa(emp),
        "mes": mes_base,
        "mes_label": f"{MESES_PT[mes_num]} / {ano}",
        "dias": dias,
    }


@app.put("/api/empresas/{empresa_id}/grade/{data_str}")
def salvar_dia_grade_empresa(empresa_id: int, data_str: str, payload: CronogramaDiaPayload):
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        emp = conn.execute(
            "SELECT id FROM empresas_recorrentes WHERE id = ?",
            (empresa_id,),
        ).fetchone()
        if not emp:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")

        if payload.limpar:
            conn.execute(
                "DELETE FROM cronogramas_diarios WHERE empresa_id = ? AND data = ?",
                (empresa_id, data_str),
            )
        else:
            atual = conn.execute(
                "SELECT * FROM cronogramas_diarios WHERE empresa_id = ? AND data = ?",
                (empresa_id, data_str),
            ).fetchone()

            if (payload.concluida is not None or payload.pronta is not None) and payload.quantidade is None and not payload.sem_entrega and atual:
                qtd = atual["quantidade"]
                sem_ent = atual["sem_entrega"]
                conc = (1 if payload.concluida else 0) if payload.concluida is not None else atual["concluida"]
                pronta_atual = atual["pronta"] if "pronta" in atual.keys() else 0
                pronta_val = (1 if payload.pronta else 0) if payload.pronta is not None else (1 if conc else pronta_atual)
            else:
                sem_ent = 1 if payload.sem_entrega else 0
                qtd = None if sem_ent else payload.quantidade
                if not sem_ent and (qtd is None or qtd <= 0):
                    raise HTTPException(
                        status_code=400,
                        detail="Informe a quantidade ou marque como NÃO.",
                    )
                conc = (
                    (1 if payload.concluida else 0)
                    if payload.concluida is not None
                    else (atual["concluida"] if atual else 0)
                )
                pronta_atual = atual["pronta"] if (atual and "pronta" in atual.keys()) else 0
                pronta_val = (
                    (1 if payload.pronta else 0)
                    if payload.pronta is not None
                    else (1 if conc else pronta_atual)
                )

            conn.execute(
                """
                INSERT INTO cronogramas_diarios (empresa_id, data, quantidade, sem_entrega, pronta, concluida, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(empresa_id, data) DO UPDATE SET
                    quantidade = excluded.quantidade,
                    sem_entrega = excluded.sem_entrega,
                    pronta = excluded.pronta,
                    concluida = excluded.concluida,
                    updated_at = excluded.updated_at
                """,
                (empresa_id, data_str, qtd, sem_ent, pronta_val, conc, agora_iso()),
            )
        conn.commit()
    finally:
        conn.close()

    criar_backup_diario()
    return {"salvo": True, "empresa_id": empresa_id, "data": data_str}


@app.post("/api/empresas/{empresa_id}/grade/lote")
def salvar_lote_grade_empresa(empresa_id: int, payload: CronogramaLotePayload):
    ano, mes_num = validar_mes_iso(payload.mes)
    _, num_dias = calendar.monthrange(ano, mes_num)

    conn = obter_conexao()
    try:
        emp = conn.execute(
            "SELECT id FROM empresas_recorrentes WHERE id = ?",
            (empresa_id,),
        ).fetchone()
        if not emp:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")

        agora = agora_iso()
        aplicados = 0
        for item in payload.dias:
            if item.dia > num_dias:
                continue
            d_iso = f"{ano:04d}-{mes_num:02d}-{item.dia:02d}"
            sem_ent = 1 if item.sem_entrega else 0
            qtd = None if sem_ent else item.quantidade
            if not sem_ent and (qtd is None or qtd <= 0):
                continue
            conn.execute(
                """
                INSERT INTO cronogramas_diarios (empresa_id, data, quantidade, sem_entrega, concluida, updated_at)
                VALUES (?, ?, ?, ?, 0, ?)
                ON CONFLICT(empresa_id, data) DO UPDATE SET
                    quantidade = excluded.quantidade,
                    sem_entrega = excluded.sem_entrega,
                    updated_at = excluded.updated_at
                """,
                (empresa_id, d_iso, qtd, sem_ent, agora),
            )
            aplicados += 1
        conn.commit()
    finally:
        conn.close()

    criar_backup_diario()
    return {"aplicados": aplicados, "mes": payload.mes}


@app.post("/api/ia/ler-talao")
async def ler_foto_talao_ia(
    file: UploadFile = File(...),
    data: str = Form(default_factory=hoje_iso),
):
    validar_data_iso(data)
    conteudo = await file.read()
    if not conteudo:
        raise HTTPException(status_code=400, detail="Envie uma imagem válida do talão.")
    try:
        return modulo_ia.ler_foto_talao(conteudo, data)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Não foi possível ler o talão com o Gemini: {exc}",
        ) from exc


@app.post("/api/ia/ler-cronograma")
async def ler_foto_cronograma_ia(file: UploadFile = File(...)):
    conteudo = await file.read()
    if not conteudo:
        raise HTTPException(status_code=400, detail="Envie uma imagem válida do bilhete.")
    try:
        return modulo_ia.ler_foto_cronograma(conteudo)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Não foi possível ler o cronograma com o Gemini: {exc}",
        ) from exc


# ---------------------------------------------------------------------------
# Rotas — Perfis de Acesso (Produção / Patroa), Alarme e Conferência
# ---------------------------------------------------------------------------

def _carregar_config_sistema(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM config_sistema WHERE id = 1").fetchone()
    if not row:
        return {
            "horarios_alarme": list(SISTEMA_CONFIG_PADRAO["horarios_alarme"]),
            "alarme_ativo": True,
            "alarme_som": True,
            "aviso_antecedencia_min": 30,
            "pin_padrao": True,
        }
    try:
        horarios = json.loads(row["horarios_alarme_json"] or '["09:00"]')
        if not isinstance(horarios, list):
            horarios = ["09:00"]
    except json.JSONDecodeError:
        horarios = ["09:00"]
    return {
        "horarios_alarme": sorted({h.strip() for h in horarios if re.fullmatch(r"\d{2}:\d{2}", str(h).strip())}),
        "alarme_ativo": bool(row["alarme_ativo"]),
        "alarme_som": bool(row["alarme_som"]),
        "aviso_antecedencia_min": int(row["aviso_antecedencia_min"] or 30),
        "pin_padrao": row["pin_patroa"] == SISTEMA_CONFIG_PADRAO["pin_patroa"],
    }


@app.get("/api/sistema/config")
def obter_config_sistema():
    conn = obter_conexao()
    try:
        return _carregar_config_sistema(conn)
    finally:
        conn.close()


@app.put("/api/sistema/config")
def atualizar_config_sistema(payload: SistemaConfigUpdate):
    horarios_limpos = sorted(
        {h.strip() for h in payload.horarios_alarme if re.fullmatch(r"\d{2}:\d{2}", h.strip())}
    )
    if not horarios_limpos:
        horarios_limpos = ["09:00"]

    conn = obter_conexao()
    try:
        conn.execute(
            """
            UPDATE config_sistema
            SET horarios_alarme_json = ?, alarme_ativo = ?, alarme_som = ?,
                aviso_antecedencia_min = ?, atualizado_em = ?
            WHERE id = 1
            """,
            (
                json.dumps(horarios_limpos),
                1 if payload.alarme_ativo else 0,
                1 if payload.alarme_som else 0,
                payload.aviso_antecedencia_min,
                agora_iso(),
            ),
        )
        conn.commit()
        cfg = _carregar_config_sistema(conn)
    finally:
        conn.close()

    criar_backup_diario()
    return cfg


@app.post("/api/perfil/validar-patroa")
def validar_pin_patroa(payload: ValidarPinRequest):
    conn = obter_conexao()
    try:
        row = conn.execute("SELECT pin_patroa FROM config_sistema WHERE id = 1").fetchone()
        pin_real = row["pin_patroa"] if row else SISTEMA_CONFIG_PADRAO["pin_patroa"]
    finally:
        conn.close()

    if payload.pin.strip() != pin_real:
        raise HTTPException(status_code=403, detail="PIN incorreto.")
    return {"autorizado": True, "perfil": "patroa"}


@app.put("/api/perfil/alterar-pin")
def alterar_pin_patroa(payload: AlterarPinRequest):
    pin_novo = payload.pin_novo.strip()
    if not pin_novo.isdigit() or not (4 <= len(pin_novo) <= 8):
        raise HTTPException(status_code=400, detail="O novo PIN deve ter de 4 a 8 números.")

    conn = obter_conexao()
    try:
        row = conn.execute("SELECT pin_patroa FROM config_sistema WHERE id = 1").fetchone()
        pin_real = row["pin_patroa"] if row else SISTEMA_CONFIG_PADRAO["pin_patroa"]
        if payload.pin_atual.strip() != pin_real:
            raise HTTPException(status_code=403, detail="PIN atual incorreto.")
        conn.execute(
            "UPDATE config_sistema SET pin_patroa = ?, atualizado_em = ? WHERE id = 1",
            (pin_novo, agora_iso()),
        )
        conn.commit()
    finally:
        conn.close()

    criar_backup_diario()
    return {"alterado": True}


@app.get("/api/conferencia/{data_str}")
def obter_conferencia_dia(data_str: str):
    """Retorna o checklist unificado de conferência (Encomendas prioritárias por horário + Lista de Produção)."""
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        producao = carregar_producao_dia(conn, data_str)
        todas_enc = _carregar_encomendas_unificadas(conn, data_str)
    finally:
        conn.close()

    encomendas_conf = [
        e for e in todas_enc if (e["data"] == data_str) or (e["atrasada"] and not e["concluida"])
    ]
    enc_prontas = sum(1 for e in encomendas_conf if e["pronta"] or e["concluida"])
    enc_pendentes = len(encomendas_conf) - enc_prontas

    return {
        "data": data_str,
        "encomendas": encomendas_conf,
        "producao": producao["itens"],
        "totais": {
            "encomendas_total": len(encomendas_conf),
            "encomendas_prontas": enc_prontas,
            "encomendas_pendentes": enc_pendentes,
            "producao_total": producao["totais"]["produtos_selecionados"],
            "producao_prontos": producao["totais"]["produtos_prontos"],
        },
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=8000, app_dir=str(Path(__file__).resolve().parent))
