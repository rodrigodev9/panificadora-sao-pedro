from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
DADOS_DIR = BASE_DIR / "dados"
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

            CREATE INDEX IF NOT EXISTS idx_producao_diaria_data
                ON producao_diaria(data);

            CREATE INDEX IF NOT EXISTS idx_fornadas_data_produto
                ON fornadas(data, produto_id);
            """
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


def serializar_produto(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "nome": row["nome"],
        "categoria": row["categoria"],
        "modo_padrao": row["modo_padrao"],
        "unidades_por_tela": row["unidades_por_tela"],
        "ativo": bool(row["ativo"]),
        "ordem": row["ordem"],
    }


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
            pd.updated_at,
            p.*
        FROM producao_diaria pd
        JOIN produtos p ON p.id = pd.produto_id
        WHERE pd.data = ?
        ORDER BY p.ordem ASC, p.nome ASC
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

    for row in registros_dia:
        fornadas_item = fornadas_por_produto.get(row["id"], [])
        soma_unidades = row["total_unidades"]
        soma_telas = row["qtd_telas"]
        soma_soltos = row["qtd_soltos"]

        if soma_unidades > 0:
            produtos_lancados += 1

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


# ---------------------------------------------------------------------------
# Aplicação FastAPI
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app: FastAPI):
    inicializar_banco()
    yield


app = FastAPI(
    title="Panificadora São Pedro — Controle de Produção",
    version="1.0.0",
    lifespan=lifespan,
)

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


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


# ---------------------------------------------------------------------------
# Rotas — Produção Diária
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
        prod = conn.execute("SELECT id FROM produtos WHERE id = ?", (payload.produto_id,)).fetchone()
        if not prod:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")

        registro = conn.execute(
            "SELECT id, total_unidades FROM producao_diaria WHERE data = ? AND produto_id = ?",
            (data_str, payload.produto_id),
        ).fetchone()

        if registro:
            if registro["total_unidades"] > 0 and not payload.forcar_remocao:
                raise HTTPException(
                    status_code=409,
                    detail="Este produto já possui fornadas lançadas hoje. Zere as fornadas ou confirme a remoção.",
                )

            conn.execute(
                "DELETE FROM fornadas WHERE data = ? AND produto_id = ?",
                (data_str, payload.produto_id),
            )
            conn.execute(
                "DELETE FROM producao_diaria WHERE data = ? AND produto_id = ?",
                (data_str, payload.produto_id),
            )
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
    return {"data": data_str, "produto_id": payload.produto_id, "selecionado": selecionado}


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
        atualizada = conn.execute("SELECT * FROM fornadas WHERE id = ?", (fornada_id,)).fetchone()
        producao_atualizada = carregar_producao_dia(conn, atual["data"])
    finally:
        conn.close()

    criar_backup_diario()
    return {
        "fornada": serializar_fornada(atualizada),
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
        conn.execute("DELETE FROM fornadas WHERE id = ?", (fornada_id,))
        sincronizar_producao_diaria(conn, data_str, produto_id)
        conn.commit()
        producao_atualizada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {"excluida_id": fornada_id, "producao": producao_atualizada}


@app.delete("/api/producao/{data_str}/produtos/{produto_id}/fornadas")
def zerar_fornadas_produto(data_str: str, produto_id: str):
    validar_data_iso(data_str)
    conn = obter_conexao()
    try:
        conn.execute(
            "DELETE FROM fornadas WHERE data = ? AND produto_id = ?",
            (data_str, produto_id),
        )
        sincronizar_producao_diaria(conn, data_str, produto_id)
        conn.commit()
        producao_atualizada = carregar_producao_dia(conn, data_str)
    finally:
        conn.close()

    criar_backup_diario()
    return {"zerado": True, "producao": producao_atualizada}


# ---------------------------------------------------------------------------
# Rotas — Resumo e Backups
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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=8000, app_dir=str(Path(__file__).resolve().parent))
