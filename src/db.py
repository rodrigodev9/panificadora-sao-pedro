from __future__ import annotations

import calendar
import json
import os
import re
import sqlite3
import time
import unicodedata
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import HTTPException

BASE_DIR = Path(__file__).resolve().parent.parent
DADOS_DIR = BASE_DIR / "dados"
FOTOS_DIR = DADOS_DIR / "fotos_produtos"
DB_PATH = DADOS_DIR / "padaria.db"
CATALOGO_JSON_PATH = DADOS_DIR / "catalogo_base.json"
BACKUPS_DIR = BASE_DIR / "backups"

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

SISTEMA_CONFIG_PADRAO = {
    "pin_patroa": "1234",
    "horarios_alarme": ["09:00"],
    "alarme_ativo": True,
    "alarme_som": True,
    "aviso_antecedencia_min": 30,
}


# ---------------------------------------------------------------------------
# Utilitários Compartilhados
# ---------------------------------------------------------------------------

def agora_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def hoje_iso() -> str:
    return date.today().isoformat()


def gerar_id_numerico() -> int:
    return int(time.time() * 1000) + int(uuid.uuid4().int % 997)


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


def normalizar_horario_ordem(horario: str) -> str:
    txt = (horario or "").strip().lower()
    if not txt:
        return "99:99"
    m = re.match(r"^(\d{1,2})(?::|h)?(\d{2})?", txt)
    if not m:
        return "98:00"
    return f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"


def classificar_urgencia_entrega(
    data_item: str,
    horario_item: str,
    concluida: bool,
    pronta: bool,
    data_ref: str,
) -> tuple[str, bool, Optional[int]]:
    """Prioridade automática calculada estritamente pela Data + Horário de retirada."""
    hoje_real = hoje_iso()
    agora_dt = datetime.now()
    hora_norm = normalizar_horario_ordem(horario_item)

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


def chave_ordem_entrega(item: dict[str, Any]) -> tuple:
    concluida_peso = 1 if item["concluida"] else 0
    atrasada_peso = 0 if item.get("atrasada") else 1
    hora_norm = normalizar_horario_ordem(item.get("horario", ""))
    pronta_peso = 1 if item.get("pronta") else 0
    return (
        concluida_peso,
        atrasada_peso,
        item["data"],
        hora_norm,
        pronta_peso,
        item["nome"].lower(),
    )


def carregar_catalogo_base_json() -> list[dict[str, Any]]:
    if not CATALOGO_JSON_PATH.exists():
        return []
    with CATALOGO_JSON_PATH.open("r", encoding="utf-8") as arq:
        catalogo = json.load(arq)
    return list(catalogo.get("produtos", []))


# ---------------------------------------------------------------------------
# Classe Base (Analytics, Undo e Regras Comuns)
# ---------------------------------------------------------------------------

class PadariaStoreBase:
    backend_nome: str = "base"

    def __init__(self) -> None:
        self._undo_store: dict[str, dict[str, Any]] = {}
        self._max_undo = 60

    def info_conexao(self) -> dict[str, Any]:
        return {"backend": self.backend_nome}

    def _registrar_undo(self, snapshot: dict[str, Any], descricao: str) -> str:
        undo_id = uuid.uuid4().hex[:12]
        self._undo_store[undo_id] = {
            "descricao": descricao,
            "snapshot": snapshot,
            "criado_em": agora_iso(),
        }
        if len(self._undo_store) > self._max_undo:
            mais_antigo = next(iter(self._undo_store))
            self._undo_store.pop(mais_antigo, None)
        return undo_id

    def desfazer_acao(self, undo_id: str) -> dict[str, Any]:
        registro = self._undo_store.pop(undo_id, None)
        if not registro:
            raise HTTPException(status_code=404, detail="Ação já desfeita ou expirada.")
        data_str = self._restaurar_snapshot_dia(registro["snapshot"])
        return {
            "desfeito": True,
            "descricao": registro["descricao"],
            "data": data_str,
            "producao": self.carregar_producao_dia(data_str),
        }

    def listar_produtos_filtrados(
        self,
        busca: str = "",
        categoria: str = "",
        incluir_inativos: bool = False,
    ) -> dict[str, Any]:
        todos = self.listar_todos_produtos()
        todos.sort(key=lambda p: (p.get("ordem", 0), p["nome"].lower()))

        cat_ordem: dict[str, int] = {}
        for p in todos:
            c = p["categoria"]
            if c not in cat_ordem:
                cat_ordem[c] = p.get("ordem", 0)
        categorias = sorted(cat_ordem.keys(), key=lambda c: (cat_ordem[c], c.lower()))

        produtos = todos
        if not incluir_inativos:
            produtos = [p for p in produtos if p["ativo"]]
        if categoria.strip():
            cat_alvo = categoria.strip()
            produtos = [p for p in produtos if p["categoria"] == cat_alvo]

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

        return {"categorias": categorias, "produtos": produtos}

    def calcular_estatisticas(self, mes_str: str, data_ref_str: str) -> dict[str, Any]:
        ano, mes = validar_mes_iso(mes_str)
        data_ref = validar_data_iso(data_ref_str)
        _, num_dias_mes = calendar.monthrange(ano, mes)
        inicio_mes = f"{ano:04d}-{mes:02d}-01"
        fim_mes = f"{ano:04d}-{mes:02d}-{num_dias_mes:02d}"

        produtos_map = {p["id"]: p for p in self.listar_todos_produtos()}
        todas_pd = [
            r for r in self._listar_producao_diaria_bruta() if int(r.get("total_unidades") or 0) > 0
        ]
        fornadas_mes = self._listar_fornadas_brutas(inicio_mes, fim_mes)

        # 1. Mapa de calor do mês
        mapa_por_data: dict[str, list[int]] = {}
        for r in todas_pd:
            dt = r["data"]
            if inicio_mes <= dt <= fim_mes:
                par = mapa_por_data.setdefault(dt, [0, 0])
                par[0] += int(r.get("total_unidades") or 0)
                par[1] += int(r.get("qtd_telas") or 0)

        pico_mes = max((v[0] for v in mapa_por_data.values()), default=0)
        primeiro_weekday = date(ano, mes, 1).weekday()
        mapa_calor = []
        total_un_mes = 0
        total_telas_mes = 0
        dias_com_producao = 0

        for dia in range(1, num_dias_mes + 1):
            d_obj = date(ano, mes, dia)
            d_iso = d_obj.isoformat()
            un, telas = mapa_por_data.get(d_iso, [0, 0])
            if un > 0:
                dias_com_producao += 1
                total_un_mes += un
                total_telas_mes += telas

            if un <= 0 or pico_mes <= 0:
                nivel = 0
            else:
                ratio = un / pico_mes
                nivel = 1 if ratio <= 0.25 else 2 if ratio <= 0.50 else 3 if ratio <= 0.75 else 4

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

        # 2. Volume acumulado e média por dia da semana
        soma_por_data_hist: dict[str, int] = {}
        for r in todas_pd:
            soma_por_data_hist[r["data"]] = soma_por_data_hist.get(r["data"], 0) + int(
                r.get("total_unidades") or 0
            )

        soma_wd = [0] * 7
        cont_wd = [0] * 7
        for dt, un in soma_por_data_hist.items():
            try:
                wd = date.fromisoformat(dt).weekday()
            except ValueError:
                continue
            soma_wd[wd] += un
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

        # 3. Média histórica para o dia da semana atual
        wd_ref = data_ref.weekday()
        prod_wd: dict[str, dict[str, Any]] = {}
        for r in todas_pd:
            try:
                if date.fromisoformat(r["data"]).weekday() != wd_ref:
                    continue
            except ValueError:
                continue
            pid = r["produto_id"]
            prod = produtos_map.get(pid)
            if not prod:
                continue
            entry = prod_wd.setdefault(
                pid, {"produto_id": pid, "nome": prod["nome"], "soma": 0, "dias": 0}
            )
            entry["soma"] += int(r.get("total_unidades") or 0)
            entry["dias"] += 1

        por_produto_wd = sorted(
            [
                {
                    "produto_id": v["produto_id"],
                    "nome": v["nome"],
                    "media_unidades": round(v["soma"] / v["dias"]),
                    "dias_base": v["dias"],
                }
                for v in prod_wd.values()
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

        # 4. Ranking + Frequência no mês + Tendência
        dt_fim_rec = data_ref.isoformat()
        dt_ini_rec = (data_ref - timedelta(days=13)).isoformat()
        dt_fim_ant = (data_ref - timedelta(days=14)).isoformat()
        dt_ini_ant = (data_ref - timedelta(days=27)).isoformat()

        rank_acc: dict[str, dict[str, Any]] = {}
        mapa_rec: dict[str, int] = {}
        mapa_ant: dict[str, int] = {}

        for r in todas_pd:
            pid = r["produto_id"]
            dt = r["data"]
            un = int(r.get("total_unidades") or 0)
            telas = int(r.get("qtd_telas") or 0)

            if dt_ini_rec <= dt <= dt_fim_rec:
                mapa_rec[pid] = mapa_rec.get(pid, 0) + un
            elif dt_ini_ant <= dt <= dt_fim_ant:
                mapa_ant[pid] = mapa_ant.get(pid, 0) + un

            if inicio_mes <= dt <= fim_mes:
                prod = produtos_map.get(pid)
                if not prod:
                    continue
                acc = rank_acc.setdefault(
                    pid,
                    {
                        "produto_id": pid,
                        "nome": prod["nome"],
                        "categoria": prod["categoria"],
                        "total_unidades": 0,
                        "total_telas": 0,
                        "dias": set(),
                    },
                )
                acc["total_unidades"] += un
                acc["total_telas"] += telas
                acc["dias"].add(dt)

        ranking_produtos = []
        for pid, acc in sorted(
            rank_acc.items(), key=lambda kv: (-kv[1]["total_unidades"], kv[1]["nome"])
        ):
            recente = mapa_rec.get(pid, 0)
            anterior = mapa_ant.get(pid, 0)
            if anterior == 0:
                tendencia, variacao_pct = "estavel", 0
            else:
                variacao_pct = round(((recente - anterior) / anterior) * 100)
                tendencia = (
                    "subindo"
                    if variacao_pct >= 10
                    else "caindo"
                    if variacao_pct <= -10
                    else "estavel"
                )
            ranking_produtos.append(
                {
                    "produto_id": pid,
                    "nome": acc["nome"],
                    "categoria": acc["categoria"],
                    "total_unidades": acc["total_unidades"],
                    "total_telas": acc["total_telas"],
                    "frequencia_dias_mes": len(acc["dias"]),
                    "tendencia": tendencia,
                    "variacao_pct": variacao_pct,
                }
            )

        # 5. Balcão vs Encomenda
        balcao_un = sum(
            int(f.get("total_unidades") or 0)
            for f in fornadas_mes
            if f.get("origem", "balcao") == "balcao"
        )
        encomenda_un = sum(
            int(f.get("total_unidades") or 0)
            for f in fornadas_mes
            if f.get("origem") == "encomenda"
        )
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
                "media_por_dia_ativo": round(total_un_mes / dias_com_producao)
                if dias_com_producao > 0
                else 0,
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
# Implementação 1: SQLite Local (Fallback Automático + Backups Rotativos)
# ---------------------------------------------------------------------------

class SQLiteStore(PadariaStoreBase):
    backend_nome = "sqlite"

    def __init__(self, db_path: Path = DB_PATH) -> None:
        super().__init__()
        self.db_path = db_path

    def info_conexao(self) -> dict[str, Any]:
        return {
            "backend": "sqlite",
            "detalhe": str(self.db_path.relative_to(BASE_DIR))
            if self.db_path.is_relative_to(BASE_DIR)
            else str(self.db_path),
            "backups_locais": True,
        }

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def criar_backup_diario(self, max_backups: int = MAX_BACKUPS_DIARIOS) -> Optional[Path]:
        if not self.db_path.exists():
            return None
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        destino = BACKUPS_DIR / f"padaria_{hoje_iso()}.db"
        temporario = BACKUPS_DIR / f".padaria_{hoje_iso()}.db.tmp"
        src_conn = sqlite3.connect(self.db_path, timeout=15)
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

    def inicializar(self) -> None:
        conn = self._conn()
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
                    pronta INTEGER NOT NULL DEFAULT 0,
                    concluida INTEGER NOT NULL DEFAULT 0,
                    criado_em TEXT NOT NULL,
                    atualizado_em TEXT NOT NULL
                );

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
                    pronta INTEGER NOT NULL DEFAULT 0,
                    concluida INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (empresa_id) REFERENCES empresas_recorrentes(id) ON DELETE CASCADE
                );

                CREATE UNIQUE INDEX IF NOT EXISTS uq_cronogramas_empresa_data
                    ON cronogramas_diarios(empresa_id, data);

                CREATE TABLE IF NOT EXISTS config_sistema (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    pin_patroa TEXT NOT NULL DEFAULT '1234',
                    horarios_alarme_json TEXT NOT NULL DEFAULT '["09:00"]',
                    alarme_ativo INTEGER NOT NULL DEFAULT 1,
                    alarme_som INTEGER NOT NULL DEFAULT 1,
                    aviso_antecedencia_min INTEGER NOT NULL DEFAULT 30,
                    atualizado_em TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_producao_diaria_data ON producao_diaria(data);
                CREATE INDEX IF NOT EXISTS idx_fornadas_data_produto ON fornadas(data, produto_id);
                CREATE INDEX IF NOT EXISTS idx_encomendas_avulsas_data ON encomendas_avulsas(data);
                CREATE INDEX IF NOT EXISTS idx_cronogramas_data ON cronogramas_diarios(data);
                """
            )

            # Migrações seguras em bancos já existentes
            for tbl, col, ddl in [
                ("produtos", "foto_url", "TEXT"),
                ("config_ia", "foto_url", "TEXT"),
                ("producao_diaria", "pronto", "INTEGER NOT NULL DEFAULT 0"),
                ("encomendas_avulsas", "pronta", "INTEGER NOT NULL DEFAULT 0"),
                ("cronogramas_diarios", "pronta", "INTEGER NOT NULL DEFAULT 0"),
            ]:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if col not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")

            agora = agora_iso()
            conn.execute(
                """
                INSERT OR IGNORE INTO config_ia (id, nome, papel, personalidade, atualizado_em)
                VALUES (1, ?, ?, ?, ?)
                """,
                (
                    IA_CONFIG_PADRAO["nome"],
                    IA_CONFIG_PADRAO["papel"],
                    IA_CONFIG_PADRAO["personalidade"],
                    agora,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO config_sistema
                    (id, pin_patroa, horarios_alarme_json, alarme_ativo, alarme_som, aviso_antecedencia_min, atualizado_em)
                VALUES (1, ?, ?, 1, 1, ?, ?)
                """,
                (
                    SISTEMA_CONFIG_PADRAO["pin_patroa"],
                    json.dumps(SISTEMA_CONFIG_PADRAO["horarios_alarme"]),
                    SISTEMA_CONFIG_PADRAO["aviso_antecedencia_min"],
                    agora,
                ),
            )

            if conn.execute("SELECT COUNT(*) FROM produtos").fetchone()[0] == 0:
                for idx, item in enumerate(carregar_catalogo_base_json()):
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
        self.criar_backup_diario()

    @staticmethod
    def _ser_prod(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": r["id"],
            "nome": r["nome"],
            "categoria": r["categoria"],
            "modo_padrao": r["modo_padrao"],
            "unidades_por_tela": r["unidades_por_tela"],
            "foto_url": r["foto_url"] if "foto_url" in r.keys() else None,
            "ativo": bool(r["ativo"]),
            "ordem": r["ordem"],
        }

    @staticmethod
    def _ser_forn(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": r["id"],
            "data": r["data"],
            "produto_id": r["produto_id"],
            "modo": r["modo"],
            "qtd_telas": r["qtd_telas"],
            "unidades_por_tela": r["unidades_por_tela"],
            "soltos": r["soltos"],
            "total_unidades": r["total_unidades"],
            "origem": r["origem"],
            "criado_em": r["criado_em"],
        }

    def _sync_pd(self, conn: sqlite3.Connection, data_str: str, produto_id: str) -> None:
        rows = conn.execute(
            "SELECT qtd_telas, unidades_por_tela, soltos, total_unidades FROM fornadas WHERE data = ? AND produto_id = ? ORDER BY id ASC",
            (data_str, produto_id),
        ).fetchall()
        soma_telas = sum(r["qtd_telas"] for r in rows)
        soma_soltos = sum(r["soltos"] for r in rows)
        soma_unidades = sum(r["total_unidades"] for r in rows)
        ultimo_un_tela = next(
            (r["unidades_por_tela"] for r in reversed(rows) if r["unidades_por_tela"]),
            None,
        )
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
            (data_str, produto_id, soma_telas, ultimo_un_tela, soma_soltos, soma_unidades, agora_iso()),
        )

    def _capturar_snapshot_dia(self, conn: sqlite3.Connection, data_str: str) -> dict[str, Any]:
        return {
            "data": data_str,
            "producao_diaria": [
                dict(r)
                for r in conn.execute("SELECT * FROM producao_diaria WHERE data = ?", (data_str,)).fetchall()
            ],
            "fornadas": [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM fornadas WHERE data = ? ORDER BY id ASC", (data_str,)
                ).fetchall()
            ],
        }

    def _restaurar_snapshot_dia(self, snapshot: dict[str, Any]) -> str:
        data_str = snapshot["data"]
        conn = self._conn()
        try:
            conn.execute("DELETE FROM fornadas WHERE data = ?", (data_str,))
            conn.execute("DELETE FROM producao_diaria WHERE data = ?", (data_str,))
            for r in snapshot["producao_diaria"]:
                conn.execute(
                    """
                    INSERT INTO producao_diaria
                        (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, pronto, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        r["data"],
                        r["produto_id"],
                        r["qtd_telas"],
                        r["un_por_tela"],
                        r["qtd_soltos"],
                        r["total_unidades"],
                        r.get("pronto", 0),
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
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()
        return data_str

    # --- Produtos ---
    def listar_todos_produtos(self) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute("SELECT * FROM produtos ORDER BY ordem ASC, nome ASC").fetchall()
            return [self._ser_prod(r) for r in rows]
        finally:
            conn.close()

    def criar_produto(self, nome: str, categoria: str, modo_padrao: str, unidades_por_tela: Optional[int], ativo: bool) -> dict[str, Any]:
        conn = self._conn()
        try:
            base_id = gerar_slug(nome)
            pid = base_id
            contador = 2
            while conn.execute("SELECT 1 FROM produtos WHERE id = ?", (pid,)).fetchone():
                pid = f"{base_id}-{contador}"
                contador += 1
            max_ordem = conn.execute("SELECT COALESCE(MAX(ordem), 0) FROM produtos").fetchone()[0]
            agora = agora_iso()
            conn.execute(
                """
                INSERT INTO produtos
                    (id, nome, categoria, modo_padrao, unidades_por_tela, ativo, ordem, criado_em, atualizado_em)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, nome, categoria, modo_padrao, unidades_por_tela, 1 if ativo else 0, max_ordem + 1, agora, agora),
            )
            conn.commit()
            criado = conn.execute("SELECT * FROM produtos WHERE id = ?", (pid,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_prod(criado)

    def atualizar_produto(
        self,
        produto_id: str,
        nome: Optional[str],
        categoria: Optional[str],
        modo_padrao: Optional[str],
        unidades_por_tela: Optional[int],
        limpar_unidades_por_tela: bool,
        ativo: Optional[bool],
    ) -> dict[str, Any]:
        conn = self._conn()
        try:
            atual = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
            if not atual:
                raise HTTPException(status_code=404, detail="Produto não encontrado.")
            n = nome.strip() if nome is not None else atual["nome"]
            c = categoria.strip() if categoria is not None else atual["categoria"]
            if not n or not c:
                raise HTTPException(status_code=400, detail="Nome e categoria não podem ficar vazios.")
            mp = modo_padrao if modo_padrao is not None else atual["modo_padrao"]
            un_t = None if limpar_unidades_por_tela else (unidades_por_tela if unidades_por_tela is not None else atual["unidades_por_tela"])
            at = (1 if ativo else 0) if ativo is not None else atual["ativo"]
            conn.execute(
                "UPDATE produtos SET nome=?, categoria=?, modo_padrao=?, unidades_por_tela=?, ativo=?, atualizado_em=? WHERE id=?",
                (n, c, mp, un_t, at, agora_iso(), produto_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_prod(row)

    def atualizar_foto_produto(self, produto_id: str, nova_url: Optional[str]) -> tuple[dict[str, Any], Optional[str]]:
        conn = self._conn()
        try:
            atual = conn.execute("SELECT id, foto_url FROM produtos WHERE id = ?", (produto_id,)).fetchone()
            if not atual:
                raise HTTPException(status_code=404, detail="Produto não encontrado.")
            antiga = atual["foto_url"]
            conn.execute(
                "UPDATE produtos SET foto_url = ?, atualizado_em = ? WHERE id = ?",
                (nova_url, agora_iso(), produto_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_prod(row), antiga

    def excluir_produto(self, produto_id: str) -> tuple[str, Optional[str]]:
        conn = self._conn()
        try:
            atual = conn.execute("SELECT id, nome, foto_url FROM produtos WHERE id = ?", (produto_id,)).fetchone()
            if not atual:
                raise HTTPException(status_code=404, detail="Produto não encontrado.")
            conn.execute("DELETE FROM produtos WHERE id = ?", (produto_id,))
            conn.commit()
            nome, foto = atual["nome"], atual["foto_url"]
        finally:
            conn.close()
        self.criar_backup_diario()
        return nome, foto

    # --- Produção Diária ---
    def _carregar_producao_conn(self, conn: sqlite3.Connection, data_str: str) -> dict[str, Any]:
        regs = conn.execute(
            """
            SELECT pd.id AS registro_id, pd.qtd_telas, pd.un_por_tela, pd.qtd_soltos,
                   pd.total_unidades, pd.pronto, pd.updated_at, p.*
            FROM producao_diaria pd
            JOIN produtos p ON p.id = pd.produto_id
            WHERE pd.data = ?
            ORDER BY pd.pronto ASC, p.ordem ASC, p.nome ASC
            """,
            (data_str,),
        ).fetchall()
        forns = conn.execute("SELECT * FROM fornadas WHERE data = ? ORDER BY id ASC", (data_str,)).fetchall()
        por_prod: dict[str, list[dict[str, Any]]] = {}
        for r in forns:
            f = self._ser_forn(r)
            por_prod.setdefault(f["produto_id"], []).append(f)

        itens = []
        t_un = t_telas = t_soltos = t_forn = p_lanc = p_pront = 0
        for row in regs:
            f_list = por_prod.get(row["id"], [])
            un = row["total_unidades"]
            telas = row["qtd_telas"]
            soltos = row["qtd_soltos"]
            pronto = bool(row["pronto"])
            if un > 0:
                p_lanc += 1
            if pronto:
                p_pront += 1
            t_un += un
            t_telas += telas
            t_soltos += soltos
            t_forn += len(f_list)
            itens.append(
                {
                    "registro_id": row["registro_id"],
                    "produto": self._ser_prod(row),
                    "total_unidades": un,
                    "total_telas": telas,
                    "un_por_tela": row["un_por_tela"],
                    "total_soltos": soltos,
                    "pronto": pronto,
                    "qtd_fornadas": len(f_list),
                    "updated_at": row["updated_at"],
                    "fornadas": f_list,
                }
            )
        return {
            "data": data_str,
            "totais": {
                "produtos_selecionados": len(itens),
                "produtos_lancados": p_lanc,
                "produtos_prontos": p_pront,
                "total_unidades": t_un,
                "total_telas": t_telas,
                "total_soltos": t_soltos,
                "total_fornadas": t_forn,
            },
            "itens": itens,
        }

    def carregar_producao_dia(self, data_str: str) -> dict[str, Any]:
        conn = self._conn()
        try:
            return self._carregar_producao_conn(conn, data_str)
        finally:
            conn.close()

    def alternar_produto_do_dia(self, data_str: str, produto_id: str, forcar_remocao: bool) -> dict[str, Any]:
        conn = self._conn()
        try:
            prod = conn.execute("SELECT id, nome FROM produtos WHERE id = ?", (produto_id,)).fetchone()
            if not prod:
                raise HTTPException(status_code=404, detail="Produto não encontrado.")
            reg = conn.execute(
                "SELECT id, total_unidades FROM producao_diaria WHERE data = ? AND produto_id = ?",
                (data_str, produto_id),
            ).fetchone()
            undo_id = None
            if reg:
                if reg["total_unidades"] > 0 and not forcar_remocao:
                    raise HTTPException(
                        status_code=409,
                        detail="Este produto já possui fornadas lançadas hoje. Zere as fornadas ou confirme a remoção.",
                    )
                snap = self._capturar_snapshot_dia(conn, data_str)
                conn.execute("DELETE FROM fornadas WHERE data = ? AND produto_id = ?", (data_str, produto_id))
                conn.execute("DELETE FROM producao_diaria WHERE data = ? AND produto_id = ?", (data_str, produto_id))
                undo_id = self._registrar_undo(snap, f"Remoção de {prod['nome']}")
                selecionado = False
            else:
                conn.execute(
                    """
                    INSERT INTO producao_diaria
                        (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, pronto, updated_at)
                    VALUES (?, ?, 0, NULL, 0, 0, 0, ?)
                    """,
                    (data_str, produto_id, agora_iso()),
                )
                selecionado = True
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"data": data_str, "produto_id": produto_id, "selecionado": selecionado, "undo_id": undo_id}

    def remover_produto_do_dia(self, data_str: str, produto_id: str) -> dict[str, Any]:
        conn = self._conn()
        try:
            prod = conn.execute("SELECT nome FROM produtos WHERE id = ?", (produto_id,)).fetchone()
            snap = self._capturar_snapshot_dia(conn, data_str)
            conn.execute("DELETE FROM fornadas WHERE data = ? AND produto_id = ?", (data_str, produto_id))
            conn.execute("DELETE FROM producao_diaria WHERE data = ? AND produto_id = ?", (data_str, produto_id))
            conn.commit()
            undo_id = self._registrar_undo(snap, f"Remoção de {prod['nome'] if prod else produto_id}")
            prod_dia = self._carregar_producao_conn(conn, data_str)
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"removido": True, "produto_id": produto_id, "undo_id": undo_id, "producao": prod_dia}

    def lancar_fornada(
        self,
        data_str: str,
        produto_id: str,
        modo: str,
        qtd_telas: int,
        un_tela: Optional[int],
        soltos: int,
        total_unidades: int,
        salvar_padrao: bool,
        origem: str,
    ) -> dict[str, Any]:
        conn = self._conn()
        try:
            prod = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
            if not prod:
                raise HTTPException(status_code=404, detail="Produto não encontrado.")
            snap = self._capturar_snapshot_dia(conn, data_str)
            agora = agora_iso()
            cur = conn.execute(
                """
                INSERT INTO fornadas
                    (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (data_str, produto_id, modo, qtd_telas, un_tela, soltos, total_unidades, origem, agora),
            )
            self._sync_pd(conn, data_str, produto_id)
            if salvar_padrao and modo == "tela" and un_tela:
                conn.execute(
                    "UPDATE produtos SET unidades_por_tela = ?, modo_padrao = 'tela', atualizado_em = ? WHERE id = ?",
                    (un_tela, agora, produto_id),
                )
            conn.commit()
            undo_id = self._registrar_undo(snap, f"Lançamento em {prod['nome']}")
            frow = conn.execute("SELECT * FROM fornadas WHERE id = ?", (cur.lastrowid,)).fetchone()
            prod_dia = self._carregar_producao_conn(conn, data_str)
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"fornada": self._ser_forn(frow), "undo_id": undo_id, "producao": prod_dia}

    def editar_fornada(
        self,
        fornada_id: str,
        modo: str,
        qtd_telas: int,
        un_tela: Optional[int],
        soltos: int,
        total_unidades: int,
        salvar_padrao: bool,
    ) -> dict[str, Any]:
        conn = self._conn()
        try:
            atual = conn.execute("SELECT * FROM fornadas WHERE id = ?", (fornada_id,)).fetchone()
            if not atual:
                raise HTTPException(status_code=404, detail="Fornada não encontrada.")
            snap = self._capturar_snapshot_dia(conn, atual["data"])
            conn.execute(
                "UPDATE fornadas SET modo=?, qtd_telas=?, unidades_por_tela=?, soltos=?, total_unidades=? WHERE id=?",
                (modo, qtd_telas, un_tela, soltos, total_unidades, fornada_id),
            )
            self._sync_pd(conn, atual["data"], atual["produto_id"])
            if salvar_padrao and modo == "tela" and un_tela:
                conn.execute(
                    "UPDATE produtos SET unidades_por_tela = ?, modo_padrao = 'tela', atualizado_em = ? WHERE id = ?",
                    (un_tela, agora_iso(), atual["produto_id"]),
                )
            conn.commit()
            undo_id = self._registrar_undo(snap, "Edição de fornada")
            frow = conn.execute("SELECT * FROM fornadas WHERE id = ?", (fornada_id,)).fetchone()
            prod_dia = self._carregar_producao_conn(conn, atual["data"])
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"fornada": self._ser_forn(frow), "undo_id": undo_id, "producao": prod_dia}

    def excluir_fornada(self, fornada_id: str) -> dict[str, Any]:
        conn = self._conn()
        try:
            atual = conn.execute("SELECT * FROM fornadas WHERE id = ?", (fornada_id,)).fetchone()
            if not atual:
                raise HTTPException(status_code=404, detail="Fornada não encontrada.")
            snap = self._capturar_snapshot_dia(conn, atual["data"])
            conn.execute("DELETE FROM fornadas WHERE id = ?", (fornada_id,))
            self._sync_pd(conn, atual["data"], atual["produto_id"])
            conn.commit()
            undo_id = self._registrar_undo(snap, "Exclusão de fornada")
            prod_dia = self._carregar_producao_conn(conn, atual["data"])
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"excluida_id": fornada_id, "undo_id": undo_id, "producao": prod_dia}

    def zerar_fornadas_produto(self, data_str: str, produto_id: str) -> dict[str, Any]:
        conn = self._conn()
        try:
            snap = self._capturar_snapshot_dia(conn, data_str)
            conn.execute("DELETE FROM fornadas WHERE data = ? AND produto_id = ?", (data_str, produto_id))
            self._sync_pd(conn, data_str, produto_id)
            conn.commit()
            undo_id = self._registrar_undo(snap, "Zerar produção do item")
            prod_dia = self._carregar_producao_conn(conn, data_str)
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"zerado": True, "undo_id": undo_id, "producao": prod_dia}

    def alternar_pronto_produto(self, data_str: str, produto_id: str, pronto: bool) -> dict[str, Any]:
        conn = self._conn()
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
                (data_str, produto_id, 1 if pronto else 0, agora_iso()),
            )
            conn.commit()
            prod_dia = self._carregar_producao_conn(conn, data_str)
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"pronto": pronto, "producao": prod_dia}

    def executar_acoes_ia(self, data_str: str, acoes_brutas: list[dict[str, Any]]) -> tuple[list[str], Optional[str], dict[str, Any]]:
        conn = self._conn()
        acoes_executadas: list[str] = []
        undo_id = None
        try:
            snap = self._capturar_snapshot_dia(conn, data_str)
            agora = agora_iso()
            mapa_prods = {r["id"]: r for r in conn.execute("SELECT * FROM produtos").fetchall()}

            for acao in acoes_brutas:
                if not isinstance(acao, dict):
                    continue
                tipo = acao.get("tipo")
                pid = acao.get("produto_id")
                if pid not in mapa_prods:
                    continue
                prod = mapa_prods[pid]

                if tipo == "selecionar_produto":
                    conn.execute(
                        "INSERT OR IGNORE INTO producao_diaria (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, pronto, updated_at) VALUES (?, ?, 0, NULL, 0, 0, 0, ?)",
                        (data_str, pid, agora),
                    )
                    acoes_executadas.append(f"Selecionado: {prod['nome']}")
                elif tipo == "remover_produto_dia":
                    conn.execute("DELETE FROM fornadas WHERE data = ? AND produto_id = ?", (data_str, pid))
                    conn.execute("DELETE FROM producao_diaria WHERE data = ? AND produto_id = ?", (data_str, pid))
                    acoes_executadas.append(f"Removido do dia: {prod['nome']}")
                elif tipo == "zerar_produto_dia":
                    conn.execute("DELETE FROM fornadas WHERE data = ? AND produto_id = ?", (data_str, pid))
                    self._sync_pd(conn, data_str, pid)
                    acoes_executadas.append(f"Zerado no dia: {prod['nome']}")
                elif tipo == "lancar_fornada":
                    modo = acao.get("modo") if acao.get("modo") in ("tela", "unidade") else "unidade"
                    qtd_telas = int(acao.get("qtd_telas") or 0)
                    un_tela = int(acao["unidades_por_tela"]) if acao.get("unidades_por_tela") is not None else (prod["unidades_por_tela"] if modo == "tela" else None)
                    soltos = int(acao.get("soltos") or 0)
                    total_un = int(acao.get("total_unidades") or 0)
                    if modo == "tela":
                        if qtd_telas > 0 and (not un_tela or un_tela <= 0):
                            continue
                        total_calc = qtd_telas * (un_tela or 0) + soltos
                        if total_calc <= 0:
                            continue
                        conn.execute(
                            "INSERT INTO fornadas (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em) VALUES (?, ?, 'tela', ?, ?, ?, ?, 'balcao', ?)",
                            (data_str, pid, qtd_telas, un_tela, soltos, total_calc, agora),
                        )
                        if acao.get("salvar_padrao") and un_tela:
                            conn.execute(
                                "UPDATE produtos SET unidades_por_tela = ?, modo_padrao = 'tela', atualizado_em = ? WHERE id = ?",
                                (un_tela, agora, pid),
                            )
                        self._sync_pd(conn, data_str, pid)
                        acoes_executadas.append(f"+{total_calc} un em {prod['nome']} ({qtd_telas} telas)")
                    else:
                        if total_un <= 0:
                            continue
                        conn.execute(
                            "INSERT INTO fornadas (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em) VALUES (?, ?, 'unidade', 0, NULL, 0, ?, 'balcao', ?)",
                            (data_str, pid, total_un, agora),
                        )
                        self._sync_pd(conn, data_str, pid)
                        acoes_executadas.append(f"+{total_un} un em {prod['nome']}")

            if acoes_executadas:
                conn.commit()
                undo_id = self._registrar_undo(snap, "Comando da IA")
            prod_dia = self._carregar_producao_conn(conn, data_str)
        finally:
            conn.close()
        if acoes_executadas:
            self.criar_backup_diario()
        return acoes_executadas, undo_id, prod_dia

    def aplicar_itens_foto(self, data_str: str, itens: list[dict[str, Any]]) -> dict[str, Any]:
        conn = self._conn()
        try:
            snap = self._capturar_snapshot_dia(conn, data_str)
            agora = agora_iso()
            aplicados = 0
            for item in itens:
                pid = item["produto_id"]
                if not conn.execute("SELECT 1 FROM produtos WHERE id = ?", (pid,)).fetchone():
                    continue
                conn.execute(
                    "INSERT OR IGNORE INTO producao_diaria (data, produto_id, qtd_telas, un_por_tela, qtd_soltos, total_unidades, pronto, updated_at) VALUES (?, ?, 0, NULL, 0, 0, 0, ?)",
                    (data_str, pid, agora),
                )
                qtd = item.get("quantidade")
                if qtd and qtd > 0:
                    conn.execute(
                        "INSERT INTO fornadas (data, produto_id, modo, qtd_telas, unidades_por_tela, soltos, total_unidades, origem, criado_em) VALUES (?, ?, 'unidade', 0, NULL, 0, ?, 'balcao', ?)",
                        (data_str, pid, qtd, agora),
                    )
                    self._sync_pd(conn, data_str, pid)
                aplicados += 1
            conn.commit()
            undo_id = self._registrar_undo(snap, f"Aplicar foto ({aplicados} itens)")
            prod_dia = self._carregar_producao_conn(conn, data_str)
        finally:
            conn.close()
        self.criar_backup_diario()
        return {"aplicados": aplicados, "undo_id": undo_id, "producao": prod_dia}

    def _listar_producao_diaria_bruta(self) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM producao_diaria").fetchall()]
        finally:
            conn.close()

    def _listar_fornadas_brutas(self, inicio: str, fim: str) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM fornadas WHERE data BETWEEN ? AND ?", (inicio, fim)
                ).fetchall()
            ]
        finally:
            conn.close()

    # --- Encomendas & Empresas ---
    @staticmethod
    def _ser_avulsa(row: sqlite3.Row, data_ref: str) -> dict[str, Any]:
        try:
            itens = json.loads(row["itens_json"] or "[]")
        except json.JSONDecodeError:
            itens = []
        concluida = bool(row["concluida"])
        pronta = True if concluida else (bool(row["pronta"]) if "pronta" in row.keys() else False)
        urgencia, atrasada, minutos_restantes = classificar_urgencia_entrega(
            row["data"], row["horario"], concluida, pronta, data_ref
        )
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
            "eh_hoje": row["data"] == data_ref,
            "atualizado_em": row["atualizado_em"],
        }

    @staticmethod
    def _ser_emp(row: sqlite3.Row) -> dict[str, Any]:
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

    def listar_encomendas_unificadas(self, data_ref: str, apenas_data: Optional[str] = None) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            if apenas_data:
                av_rows = conn.execute("SELECT * FROM encomendas_avulsas WHERE data = ?", (apenas_data,)).fetchall()
                cr_rows = conn.execute(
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
                av_rows = conn.execute("SELECT * FROM encomendas_avulsas").fetchall()
                lim_p = (date.fromisoformat(data_ref) - timedelta(days=3)).isoformat()
                lim_f = (date.fromisoformat(data_ref) + timedelta(days=31)).isoformat()
                cr_rows = conn.execute(
                    """
                    SELECT c.*, e.nome AS empresa_nome, e.produto_id, e.produto_nome,
                           e.horario_padrao, e.prioridade, e.observacoes
                    FROM cronogramas_diarios c
                    JOIN empresas_recorrentes e ON e.id = c.empresa_id
                    WHERE e.ativo = 1 AND c.sem_entrega = 0 AND c.quantidade > 0
                      AND c.data BETWEEN ? AND ?
                    """,
                    (lim_p, lim_f),
                ).fetchall()
        finally:
            conn.close()

        unificadas = [self._ser_avulsa(r, data_ref) for r in av_rows]
        for r in cr_rows:
            concluida = bool(r["concluida"])
            pronta = True if concluida else (bool(r["pronta"]) if "pronta" in r.keys() else False)
            urgencia, atrasada, minutos_restantes = classificar_urgencia_entrega(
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
                    "itens": [{"produto_id": r["produto_id"], "nome": r["produto_nome"], "quantidade": int(r["quantidade"])}],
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
        unificadas.sort(key=chave_ordem_entrega)
        return unificadas

    def criar_encomenda_avulsa(self, dados: dict[str, Any]) -> dict[str, Any]:
        conn = self._conn()
        try:
            agora = agora_iso()
            cur = conn.execute(
                """
                INSERT INTO encomendas_avulsas
                    (nome, endereco, telefone, data, horario, itens_json, valor_total, valor_entrada,
                     status_pagamento, prioridade, observacoes, pronta, concluida, criado_em, atualizado_em)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    dados["nome"], dados["endereco"], dados["telefone"], dados["data"], dados["horario"],
                    json.dumps(dados["itens"], ensure_ascii=False), dados["valor_total"], dados["valor_entrada"],
                    dados["status_pagamento"], dados["prioridade"], dados["observacoes"],
                    1 if dados.get("concluida") else 0, agora, agora,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM encomendas_avulsas WHERE id = ?", (cur.lastrowid,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_avulsa(row, hoje_iso())

    def atualizar_encomenda_avulsa(self, encomenda_id: str, dados: dict[str, Any]) -> dict[str, Any]:
        conn = self._conn()
        try:
            if not conn.execute("SELECT 1 FROM encomendas_avulsas WHERE id = ?", (encomenda_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
            conn.execute(
                """
                UPDATE encomendas_avulsas
                SET nome=?, endereco=?, telefone=?, data=?, horario=?, itens_json=?,
                    valor_total=?, valor_entrada=?, status_pagamento=?, prioridade=?,
                    observacoes=?, concluida=?, atualizado_em=?
                WHERE id=?
                """,
                (
                    dados["nome"], dados["endereco"], dados["telefone"], dados["data"], dados["horario"],
                    json.dumps(dados["itens"], ensure_ascii=False), dados["valor_total"], dados["valor_entrada"],
                    dados["status_pagamento"], dados["prioridade"], dados["observacoes"],
                    1 if dados.get("concluida") else 0, agora_iso(), encomenda_id,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM encomendas_avulsas WHERE id = ?", (encomenda_id,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_avulsa(row, hoje_iso())

    def patch_encomenda_avulsa(self, encomenda_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        conn = self._conn()
        try:
            atual = conn.execute("SELECT * FROM encomendas_avulsas WHERE id = ?", (encomenda_id,)).fetchone()
            if not atual:
                raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
            conc = (1 if patch["concluida"] else 0) if patch.get("concluida") is not None else atual["concluida"]
            if patch.get("pronta") is not None:
                pronta = 1 if patch["pronta"] else 0
            elif patch.get("concluida") is True:
                pronta = 1
            else:
                pronta = atual["pronta"]
            sp = patch.get("status_pagamento") or atual["status_pagamento"]
            pr = patch.get("prioridade") or atual["prioridade"]
            conn.execute(
                "UPDATE encomendas_avulsas SET pronta=?, concluida=?, status_pagamento=?, prioridade=?, atualizado_em=? WHERE id=?",
                (pronta, conc, sp, pr, agora_iso(), encomenda_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM encomendas_avulsas WHERE id = ?", (encomenda_id,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_avulsa(row, hoje_iso())

    def excluir_encomenda_avulsa(self, encomenda_id: str) -> None:
        conn = self._conn()
        try:
            if not conn.execute("SELECT 1 FROM encomendas_avulsas WHERE id = ?", (encomenda_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
            conn.execute("DELETE FROM encomendas_avulsas WHERE id = ?", (encomenda_id,))
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()

    def listar_empresas(self) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            return [
                self._ser_emp(r)
                for r in conn.execute("SELECT * FROM empresas_recorrentes ORDER BY ativo DESC, nome ASC").fetchall()
            ]
        finally:
            conn.close()

    def criar_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        conn = self._conn()
        try:
            agora = agora_iso()
            cur = conn.execute(
                """
                INSERT INTO empresas_recorrentes
                    (nome, produto_id, produto_nome, horario_padrao, prioridade, observacoes, ativo, criado_em, atualizado_em)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dados["nome"], dados.get("produto_id"), dados["produto_nome"],
                    dados["horario_padrao"], dados["prioridade"], dados["observacoes"],
                    1 if dados.get("ativo", True) else 0, agora, agora,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM empresas_recorrentes WHERE id = ?", (cur.lastrowid,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_emp(row)

    def atualizar_empresa(self, empresa_id: str, dados: dict[str, Any]) -> dict[str, Any]:
        conn = self._conn()
        try:
            if not conn.execute("SELECT 1 FROM empresas_recorrentes WHERE id = ?", (empresa_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Empresa não encontrada.")
            conn.execute(
                """
                UPDATE empresas_recorrentes
                SET nome=?, produto_id=?, produto_nome=?, horario_padrao=?, prioridade=?, observacoes=?, ativo=?, atualizado_em=?
                WHERE id=?
                """,
                (
                    dados["nome"], dados.get("produto_id"), dados["produto_nome"],
                    dados["horario_padrao"], dados["prioridade"], dados["observacoes"],
                    1 if dados.get("ativo", True) else 0, agora_iso(), empresa_id,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM empresas_recorrentes WHERE id = ?", (empresa_id,)).fetchone()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self._ser_emp(row)

    def excluir_empresa(self, empresa_id: str) -> None:
        conn = self._conn()
        try:
            if not conn.execute("SELECT 1 FROM empresas_recorrentes WHERE id = ?", (empresa_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Empresa não encontrada.")
            conn.execute("DELETE FROM empresas_recorrentes WHERE id = ?", (empresa_id,))
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()

    def obter_grade_empresa(self, empresa_id: str, mes_str: str) -> dict[str, Any]:
        ano, mes_num = validar_mes_iso(mes_str)
        _, num_dias = calendar.monthrange(ano, mes_num)
        inicio = f"{ano:04d}-{mes_num:02d}-01"
        fim = f"{ano:04d}-{mes_num:02d}-{num_dias:02d}"
        conn = self._conn()
        try:
            emp = conn.execute("SELECT * FROM empresas_recorrentes WHERE id = ?", (empresa_id,)).fetchone()
            if not emp:
                raise HTTPException(status_code=404, detail="Empresa não encontrada.")
            rows = conn.execute(
                "SELECT * FROM cronogramas_diarios WHERE empresa_id = ? AND data BETWEEN ? AND ?",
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
                    "pronta": bool(reg["pronta"]) if reg else False,
                    "concluida": bool(reg["concluida"]) if reg else False,
                }
            )
        return {"empresa": self._ser_emp(emp), "mes": mes_str, "mes_label": f"{MESES_PT[mes_num]} / {ano}", "dias": dias}

    def salvar_dia_grade(self, empresa_id: str, data_str: str, payload: dict[str, Any]) -> None:
        conn = self._conn()
        try:
            if not conn.execute("SELECT 1 FROM empresas_recorrentes WHERE id = ?", (empresa_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Empresa não encontrada.")
            if payload.get("limpar"):
                conn.execute("DELETE FROM cronogramas_diarios WHERE empresa_id = ? AND data = ?", (empresa_id, data_str))
            else:
                atual = conn.execute(
                    "SELECT * FROM cronogramas_diarios WHERE empresa_id = ? AND data = ?", (empresa_id, data_str)
                ).fetchone()
                if (payload.get("concluida") is not None or payload.get("pronta") is not None) and payload.get("quantidade") is None and not payload.get("sem_entrega") and atual:
                    qtd = atual["quantidade"]
                    sem_ent = atual["sem_entrega"]
                    conc = (1 if payload["concluida"] else 0) if payload.get("concluida") is not None else atual["concluida"]
                    pronta = (1 if payload["pronta"] else 0) if payload.get("pronta") is not None else (1 if conc else atual["pronta"])
                else:
                    sem_ent = 1 if payload.get("sem_entrega") else 0
                    qtd = None if sem_ent else payload.get("quantidade")
                    if not sem_ent and (qtd is None or qtd <= 0):
                        raise HTTPException(status_code=400, detail="Informe a quantidade ou marque como NÃO.")
                    conc = (1 if payload["concluida"] else 0) if payload.get("concluida") is not None else (atual["concluida"] if atual else 0)
                    pronta = (1 if payload["pronta"] else 0) if payload.get("pronta") is not None else (1 if conc else (atual["pronta"] if atual else 0))

                conn.execute(
                    """
                    INSERT INTO cronogramas_diarios (empresa_id, data, quantidade, sem_entrega, pronta, concluida, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(empresa_id, data) DO UPDATE SET
                        quantidade=excluded.quantidade, sem_entrega=excluded.sem_entrega,
                        pronta=excluded.pronta, concluida=excluded.concluida, updated_at=excluded.updated_at
                    """,
                    (empresa_id, data_str, qtd, sem_ent, pronta, conc, agora_iso()),
                )
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()

    def salvar_lote_grade(self, empresa_id: str, mes_str: str, dias: list[dict[str, Any]]) -> int:
        ano, mes_num = validar_mes_iso(mes_str)
        _, num_dias = calendar.monthrange(ano, mes_num)
        conn = self._conn()
        try:
            if not conn.execute("SELECT 1 FROM empresas_recorrentes WHERE id = ?", (empresa_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Empresa não encontrada.")
            agora = agora_iso()
            aplicados = 0
            for it in dias:
                if it["dia"] > num_dias:
                    continue
                d_iso = f"{ano:04d}-{mes_num:02d}-{it['dia']:02d}"
                sem_ent = 1 if it.get("sem_entrega") else 0
                qtd = None if sem_ent else it.get("quantidade")
                if not sem_ent and (qtd is None or qtd <= 0):
                    continue
                conn.execute(
                    """
                    INSERT INTO cronogramas_diarios (empresa_id, data, quantidade, sem_entrega, pronta, concluida, updated_at)
                    VALUES (?, ?, ?, ?, 0, 0, ?)
                    ON CONFLICT(empresa_id, data) DO UPDATE SET
                        quantidade=excluded.quantidade, sem_entrega=excluded.sem_entrega, updated_at=excluded.updated_at
                    """,
                    (empresa_id, d_iso, qtd, sem_ent, agora),
                )
                aplicados += 1
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()
        return aplicados

    # --- Config IA & Config Sistema ---
    def carregar_config_ia(self) -> dict[str, Any]:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM config_ia WHERE id = 1").fetchone()
            if not row:
                return {**IA_CONFIG_PADRAO, "foto_url": None, "atualizado_em": agora_iso()}
            return {
                "nome": row["nome"],
                "papel": row["papel"],
                "personalidade": row["personalidade"],
                "foto_url": row["foto_url"],
                "atualizado_em": row["atualizado_em"],
            }
        finally:
            conn.close()

    def salvar_config_ia(self, nome: str, papel: str, personalidade: str) -> dict[str, Any]:
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT INTO config_ia (id, nome, papel, personalidade, atualizado_em)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    nome=excluded.nome, papel=excluded.papel,
                    personalidade=excluded.personalidade, atualizado_em=excluded.atualizado_em
                """,
                (nome, papel, personalidade, agora_iso()),
            )
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self.carregar_config_ia()

    def atualizar_foto_ia(self, nova_url: Optional[str]) -> tuple[dict[str, Any], Optional[str]]:
        antiga = self.carregar_config_ia().get("foto_url")
        conn = self._conn()
        try:
            conn.execute("UPDATE config_ia SET foto_url = ?, atualizado_em = ? WHERE id = 1", (nova_url, agora_iso()))
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self.carregar_config_ia(), antiga

    def carregar_config_sistema(self) -> dict[str, Any]:
        conn = self._conn()
        try:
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
            except json.JSONDecodeError:
                horarios = ["09:00"]
            return {
                "horarios_alarme": sorted({str(h).strip() for h in horarios if re.fullmatch(r"\d{2}:\d{2}", str(h).strip())}),
                "alarme_ativo": bool(row["alarme_ativo"]),
                "alarme_som": bool(row["alarme_som"]),
                "aviso_antecedencia_min": int(row["aviso_antecedencia_min"] or 30),
                "pin_padrao": row["pin_patroa"] == SISTEMA_CONFIG_PADRAO["pin_patroa"],
            }
        finally:
            conn.close()

    def salvar_config_sistema(self, horarios: list[str], alarme_ativo: bool, alarme_som: bool, antecedencia: int) -> dict[str, Any]:
        conn = self._conn()
        try:
            conn.execute(
                """
                UPDATE config_sistema
                SET horarios_alarme_json=?, alarme_ativo=?, alarme_som=?, aviso_antecedencia_min=?, atualizado_em=?
                WHERE id = 1
                """,
                (json.dumps(horarios), 1 if alarme_ativo else 0, 1 if alarme_som else 0, antecedencia, agora_iso()),
            )
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()
        return self.carregar_config_sistema()

    def obter_pin_patroa(self) -> str:
        conn = self._conn()
        try:
            row = conn.execute("SELECT pin_patroa FROM config_sistema WHERE id = 1").fetchone()
            return row["pin_patroa"] if row else SISTEMA_CONFIG_PADRAO["pin_patroa"]
        finally:
            conn.close()

    def salvar_pin_patroa(self, pin_novo: str) -> None:
        conn = self._conn()
        try:
            conn.execute("UPDATE config_sistema SET pin_patroa = ?, atualizado_em = ? WHERE id = 1", (pin_novo, agora_iso()))
            conn.commit()
        finally:
            conn.close()
        self.criar_backup_diario()


# ---------------------------------------------------------------------------
# Implementação 2: Firebase Cloud Firestore
# ---------------------------------------------------------------------------

class FirestoreStore(PadariaStoreBase):
    backend_nome = "firestore"

    def __init__(self, client: Any, project_id: Optional[str] = None) -> None:
        super().__init__()
        self.db = client
        self.project_id = project_id or getattr(client, "project", "")

    def info_conexao(self) -> dict[str, Any]:
        return {
            "backend": "firestore",
            "detalhe": f"Cloud Firestore ({self.project_id})" if self.project_id else "Cloud Firestore",
            "backups_locais": False,
        }

    def criar_backup_diario(self, max_backups: int = MAX_BACKUPS_DIARIOS) -> Optional[Path]:
        # No Firestore os dados já são persistidos e replicados em nuvem pelo Firebase
        return None

    @staticmethod
    def _pd_doc_id(data_str: str, produto_id: str) -> str:
        return f"{data_str}__{produto_id}"

    @staticmethod
    def _cron_doc_id(empresa_id: Any, data_str: str) -> str:
        return f"{empresa_id}__{data_str}"

    def inicializar(self) -> None:
        agora = agora_iso()
        # Popula catálogo inicial de 59 produtos se a coleção estiver vazia
        existente = list(self.db.collection("produtos").limit(1).stream())
        if not existente:
            itens = carregar_catalogo_base_json()
            batch = self.db.batch()
            for idx, item in enumerate(itens):
                ref = self.db.collection("produtos").document(item["id"])
                batch.set(
                    ref,
                    {
                        "id": item["id"],
                        "nome": item["nome"],
                        "categoria": item["categoria"],
                        "modo_padrao": item.get("modo_padrao", "unidade"),
                        "unidades_por_tela": item.get("unidades_por_tela"),
                        "foto_url": None,
                        "ativo": bool(item.get("ativo", True)),
                        "ordem": idx,
                        "criado_em": agora,
                        "atualizado_em": agora,
                    },
                )
            batch.commit()

        # Config padrão da IA (Bruna) e do Sistema (Alarme/PIN)
        ia_ref = self.db.collection("config").document("ia")
        if not ia_ref.get().exists:
            ia_ref.set({**IA_CONFIG_PADRAO, "foto_url": None, "atualizado_em": agora})

        sis_ref = self.db.collection("config").document("sistema")
        if not sis_ref.get().exists:
            sis_ref.set({**SISTEMA_CONFIG_PADRAO, "atualizado_em": agora})

    def _sync_pd(self, data_str: str, produto_id: str) -> None:
        forns = [
            d.to_dict()
            for d in self.db.collection("fornadas").where("data", "==", data_str).stream()
            if (d.to_dict() or {}).get("produto_id") == produto_id
        ]
        forns.sort(key=lambda x: str(x.get("criado_em") or ""))
        soma_telas = sum(int(f.get("qtd_telas") or 0) for f in forns)
        soma_soltos = sum(int(f.get("soltos") or 0) for f in forns)
        soma_unidades = sum(int(f.get("total_unidades") or 0) for f in forns)
        ultimo_un_tela = next(
            (f.get("unidades_por_tela") for f in reversed(forns) if f.get("unidades_por_tela")),
            None,
        )
        doc_id = self._pd_doc_id(data_str, produto_id)
        ref = self.db.collection("producao_diaria").document(doc_id)
        atual = ref.get()
        pronto_atual = bool((atual.to_dict() or {}).get("pronto", False)) if atual.exists else False
        ref.set(
            {
                "id": doc_id,
                "data": data_str,
                "produto_id": produto_id,
                "qtd_telas": soma_telas,
                "un_por_tela": ultimo_un_tela,
                "qtd_soltos": soma_soltos,
                "total_unidades": soma_unidades,
                "pronto": pronto_atual,
                "updated_at": agora_iso(),
            }
        )

    def _capturar_snapshot_dia(self, data_str: str) -> dict[str, Any]:
        pds = [
            d.to_dict()
            for d in self.db.collection("producao_diaria").where("data", "==", data_str).stream()
        ]
        forns = [
            d.to_dict()
            for d in self.db.collection("fornadas").where("data", "==", data_str).stream()
        ]
        return {"data": data_str, "producao_diaria": pds, "fornadas": forns}

    def _restaurar_snapshot_dia(self, snapshot: dict[str, Any]) -> str:
        data_str = snapshot["data"]
        for d in self.db.collection("fornadas").where("data", "==", data_str).stream():
            d.reference.delete()
        for d in self.db.collection("producao_diaria").where("data", "==", data_str).stream():
            d.reference.delete()
        for r in snapshot["producao_diaria"]:
            doc_id = self._pd_doc_id(r["data"], r["produto_id"])
            self.db.collection("producao_diaria").document(doc_id).set(r)
        for f in snapshot["fornadas"]:
            fid = str(f["id"])
            self.db.collection("fornadas").document(fid).set(f)
        return data_str

    # --- Produtos ---
    def listar_todos_produtos(self) -> list[dict[str, Any]]:
        docs = [d.to_dict() for d in self.db.collection("produtos").stream()]
        out = []
        for r in docs:
            if not r:
                continue
            out.append(
                {
                    "id": r["id"],
                    "nome": r["nome"],
                    "categoria": r["categoria"],
                    "modo_padrao": r.get("modo_padrao", "unidade"),
                    "unidades_por_tela": r.get("unidades_por_tela"),
                    "foto_url": r.get("foto_url"),
                    "ativo": bool(r.get("ativo", True)),
                    "ordem": int(r.get("ordem", 0)),
                }
            )
        out.sort(key=lambda p: (p["ordem"], p["nome"].lower()))
        return out

    def criar_produto(self, nome: str, categoria: str, modo_padrao: str, unidades_por_tela: Optional[int], ativo: bool) -> dict[str, Any]:
        todos = self.listar_todos_produtos()
        ids = {p["id"] for p in todos}
        base_id = gerar_slug(nome)
        pid = base_id
        contador = 2
        while pid in ids:
            pid = f"{base_id}-{contador}"
            contador += 1
        max_ordem = max((p["ordem"] for p in todos), default=0)
        agora = agora_iso()
        doc = {
            "id": pid,
            "nome": nome,
            "categoria": categoria,
            "modo_padrao": modo_padrao,
            "unidades_por_tela": unidades_por_tela,
            "foto_url": None,
            "ativo": bool(ativo),
            "ordem": max_ordem + 1,
            "criado_em": agora,
            "atualizado_em": agora,
        }
        self.db.collection("produtos").document(pid).set(doc)
        return {k: doc[k] for k in ("id", "nome", "categoria", "modo_padrao", "unidades_por_tela", "foto_url", "ativo", "ordem")}

    def atualizar_produto(
        self,
        produto_id: str,
        nome: Optional[str],
        categoria: Optional[str],
        modo_padrao: Optional[str],
        unidades_por_tela: Optional[int],
        limpar_unidades_por_tela: bool,
        ativo: Optional[bool],
    ) -> dict[str, Any]:
        ref = self.db.collection("produtos").document(produto_id)
        snap = ref.get()
        if not snap.exists:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        atual = snap.to_dict() or {}
        n = nome.strip() if nome is not None else atual["nome"]
        c = categoria.strip() if categoria is not None else atual["categoria"]
        if not n or not c:
            raise HTTPException(status_code=400, detail="Nome e categoria não podem ficar vazios.")
        mp = modo_padrao if modo_padrao is not None else atual.get("modo_padrao", "unidade")
        un_t = None if limpar_unidades_por_tela else (unidades_por_tela if unidades_por_tela is not None else atual.get("unidades_por_tela"))
        at = bool(ativo) if ativo is not None else bool(atual.get("ativo", True))
        ref.update(
            {
                "nome": n,
                "categoria": c,
                "modo_padrao": mp,
                "unidades_por_tela": un_t,
                "ativo": at,
                "atualizado_em": agora_iso(),
            }
        )
        novo = ref.get().to_dict() or {}
        return {k: novo.get(k) for k in ("id", "nome", "categoria", "modo_padrao", "unidades_por_tela", "foto_url", "ativo", "ordem")}

    def atualizar_foto_produto(self, produto_id: str, nova_url: Optional[str]) -> tuple[dict[str, Any], Optional[str]]:
        ref = self.db.collection("produtos").document(produto_id)
        snap = ref.get()
        if not snap.exists:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        atual = snap.to_dict() or {}
        antiga = atual.get("foto_url")
        ref.update({"foto_url": nova_url, "atualizado_em": agora_iso()})
        novo = ref.get().to_dict() or {}
        return {k: novo.get(k) for k in ("id", "nome", "categoria", "modo_padrao", "unidades_por_tela", "foto_url", "ativo", "ordem")}, antiga

    def excluir_produto(self, produto_id: str) -> tuple[str, Optional[str]]:
        ref = self.db.collection("produtos").document(produto_id)
        snap = ref.get()
        if not snap.exists:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        atual = snap.to_dict() or {}
        ref.delete()
        return atual.get("nome", produto_id), atual.get("foto_url")

    # --- Produção Diária ---
    def carregar_producao_dia(self, data_str: str) -> dict[str, Any]:
        prods_map = {p["id"]: p for p in self.listar_todos_produtos()}
        pds = [
            d.to_dict()
            for d in self.db.collection("producao_diaria").where("data", "==", data_str).stream()
            if d.to_dict()
        ]
        forns = [
            d.to_dict()
            for d in self.db.collection("fornadas").where("data", "==", data_str).stream()
            if d.to_dict()
        ]
        forns.sort(key=lambda f: str(f.get("criado_em") or ""))
        por_prod: dict[str, list[dict[str, Any]]] = {}
        for f in forns:
            por_prod.setdefault(f["produto_id"], []).append(f)

        itens = []
        for r in pds:
            prod = prods_map.get(r["produto_id"])
            if not prod:
                continue
            f_list = por_prod.get(prod["id"], [])
            itens.append(
                {
                    "registro_id": r.get("id", self._pd_doc_id(data_str, prod["id"])),
                    "produto": prod,
                    "total_unidades": int(r.get("total_unidades") or 0),
                    "total_telas": int(r.get("qtd_telas") or 0),
                    "un_por_tela": r.get("un_por_tela"),
                    "total_soltos": int(r.get("qtd_soltos") or 0),
                    "pronto": bool(r.get("pronto", False)),
                    "qtd_fornadas": len(f_list),
                    "updated_at": r.get("updated_at", ""),
                    "fornadas": f_list,
                }
            )
        itens.sort(key=lambda x: (1 if x["pronto"] else 0, x["produto"]["ordem"], x["produto"]["nome"].lower()))
        return {
            "data": data_str,
            "totais": {
                "produtos_selecionados": len(itens),
                "produtos_lancados": sum(1 for i in itens if i["total_unidades"] > 0),
                "produtos_prontos": sum(1 for i in itens if i["pronto"]),
                "total_unidades": sum(i["total_unidades"] for i in itens),
                "total_telas": sum(i["total_telas"] for i in itens),
                "total_soltos": sum(i["total_soltos"] for i in itens),
                "total_fornadas": sum(i["qtd_fornadas"] for i in itens),
            },
            "itens": itens,
        }

    def alternar_produto_do_dia(self, data_str: str, produto_id: str, forcar_remocao: bool) -> dict[str, Any]:
        psnap = self.db.collection("produtos").document(produto_id).get()
        if not psnap.exists:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        prod = psnap.to_dict() or {}
        doc_id = self._pd_doc_id(data_str, produto_id)
        pd_ref = self.db.collection("producao_diaria").document(doc_id)
        pd_snap = pd_ref.get()
        undo_id = None
        if pd_snap.exists:
            reg = pd_snap.to_dict() or {}
            if int(reg.get("total_unidades") or 0) > 0 and not forcar_remocao:
                raise HTTPException(
                    status_code=409,
                    detail="Este produto já possui fornadas lançadas hoje. Zere as fornadas ou confirme a remoção.",
                )
            snap = self._capturar_snapshot_dia(data_str)
            for d in self.db.collection("fornadas").where("data", "==", data_str).stream():
                if (d.to_dict() or {}).get("produto_id") == produto_id:
                    d.reference.delete()
            pd_ref.delete()
            undo_id = self._registrar_undo(snap, f"Remoção de {prod.get('nome', produto_id)}")
            selecionado = False
        else:
            pd_ref.set(
                {
                    "id": doc_id,
                    "data": data_str,
                    "produto_id": produto_id,
                    "qtd_telas": 0,
                    "un_por_tela": None,
                    "qtd_soltos": 0,
                    "total_unidades": 0,
                    "pronto": False,
                    "updated_at": agora_iso(),
                }
            )
            selecionado = True
        return {"data": data_str, "produto_id": produto_id, "selecionado": selecionado, "undo_id": undo_id}

    def remover_produto_do_dia(self, data_str: str, produto_id: str) -> dict[str, Any]:
        psnap = self.db.collection("produtos").document(produto_id).get()
        nome = (psnap.to_dict() or {}).get("nome", produto_id) if psnap.exists else produto_id
        snap = self._capturar_snapshot_dia(data_str)
        for d in self.db.collection("fornadas").where("data", "==", data_str).stream():
            if (d.to_dict() or {}).get("produto_id") == produto_id:
                d.reference.delete()
        self.db.collection("producao_diaria").document(self._pd_doc_id(data_str, produto_id)).delete()
        undo_id = self._registrar_undo(snap, f"Remoção de {nome}")
        return {"removido": True, "produto_id": produto_id, "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def lancar_fornada(
        self,
        data_str: str,
        produto_id: str,
        modo: str,
        qtd_telas: int,
        un_tela: Optional[int],
        soltos: int,
        total_unidades: int,
        salvar_padrao: bool,
        origem: str,
    ) -> dict[str, Any]:
        pref = self.db.collection("produtos").document(produto_id)
        psnap = pref.get()
        if not psnap.exists:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        prod = psnap.to_dict() or {}
        snap = self._capturar_snapshot_dia(data_str)
        agora = agora_iso()
        fid = gerar_id_numerico()
        fdoc = {
            "id": fid,
            "data": data_str,
            "produto_id": produto_id,
            "modo": modo,
            "qtd_telas": qtd_telas,
            "unidades_por_tela": un_tela,
            "soltos": soltos,
            "total_unidades": total_unidades,
            "origem": origem,
            "criado_em": agora,
        }
        self.db.collection("fornadas").document(str(fid)).set(fdoc)
        self._sync_pd(data_str, produto_id)
        if salvar_padrao and modo == "tela" and un_tela:
            pref.update({"unidades_por_tela": un_tela, "modo_padrao": "tela", "atualizado_em": agora})
        undo_id = self._registrar_undo(snap, f"Lançamento em {prod.get('nome', produto_id)}")
        return {"fornada": fdoc, "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def editar_fornada(
        self,
        fornada_id: str,
        modo: str,
        qtd_telas: int,
        un_tela: Optional[int],
        soltos: int,
        total_unidades: int,
        salvar_padrao: bool,
    ) -> dict[str, Any]:
        fref = self.db.collection("fornadas").document(str(fornada_id))
        fsnap = fref.get()
        if not fsnap.exists:
            raise HTTPException(status_code=404, detail="Fornada não encontrada.")
        atual = fsnap.to_dict() or {}
        snap = self._capturar_snapshot_dia(atual["data"])
        fref.update(
            {
                "modo": modo,
                "qtd_telas": qtd_telas,
                "unidades_por_tela": un_tela,
                "soltos": soltos,
                "total_unidades": total_unidades,
            }
        )
        self._sync_pd(atual["data"], atual["produto_id"])
        if salvar_padrao and modo == "tela" and un_tela:
            self.db.collection("produtos").document(atual["produto_id"]).update(
                {"unidades_por_tela": un_tela, "modo_padrao": "tela", "atualizado_em": agora_iso()}
            )
        undo_id = self._registrar_undo(snap, "Edição de fornada")
        return {"fornada": fref.get().to_dict(), "undo_id": undo_id, "producao": self.carregar_producao_dia(atual["data"])}

    def excluir_fornada(self, fornada_id: str) -> dict[str, Any]:
        fref = self.db.collection("fornadas").document(str(fornada_id))
        fsnap = fref.get()
        if not fsnap.exists:
            raise HTTPException(status_code=404, detail="Fornada não encontrada.")
        atual = fsnap.to_dict() or {}
        snap = self._capturar_snapshot_dia(atual["data"])
        fref.delete()
        self._sync_pd(atual["data"], atual["produto_id"])
        undo_id = self._registrar_undo(snap, "Exclusão de fornada")
        return {"excluida_id": fornada_id, "undo_id": undo_id, "producao": self.carregar_producao_dia(atual["data"])}

    def zerar_fornadas_produto(self, data_str: str, produto_id: str) -> dict[str, Any]:
        snap = self._capturar_snapshot_dia(data_str)
        for d in self.db.collection("fornadas").where("data", "==", data_str).stream():
            if (d.to_dict() or {}).get("produto_id") == produto_id:
                d.reference.delete()
        self._sync_pd(data_str, produto_id)
        undo_id = self._registrar_undo(snap, "Zerar produção do item")
        return {"zerado": True, "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def alternar_pronto_produto(self, data_str: str, produto_id: str, pronto: bool) -> dict[str, Any]:
        doc_id = self._pd_doc_id(data_str, produto_id)
        ref = self.db.collection("producao_diaria").document(doc_id)
        snap = ref.get()
        if snap.exists:
            ref.update({"pronto": bool(pronto), "updated_at": agora_iso()})
        else:
            ref.set(
                {
                    "id": doc_id,
                    "data": data_str,
                    "produto_id": produto_id,
                    "qtd_telas": 0,
                    "un_por_tela": None,
                    "qtd_soltos": 0,
                    "total_unidades": 0,
                    "pronto": bool(pronto),
                    "updated_at": agora_iso(),
                }
            )
        return {"pronto": pronto, "producao": self.carregar_producao_dia(data_str)}

    def executar_acoes_ia(self, data_str: str, acoes_brutas: list[dict[str, Any]]) -> tuple[list[str], Optional[str], dict[str, Any]]:
        mapa_prods = {p["id"]: p for p in self.listar_todos_produtos()}
        snap = self._capturar_snapshot_dia(data_str)
        agora = agora_iso()
        acoes_executadas: list[str] = []

        for acao in acoes_brutas:
            if not isinstance(acao, dict):
                continue
            tipo = acao.get("tipo")
            pid = acao.get("produto_id")
            if pid not in mapa_prods:
                continue
            prod = mapa_prods[pid]

            if tipo == "selecionar_produto":
                doc_id = self._pd_doc_id(data_str, pid)
                ref = self.db.collection("producao_diaria").document(doc_id)
                if not ref.get().exists:
                    ref.set({"id": doc_id, "data": data_str, "produto_id": pid, "qtd_telas": 0, "un_por_tela": None, "qtd_soltos": 0, "total_unidades": 0, "pronto": False, "updated_at": agora})
                acoes_executadas.append(f"Selecionado: {prod['nome']}")
            elif tipo == "remover_produto_dia":
                for d in self.db.collection("fornadas").where("data", "==", data_str).stream():
                    if (d.to_dict() or {}).get("produto_id") == pid:
                        d.reference.delete()
                self.db.collection("producao_diaria").document(self._pd_doc_id(data_str, pid)).delete()
                acoes_executadas.append(f"Removido do dia: {prod['nome']}")
            elif tipo == "zerar_produto_dia":
                for d in self.db.collection("fornadas").where("data", "==", data_str).stream():
                    if (d.to_dict() or {}).get("produto_id") == pid:
                        d.reference.delete()
                self._sync_pd(data_str, pid)
                acoes_executadas.append(f"Zerado no dia: {prod['nome']}")
            elif tipo == "lancar_fornada":
                modo = acao.get("modo") if acao.get("modo") in ("tela", "unidade") else "unidade"
                qtd_telas = int(acao.get("qtd_telas") or 0)
                un_tela = int(acao["unidades_por_tela"]) if acao.get("unidades_por_tela") is not None else (prod.get("unidades_por_tela") if modo == "tela" else None)
                soltos = int(acao.get("soltos") or 0)
                total_un = int(acao.get("total_unidades") or 0)
                if modo == "tela":
                    if qtd_telas > 0 and (not un_tela or un_tela <= 0):
                        continue
                    total_calc = qtd_telas * (un_tela or 0) + soltos
                    if total_calc <= 0:
                        continue
                    fid = gerar_id_numerico()
                    self.db.collection("fornadas").document(str(fid)).set(
                        {"id": fid, "data": data_str, "produto_id": pid, "modo": "tela", "qtd_telas": qtd_telas, "unidades_por_tela": un_tela, "soltos": soltos, "total_unidades": total_calc, "origem": "balcao", "criado_em": agora}
                    )
                    if acao.get("salvar_padrao") and un_tela:
                        self.db.collection("produtos").document(pid).update({"unidades_por_tela": un_tela, "modo_padrao": "tela", "atualizado_em": agora})
                    self._sync_pd(data_str, pid)
                    acoes_executadas.append(f"+{total_calc} un em {prod['nome']} ({qtd_telas} telas)")
                else:
                    if total_un <= 0:
                        continue
                    fid = gerar_id_numerico()
                    self.db.collection("fornadas").document(str(fid)).set(
                        {"id": fid, "data": data_str, "produto_id": pid, "modo": "unidade", "qtd_telas": 0, "unidades_por_tela": None, "soltos": 0, "total_unidades": total_un, "origem": "balcao", "criado_em": agora}
                    )
                    self._sync_pd(data_str, pid)
                    acoes_executadas.append(f"+{total_un} un em {prod['nome']}")

        undo_id = self._registrar_undo(snap, "Comando da IA") if acoes_executadas else None
        return acoes_executadas, undo_id, self.carregar_producao_dia(data_str)

    def aplicar_itens_foto(self, data_str: str, itens: list[dict[str, Any]]) -> dict[str, Any]:
        mapa_prods = {p["id"]: p for p in self.listar_todos_produtos()}
        snap = self._capturar_snapshot_dia(data_str)
        agora = agora_iso()
        aplicados = 0
        for item in itens:
            pid = item["produto_id"]
            if pid not in mapa_prods:
                continue
            doc_id = self._pd_doc_id(data_str, pid)
            ref = self.db.collection("producao_diaria").document(doc_id)
            if not ref.get().exists:
                ref.set({"id": doc_id, "data": data_str, "produto_id": pid, "qtd_telas": 0, "un_por_tela": None, "qtd_soltos": 0, "total_unidades": 0, "pronto": False, "updated_at": agora})
            qtd = item.get("quantidade")
            if qtd and qtd > 0:
                fid = gerar_id_numerico()
                self.db.collection("fornadas").document(str(fid)).set(
                    {"id": fid, "data": data_str, "produto_id": pid, "modo": "unidade", "qtd_telas": 0, "unidades_por_tela": None, "soltos": 0, "total_unidades": qtd, "origem": "balcao", "criado_em": agora}
                )
                self._sync_pd(data_str, pid)
            aplicados += 1
        undo_id = self._registrar_undo(snap, f"Aplicar foto ({aplicados} itens)")
        return {"aplicados": aplicados, "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def _listar_producao_diaria_bruta(self) -> list[dict[str, Any]]:
        return [d.to_dict() for d in self.db.collection("producao_diaria").stream() if d.to_dict()]

    def _listar_fornadas_brutas(self, inicio: str, fim: str) -> list[dict[str, Any]]:
        return [
            d.to_dict()
            for d in self.db.collection("fornadas").stream()
            if d.to_dict() and inicio <= str(d.to_dict().get("data", "")) <= fim
        ]

    # --- Encomendas & Empresas ---
    @staticmethod
    def _ser_avulsa_dict(row: dict[str, Any], data_ref: str) -> dict[str, Any]:
        itens = row.get("itens") or []
        concluida = bool(row.get("concluida", False))
        pronta = True if concluida else bool(row.get("pronta", False))
        urgencia, atrasada, minutos_restantes = classificar_urgencia_entrega(
            row["data"], row.get("horario", ""), concluida, pronta, data_ref
        )
        return {
            "tipo": "avulsa",
            "id": row["id"],
            "chave": f"avulsa-{row['id']}",
            "nome": row["nome"],
            "endereco": row.get("endereco", ""),
            "telefone": row.get("telefone", ""),
            "data": row["data"],
            "horario": row.get("horario", ""),
            "itens": itens,
            "total_unidades": sum(int(i.get("quantidade") or 0) for i in itens),
            "valor_total": float(row.get("valor_total") or 0),
            "valor_entrada": float(row.get("valor_entrada") or 0),
            "status_pagamento": row.get("status_pagamento", "pagar_na_retirada"),
            "prioridade": row.get("prioridade", "normal"),
            "urgencia": urgencia,
            "minutos_restantes": minutos_restantes,
            "observacoes": row.get("observacoes", ""),
            "pronta": pronta,
            "concluida": concluida,
            "atrasada": atrasada,
            "eh_hoje": row["data"] == data_ref,
            "atualizado_em": row.get("atualizado_em", ""),
        }

    def listar_encomendas_unificadas(self, data_ref: str, apenas_data: Optional[str] = None) -> list[dict[str, Any]]:
        if apenas_data:
            av_docs = [
                d.to_dict()
                for d in self.db.collection("encomendas_avulsas").where("data", "==", apenas_data).stream()
                if d.to_dict()
            ]
        else:
            av_docs = [d.to_dict() for d in self.db.collection("encomendas_avulsas").stream() if d.to_dict()]

        unificadas = [self._ser_avulsa_dict(r, data_ref) for r in av_docs]

        emps = {str(e["id"]): e for e in self.listar_empresas() if e["ativo"]}
        lim_p = (date.fromisoformat(data_ref) - timedelta(days=3)).isoformat()
        lim_f = (date.fromisoformat(data_ref) + timedelta(days=31)).isoformat()

        cron_stream = (
            self.db.collection("cronogramas_diarios").where("data", "==", apenas_data).stream()
            if apenas_data
            else self.db.collection("cronogramas_diarios").stream()
        )
        for d in cron_stream:
            r = d.to_dict() or {}
            if r.get("sem_entrega") or int(r.get("quantidade") or 0) <= 0:
                continue
            dt = str(r.get("data") or "")
            if not apenas_data and not (lim_p <= dt <= lim_f):
                continue
            emp = emps.get(str(r.get("empresa_id")))
            if not emp:
                continue
            concluida = bool(r.get("concluida", False))
            pronta = True if concluida else bool(r.get("pronta", False))
            urgencia, atrasada, minutos_restantes = classificar_urgencia_entrega(
                dt, emp["horario_padrao"], concluida, pronta, data_ref
            )
            unificadas.append(
                {
                    "tipo": "recorrente",
                    "id": r.get("id", d.id),
                    "empresa_id": emp["id"],
                    "chave": f"rec-{emp['id']}-{dt}",
                    "nome": emp["nome"],
                    "endereco": "",
                    "telefone": "",
                    "data": dt,
                    "horario": emp["horario_padrao"],
                    "itens": [{"produto_id": emp.get("produto_id"), "nome": emp["produto_nome"], "quantidade": int(r["quantidade"])}],
                    "total_unidades": int(r["quantidade"]),
                    "valor_total": 0.0,
                    "valor_entrada": 0.0,
                    "status_pagamento": "pago",
                    "prioridade": emp["prioridade"],
                    "urgencia": urgencia,
                    "minutos_restantes": minutos_restantes,
                    "observacoes": emp["observacoes"],
                    "pronta": pronta,
                    "concluida": concluida,
                    "atrasada": atrasada,
                    "eh_hoje": dt == data_ref,
                    "atualizado_em": r.get("updated_at", ""),
                }
            )
        unificadas.sort(key=chave_ordem_entrega)
        return unificadas

    def criar_encomenda_avulsa(self, dados: dict[str, Any]) -> dict[str, Any]:
        agora = agora_iso()
        eid = gerar_id_numerico()
        doc = {
            "id": eid,
            **dados,
            "pronta": bool(dados.get("concluida", False)),
            "concluida": bool(dados.get("concluida", False)),
            "criado_em": agora,
            "atualizado_em": agora,
        }
        self.db.collection("encomendas_avulsas").document(str(eid)).set(doc)
        return self._ser_avulsa_dict(doc, hoje_iso())

    def atualizar_encomenda_avulsa(self, encomenda_id: str, dados: dict[str, Any]) -> dict[str, Any]:
        ref = self.db.collection("encomendas_avulsas").document(str(encomenda_id))
        if not ref.get().exists:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
        ref.update({**dados, "atualizado_em": agora_iso()})
        return self._ser_avulsa_dict(ref.get().to_dict() or {}, hoje_iso())

    def patch_encomenda_avulsa(self, encomenda_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        ref = self.db.collection("encomendas_avulsas").document(str(encomenda_id))
        snap = ref.get()
        if not snap.exists:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
        atual = snap.to_dict() or {}
        upd: dict[str, Any] = {"atualizado_em": agora_iso()}
        if patch.get("concluida") is not None:
            upd["concluida"] = bool(patch["concluida"])
            if patch["concluida"]:
                upd["pronta"] = True
        if patch.get("pronta") is not None:
            upd["pronta"] = bool(patch["pronta"])
        if patch.get("status_pagamento"):
            upd["status_pagamento"] = patch["status_pagamento"]
        if patch.get("prioridade"):
            upd["prioridade"] = patch["prioridade"]
        ref.update(upd)
        return self._ser_avulsa_dict(ref.get().to_dict() or atual, hoje_iso())

    def excluir_encomenda_avulsa(self, encomenda_id: str) -> None:
        ref = self.db.collection("encomendas_avulsas").document(str(encomenda_id))
        if not ref.get().exists:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
        ref.delete()

    def listar_empresas(self) -> list[dict[str, Any]]:
        docs = [d.to_dict() for d in self.db.collection("empresas_recorrentes").stream() if d.to_dict()]
        out = [
            {
                "id": r["id"],
                "nome": r["nome"],
                "produto_id": r.get("produto_id"),
                "produto_nome": r["produto_nome"],
                "horario_padrao": r.get("horario_padrao", ""),
                "prioridade": r.get("prioridade", "alta"),
                "observacoes": r.get("observacoes", ""),
                "ativo": bool(r.get("ativo", True)),
            }
            for r in docs
        ]
        out.sort(key=lambda e: (0 if e["ativo"] else 1, e["nome"].lower()))
        return out

    def criar_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        agora = agora_iso()
        eid = gerar_id_numerico()
        doc = {
            "id": eid,
            "nome": dados["nome"],
            "produto_id": dados.get("produto_id"),
            "produto_nome": dados["produto_nome"],
            "horario_padrao": dados.get("horario_padrao", ""),
            "prioridade": dados.get("prioridade", "alta"),
            "observacoes": dados.get("observacoes", ""),
            "ativo": bool(dados.get("ativo", True)),
            "criado_em": agora,
            "atualizado_em": agora,
        }
        self.db.collection("empresas_recorrentes").document(str(eid)).set(doc)
        return {k: doc[k] for k in ("id", "nome", "produto_id", "produto_nome", "horario_padrao", "prioridade", "observacoes", "ativo")}

    def atualizar_empresa(self, empresa_id: str, dados: dict[str, Any]) -> dict[str, Any]:
        ref = self.db.collection("empresas_recorrentes").document(str(empresa_id))
        if not ref.get().exists:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        ref.update({**dados, "atualizado_em": agora_iso()})
        doc = ref.get().to_dict() or {}
        return {k: doc.get(k) for k in ("id", "nome", "produto_id", "produto_nome", "horario_padrao", "prioridade", "observacoes", "ativo")}

    def excluir_empresa(self, empresa_id: str) -> None:
        ref = self.db.collection("empresas_recorrentes").document(str(empresa_id))
        if not ref.get().exists:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        ref.delete()
        for d in self.db.collection("cronogramas_diarios").stream():
            if str((d.to_dict() or {}).get("empresa_id")) == str(empresa_id):
                d.reference.delete()

    def obter_grade_empresa(self, empresa_id: str, mes_str: str) -> dict[str, Any]:
        ano, mes_num = validar_mes_iso(mes_str)
        _, num_dias = calendar.monthrange(ano, mes_num)
        inicio = f"{ano:04d}-{mes_num:02d}-01"
        fim = f"{ano:04d}-{mes_num:02d}-{num_dias:02d}"
        eref = self.db.collection("empresas_recorrentes").document(str(empresa_id))
        esnap = eref.get()
        if not esnap.exists:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        emp = esnap.to_dict() or {}
        mapa: dict[str, dict[str, Any]] = {}
        for d in self.db.collection("cronogramas_diarios").stream():
            r = d.to_dict() or {}
            if str(r.get("empresa_id")) == str(empresa_id) and inicio <= str(r.get("data", "")) <= fim:
                mapa[r["data"]] = r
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
                    "quantidade": reg.get("quantidade") if reg else None,
                    "sem_entrega": bool(reg.get("sem_entrega", False)) if reg else False,
                    "pronta": bool(reg.get("pronta", False)) if reg else False,
                    "concluida": bool(reg.get("concluida", False)) if reg else False,
                }
            )
        return {
            "empresa": {k: emp.get(k) for k in ("id", "nome", "produto_id", "produto_nome", "horario_padrao", "prioridade", "observacoes", "ativo")},
            "mes": mes_str,
            "mes_label": f"{MESES_PT[mes_num]} / {ano}",
            "dias": dias,
        }

    def salvar_dia_grade(self, empresa_id: str, data_str: str, payload: dict[str, Any]) -> None:
        if not self.db.collection("empresas_recorrentes").document(str(empresa_id)).get().exists:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        doc_id = self._cron_doc_id(empresa_id, data_str)
        ref = self.db.collection("cronogramas_diarios").document(doc_id)
        if payload.get("limpar"):
            ref.delete()
            return
        snap = ref.get()
        atual = snap.to_dict() or {} if snap.exists else None
        if (payload.get("concluida") is not None or payload.get("pronta") is not None) and payload.get("quantidade") is None and not payload.get("sem_entrega") and atual:
            qtd = atual.get("quantidade")
            sem_ent = bool(atual.get("sem_entrega", False))
            conc = bool(payload["concluida"]) if payload.get("concluida") is not None else bool(atual.get("concluida", False))
            pronta = bool(payload["pronta"]) if payload.get("pronta") is not None else (True if conc else bool(atual.get("pronta", False)))
        else:
            sem_ent = bool(payload.get("sem_entrega", False))
            qtd = None if sem_ent else payload.get("quantidade")
            if not sem_ent and (qtd is None or qtd <= 0):
                raise HTTPException(status_code=400, detail="Informe a quantidade ou marque como NÃO.")
            conc = bool(payload["concluida"]) if payload.get("concluida") is not None else bool((atual or {}).get("concluida", False))
            pronta = bool(payload["pronta"]) if payload.get("pronta") is not None else (True if conc else bool((atual or {}).get("pronta", False)))
        ref.set(
            {
                "id": doc_id,
                "empresa_id": int(empresa_id) if str(empresa_id).isdigit() else empresa_id,
                "data": data_str,
                "quantidade": qtd,
                "sem_entrega": sem_ent,
                "pronta": pronta,
                "concluida": conc,
                "updated_at": agora_iso(),
            }
        )

    def salvar_lote_grade(self, empresa_id: str, mes_str: str, dias: list[dict[str, Any]]) -> int:
        ano, mes_num = validar_mes_iso(mes_str)
        _, num_dias = calendar.monthrange(ano, mes_num)
        if not self.db.collection("empresas_recorrentes").document(str(empresa_id)).get().exists:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        agora = agora_iso()
        batch = self.db.batch()
        aplicados = 0
        emp_id_val = int(empresa_id) if str(empresa_id).isdigit() else empresa_id
        for it in dias:
            if it["dia"] > num_dias:
                continue
            d_iso = f"{ano:04d}-{mes_num:02d}-{it['dia']:02d}"
            sem_ent = bool(it.get("sem_entrega", False))
            qtd = None if sem_ent else it.get("quantidade")
            if not sem_ent and (qtd is None or qtd <= 0):
                continue
            doc_id = self._cron_doc_id(empresa_id, d_iso)
            batch.set(
                self.db.collection("cronogramas_diarios").document(doc_id),
                {
                    "id": doc_id,
                    "empresa_id": emp_id_val,
                    "data": d_iso,
                    "quantidade": qtd,
                    "sem_entrega": sem_ent,
                    "pronta": False,
                    "concluida": False,
                    "updated_at": agora,
                },
                merge=True,
            )
            aplicados += 1
        if aplicados > 0:
            batch.commit()
        return aplicados

    # --- Config IA & Config Sistema ---
    def carregar_config_ia(self) -> dict[str, Any]:
        snap = self.db.collection("config").document("ia").get()
        if not snap.exists:
            return {**IA_CONFIG_PADRAO, "foto_url": None, "atualizado_em": agora_iso()}
        d = snap.to_dict() or {}
        return {
            "nome": d.get("nome", IA_CONFIG_PADRAO["nome"]),
            "papel": d.get("papel", IA_CONFIG_PADRAO["papel"]),
            "personalidade": d.get("personalidade", IA_CONFIG_PADRAO["personalidade"]),
            "foto_url": d.get("foto_url"),
            "atualizado_em": d.get("atualizado_em", agora_iso()),
        }

    def salvar_config_ia(self, nome: str, papel: str, personalidade: str) -> dict[str, Any]:
        self.db.collection("config").document("ia").set(
            {"nome": nome, "papel": papel, "personalidade": personalidade, "atualizado_em": agora_iso()},
            merge=True,
        )
        return self.carregar_config_ia()

    def atualizar_foto_ia(self, nova_url: Optional[str]) -> tuple[dict[str, Any], Optional[str]]:
        antiga = self.carregar_config_ia().get("foto_url")
        self.db.collection("config").document("ia").set(
            {"foto_url": nova_url, "atualizado_em": agora_iso()},
            merge=True,
        )
        return self.carregar_config_ia(), antiga

    def carregar_config_sistema(self) -> dict[str, Any]:
        snap = self.db.collection("config").document("sistema").get()
        d = snap.to_dict() or {} if snap.exists else {}
        horarios = d.get("horarios_alarme") or list(SISTEMA_CONFIG_PADRAO["horarios_alarme"])
        return {
            "horarios_alarme": sorted({str(h).strip() for h in horarios if re.fullmatch(r"\d{2}:\d{2}", str(h).strip())}),
            "alarme_ativo": bool(d.get("alarme_ativo", True)),
            "alarme_som": bool(d.get("alarme_som", True)),
            "aviso_antecedencia_min": int(d.get("aviso_antecedencia_min") or 30),
            "pin_padrao": str(d.get("pin_patroa") or SISTEMA_CONFIG_PADRAO["pin_patroa"]) == SISTEMA_CONFIG_PADRAO["pin_patroa"],
        }

    def salvar_config_sistema(self, horarios: list[str], alarme_ativo: bool, alarme_som: bool, antecedencia: int) -> dict[str, Any]:
        self.db.collection("config").document("sistema").set(
            {
                "horarios_alarme": horarios,
                "alarme_ativo": bool(alarme_ativo),
                "alarme_som": bool(alarme_som),
                "aviso_antecedencia_min": antecedencia,
                "atualizado_em": agora_iso(),
            },
            merge=True,
        )
        return self.carregar_config_sistema()

    def obter_pin_patroa(self) -> str:
        snap = self.db.collection("config").document("sistema").get()
        d = snap.to_dict() or {} if snap.exists else {}
        return str(d.get("pin_patroa") or SISTEMA_CONFIG_PADRAO["pin_patroa"])

    def salvar_pin_patroa(self, pin_novo: str) -> None:
        self.db.collection("config").document("sistema").set(
            {"pin_patroa": pin_novo, "atualizado_em": agora_iso()},
            merge=True,
        )


# ---------------------------------------------------------------------------
# Implementação 3: Supabase (PostgreSQL via PostgREST HTTPS — Grátis s/ Cartão)
# ---------------------------------------------------------------------------

class SupabaseStore(PadariaStoreBase):
    backend_nome = "supabase"

    def __init__(self, url: str, service_key: str, http_client: Optional[Any] = None) -> None:
        super().__init__()
        import httpx

        self.base_url = url.rstrip("/")
        self.rest_url = f"{self.base_url}/rest/v1"
        self.service_key = service_key
        self._client = http_client or httpx.Client(timeout=20.0)

    def info_conexao(self) -> dict[str, Any]:
        return {
            "backend": "supabase",
            "detalhe": self.base_url,
            "backups_locais": False,
        }

    def criar_backup_diario(self, max_backups: int = MAX_BACKUPS_DIARIOS) -> Optional[Path]:
        return None

    def _headers(self, prefer: Optional[str] = None) -> dict[str, str]:
        h = {
            "apikey": self.service_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        # Chaves novas (sb_secret_...) são opacas (não-JWT) e vão APENAS no header apikey.
        # Chaves legadas (service_role JWT: eyJ...) exigem também Authorization: Bearer.
        if not self.service_key.startswith("sb_") and self.service_key.count(".") == 2:
            h["Authorization"] = f"Bearer {self.service_key}"
        if prefer:
            h["Prefer"] = prefer
        return h

    def _req(
        self,
        method: str,
        table: str,
        params: Optional[dict[str, str]] = None,
        json_body: Any = None,
        prefer: Optional[str] = None,
    ) -> Any:
        resp = self._client.request(
            method,
            f"{self.rest_url}/{table}",
            params=params,
            json=json_body,
            headers=self._headers(prefer),
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"Erro no Supabase ({table} {resp.status_code}): {resp.text[:240]}",
            )
        if not resp.content:
            return None
        return resp.json()

    def inicializar(self) -> None:
        agora = agora_iso()
        # Popula os 59 produtos base se a tabela estiver vazia
        existentes = self._req("GET", "produtos", params={"select": "id", "limit": "1"}) or []
        if not existentes:
            itens = carregar_catalogo_base_json()
            if itens:
                lote = [
                    {
                        "id": it["id"],
                        "nome": it["nome"],
                        "categoria": it["categoria"],
                        "modo_padrao": it.get("modo_padrao", "unidade"),
                        "unidades_por_tela": it.get("unidades_por_tela"),
                        "foto_url": None,
                        "ativo": bool(it.get("ativo", True)),
                        "ordem": idx,
                        "criado_em": agora,
                        "atualizado_em": agora,
                    }
                    for idx, it in enumerate(itens)
                ]
                self._req(
                    "POST",
                    "produtos",
                    params={"on_conflict": "id"},
                    json_body=lote,
                    prefer="resolution=ignore-duplicates",
                )

        # Config padrão da IA (Bruna) e do Sistema (Alarme/PIN)
        self._req(
            "POST",
            "config_ia",
            params={"on_conflict": "id"},
            json_body={
                "id": 1,
                "nome": IA_CONFIG_PADRAO["nome"],
                "papel": IA_CONFIG_PADRAO["papel"],
                "personalidade": IA_CONFIG_PADRAO["personalidade"],
                "foto_url": None,
                "atualizado_em": agora,
            },
            prefer="resolution=ignore-duplicates",
        )
        self._req(
            "POST",
            "config_sistema",
            params={"on_conflict": "id"},
            json_body={
                "id": 1,
                "pin_patroa": SISTEMA_CONFIG_PADRAO["pin_patroa"],
                "horarios_alarme_json": SISTEMA_CONFIG_PADRAO["horarios_alarme"],
                "alarme_ativo": True,
                "alarme_som": True,
                "aviso_antecedencia_min": SISTEMA_CONFIG_PADRAO["aviso_antecedencia_min"],
                "atualizado_em": agora,
            },
            prefer="resolution=ignore-duplicates",
        )

    def _sync_pd(self, data_str: str, produto_id: str) -> None:
        forns = (
            self._req(
                "GET",
                "fornadas",
                params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}", "order": "id.asc"},
            )
            or []
        )
        soma_telas = sum(int(f.get("qtd_telas") or 0) for f in forns)
        soma_soltos = sum(int(f.get("soltos") or 0) for f in forns)
        soma_unidades = sum(int(f.get("total_unidades") or 0) for f in forns)
        ultimo_un_tela = next(
            (f.get("unidades_por_tela") for f in reversed(forns) if f.get("unidades_por_tela")),
            None,
        )
        atual = (
            self._req(
                "GET",
                "producao_diaria",
                params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}", "select": "pronto"},
            )
            or []
        )
        pronto_atual = bool(atual[0].get("pronto", False)) if atual else False
        self._req(
            "POST",
            "producao_diaria",
            params={"on_conflict": "data,produto_id"},
            json_body={
                "data": data_str,
                "produto_id": produto_id,
                "qtd_telas": soma_telas,
                "un_por_tela": ultimo_un_tela,
                "qtd_soltos": soma_soltos,
                "total_unidades": soma_unidades,
                "pronto": pronto_atual,
                "updated_at": agora_iso(),
            },
            prefer="resolution=merge-duplicates",
        )

    def _capturar_snapshot_dia(self, data_str: str) -> dict[str, Any]:
        pds = self._req("GET", "producao_diaria", params={"data": f"eq.{data_str}"}) or []
        forns = self._req("GET", "fornadas", params={"data": f"eq.{data_str}", "order": "id.asc"}) or []
        return {"data": data_str, "producao_diaria": pds, "fornadas": forns}

    def _restaurar_snapshot_dia(self, snapshot: dict[str, Any]) -> str:
        data_str = snapshot["data"]
        self._req("DELETE", "fornadas", params={"data": f"eq.{data_str}"})
        self._req("DELETE", "producao_diaria", params={"data": f"eq.{data_str}"})
        if snapshot["producao_diaria"]:
            lote_pd = [
                {
                    "data": r["data"],
                    "produto_id": r["produto_id"],
                    "qtd_telas": r["qtd_telas"],
                    "un_por_tela": r.get("un_por_tela"),
                    "qtd_soltos": r["qtd_soltos"],
                    "total_unidades": r["total_unidades"],
                    "pronto": bool(r.get("pronto", False)),
                    "updated_at": r["updated_at"],
                }
                for r in snapshot["producao_diaria"]
            ]
            self._req("POST", "producao_diaria", json_body=lote_pd)
        if snapshot["fornadas"]:
            lote_f = [
                {
                    "data": f["data"],
                    "produto_id": f["produto_id"],
                    "modo": f["modo"],
                    "qtd_telas": f["qtd_telas"],
                    "unidades_por_tela": f.get("unidades_por_tela"),
                    "soltos": f["soltos"],
                    "total_unidades": f["total_unidades"],
                    "origem": f.get("origem", "balcao"),
                    "criado_em": f["criado_em"],
                }
                for f in snapshot["fornadas"]
            ]
            self._req("POST", "fornadas", json_body=lote_f)
        return data_str

    @staticmethod
    def _ser_prod(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"],
            "nome": r["nome"],
            "categoria": r["categoria"],
            "modo_padrao": r.get("modo_padrao", "unidade"),
            "unidades_por_tela": r.get("unidades_por_tela"),
            "foto_url": r.get("foto_url"),
            "ativo": bool(r.get("ativo", True)),
            "ordem": int(r.get("ordem", 0)),
        }

    # --- Produtos ---
    def listar_todos_produtos(self) -> list[dict[str, Any]]:
        rows = self._req("GET", "produtos", params={"order": "ordem.asc,nome.asc"}) or []
        return [self._ser_prod(r) for r in rows]

    def criar_produto(self, nome: str, categoria: str, modo_padrao: str, unidades_por_tela: Optional[int], ativo: bool) -> dict[str, Any]:
        todos = self.listar_todos_produtos()
        ids = {p["id"] for p in todos}
        base_id = gerar_slug(nome)
        pid = base_id
        contador = 2
        while pid in ids:
            pid = f"{base_id}-{contador}"
            contador += 1
        max_ordem = max((p["ordem"] for p in todos), default=0)
        agora = agora_iso()
        criado = self._req(
            "POST",
            "produtos",
            json_body={
                "id": pid,
                "nome": nome,
                "categoria": categoria,
                "modo_padrao": modo_padrao,
                "unidades_por_tela": unidades_por_tela,
                "foto_url": None,
                "ativo": bool(ativo),
                "ordem": max_ordem + 1,
                "criado_em": agora,
                "atualizado_em": agora,
            },
            prefer="return=representation",
        )
        return self._ser_prod(criado[0])

    def atualizar_produto(
        self,
        produto_id: str,
        nome: Optional[str],
        categoria: Optional[str],
        modo_padrao: Optional[str],
        unidades_por_tela: Optional[int],
        limpar_unidades_por_tela: bool,
        ativo: Optional[bool],
    ) -> dict[str, Any]:
        rows = self._req("GET", "produtos", params={"id": f"eq.{produto_id}"}) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        atual = rows[0]
        n = nome.strip() if nome is not None else atual["nome"]
        c = categoria.strip() if categoria is not None else atual["categoria"]
        if not n or not c:
            raise HTTPException(status_code=400, detail="Nome e categoria não podem ficar vazios.")
        mp = modo_padrao if modo_padrao is not None else atual["modo_padrao"]
        un_t = None if limpar_unidades_por_tela else (unidades_por_tela if unidades_por_tela is not None else atual.get("unidades_por_tela"))
        at = bool(ativo) if ativo is not None else bool(atual.get("ativo", True))
        upd = self._req(
            "PATCH",
            "produtos",
            params={"id": f"eq.{produto_id}"},
            json_body={
                "nome": n,
                "categoria": c,
                "modo_padrao": mp,
                "unidades_por_tela": un_t,
                "ativo": at,
                "atualizado_em": agora_iso(),
            },
            prefer="return=representation",
        )
        return self._ser_prod(upd[0])

    def atualizar_foto_produto(self, produto_id: str, nova_url: Optional[str]) -> tuple[dict[str, Any], Optional[str]]:
        rows = self._req("GET", "produtos", params={"id": f"eq.{produto_id}"}) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        antiga = rows[0].get("foto_url")
        upd = self._req(
            "PATCH",
            "produtos",
            params={"id": f"eq.{produto_id}"},
            json_body={"foto_url": nova_url, "atualizado_em": agora_iso()},
            prefer="return=representation",
        )
        return self._ser_prod(upd[0]), antiga

    def excluir_produto(self, produto_id: str) -> tuple[str, Optional[str]]:
        rows = self._req("GET", "produtos", params={"id": f"eq.{produto_id}"}) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        nome, foto = rows[0]["nome"], rows[0].get("foto_url")
        self._req("DELETE", "produtos", params={"id": f"eq.{produto_id}"})
        return nome, foto

    # --- Produção Diária ---
    def carregar_producao_dia(self, data_str: str) -> dict[str, Any]:
        prods_map = {p["id"]: p for p in self.listar_todos_produtos()}
        pds = self._req("GET", "producao_diaria", params={"data": f"eq.{data_str}"}) or []
        forns = self._req("GET", "fornadas", params={"data": f"eq.{data_str}", "order": "id.asc"}) or []
        por_prod: dict[str, list[dict[str, Any]]] = {}
        for f in forns:
            por_prod.setdefault(f["produto_id"], []).append(f)

        itens = []
        for r in pds:
            prod = prods_map.get(r["produto_id"])
            if not prod:
                continue
            f_list = por_prod.get(prod["id"], [])
            itens.append(
                {
                    "registro_id": r["id"],
                    "produto": prod,
                    "total_unidades": int(r.get("total_unidades") or 0),
                    "total_telas": int(r.get("qtd_telas") or 0),
                    "un_por_tela": r.get("un_por_tela"),
                    "total_soltos": int(r.get("qtd_soltos") or 0),
                    "pronto": bool(r.get("pronto", False)),
                    "qtd_fornadas": len(f_list),
                    "updated_at": r.get("updated_at", ""),
                    "fornadas": f_list,
                }
            )
        itens.sort(key=lambda x: (1 if x["pronto"] else 0, x["produto"]["ordem"], x["produto"]["nome"].lower()))
        return {
            "data": data_str,
            "totais": {
                "produtos_selecionados": len(itens),
                "produtos_lancados": sum(1 for i in itens if i["total_unidades"] > 0),
                "produtos_prontos": sum(1 for i in itens if i["pronto"]),
                "total_unidades": sum(i["total_unidades"] for i in itens),
                "total_telas": sum(i["total_telas"] for i in itens),
                "total_soltos": sum(i["total_soltos"] for i in itens),
                "total_fornadas": sum(i["qtd_fornadas"] for i in itens),
            },
            "itens": itens,
        }

    def alternar_produto_do_dia(self, data_str: str, produto_id: str, forcar_remocao: bool) -> dict[str, Any]:
        prods = self._req("GET", "produtos", params={"id": f"eq.{produto_id}"}) or []
        if not prods:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        regs = self._req("GET", "producao_diaria", params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"}) or []
        undo_id = None
        if regs:
            if int(regs[0].get("total_unidades") or 0) > 0 and not forcar_remocao:
                raise HTTPException(
                    status_code=409,
                    detail="Este produto já possui fornadas lançadas hoje. Zere as fornadas ou confirme a remoção.",
                )
            snap = self._capturar_snapshot_dia(data_str)
            self._req("DELETE", "fornadas", params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"})
            self._req("DELETE", "producao_diaria", params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"})
            undo_id = self._registrar_undo(snap, f"Remoção de {prods[0]['nome']}")
            selecionado = False
        else:
            self._req(
                "POST",
                "producao_diaria",
                params={"on_conflict": "data,produto_id"},
                json_body={
                    "data": data_str,
                    "produto_id": produto_id,
                    "qtd_telas": 0,
                    "un_por_tela": None,
                    "qtd_soltos": 0,
                    "total_unidades": 0,
                    "pronto": False,
                    "updated_at": agora_iso(),
                },
                prefer="resolution=merge-duplicates",
            )
            selecionado = True
        return {"data": data_str, "produto_id": produto_id, "selecionado": selecionado, "undo_id": undo_id}

    def remover_produto_do_dia(self, data_str: str, produto_id: str) -> dict[str, Any]:
        prods = self._req("GET", "produtos", params={"id": f"eq.{produto_id}"}) or []
        nome = prods[0]["nome"] if prods else produto_id
        snap = self._capturar_snapshot_dia(data_str)
        self._req("DELETE", "fornadas", params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"})
        self._req("DELETE", "producao_diaria", params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"})
        undo_id = self._registrar_undo(snap, f"Remoção de {nome}")
        return {"removido": True, "produto_id": produto_id, "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def lancar_fornada(
        self,
        data_str: str,
        produto_id: str,
        modo: str,
        qtd_telas: int,
        un_tela: Optional[int],
        soltos: int,
        total_unidades: int,
        salvar_padrao: bool,
        origem: str,
    ) -> dict[str, Any]:
        prods = self._req("GET", "produtos", params={"id": f"eq.{produto_id}"}) or []
        if not prods:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        snap = self._capturar_snapshot_dia(data_str)
        agora = agora_iso()
        criado = self._req(
            "POST",
            "fornadas",
            json_body={
                "data": data_str,
                "produto_id": produto_id,
                "modo": modo,
                "qtd_telas": qtd_telas,
                "unidades_por_tela": un_tela,
                "soltos": soltos,
                "total_unidades": total_unidades,
                "origem": origem,
                "criado_em": agora,
            },
            prefer="return=representation",
        )
        self._sync_pd(data_str, produto_id)
        if salvar_padrao and modo == "tela" and un_tela:
            self._req(
                "PATCH",
                "produtos",
                params={"id": f"eq.{produto_id}"},
                json_body={"unidades_por_tela": un_tela, "modo_padrao": "tela", "atualizado_em": agora},
            )
        undo_id = self._registrar_undo(snap, f"Lançamento em {prods[0]['nome']}")
        return {"fornada": criado[0], "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def editar_fornada(
        self,
        fornada_id: str,
        modo: str,
        qtd_telas: int,
        un_tela: Optional[int],
        soltos: int,
        total_unidades: int,
        salvar_padrao: bool,
    ) -> dict[str, Any]:
        rows = self._req("GET", "fornadas", params={"id": f"eq.{fornada_id}"}) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Fornada não encontrada.")
        atual = rows[0]
        snap = self._capturar_snapshot_dia(atual["data"])
        upd = self._req(
            "PATCH",
            "fornadas",
            params={"id": f"eq.{fornada_id}"},
            json_body={
                "modo": modo,
                "qtd_telas": qtd_telas,
                "unidades_por_tela": un_tela,
                "soltos": soltos,
                "total_unidades": total_unidades,
            },
            prefer="return=representation",
        )
        self._sync_pd(atual["data"], atual["produto_id"])
        if salvar_padrao and modo == "tela" and un_tela:
            self._req(
                "PATCH",
                "produtos",
                params={"id": f"eq.{atual['produto_id']}"},
                json_body={"unidades_por_tela": un_tela, "modo_padrao": "tela", "atualizado_em": agora_iso()},
            )
        undo_id = self._registrar_undo(snap, "Edição de fornada")
        return {"fornada": upd[0], "undo_id": undo_id, "producao": self.carregar_producao_dia(atual["data"])}

    def excluir_fornada(self, fornada_id: str) -> dict[str, Any]:
        rows = self._req("GET", "fornadas", params={"id": f"eq.{fornada_id}"}) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Fornada não encontrada.")
        atual = rows[0]
        snap = self._capturar_snapshot_dia(atual["data"])
        self._req("DELETE", "fornadas", params={"id": f"eq.{fornada_id}"})
        self._sync_pd(atual["data"], atual["produto_id"])
        undo_id = self._registrar_undo(snap, "Exclusão de fornada")
        return {"excluida_id": fornada_id, "undo_id": undo_id, "producao": self.carregar_producao_dia(atual["data"])}

    def zerar_fornadas_produto(self, data_str: str, produto_id: str) -> dict[str, Any]:
        snap = self._capturar_snapshot_dia(data_str)
        self._req("DELETE", "fornadas", params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"})
        self._sync_pd(data_str, produto_id)
        undo_id = self._registrar_undo(snap, "Zerar produção do item")
        return {"zerado": True, "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def alternar_pronto_produto(self, data_str: str, produto_id: str, pronto: bool) -> dict[str, Any]:
        regs = self._req("GET", "producao_diaria", params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"}) or []
        if regs:
            self._req(
                "PATCH",
                "producao_diaria",
                params={"data": f"eq.{data_str}", "produto_id": f"eq.{produto_id}"},
                json_body={"pronto": bool(pronto), "updated_at": agora_iso()},
            )
        else:
            self._req(
                "POST",
                "producao_diaria",
                json_body={
                    "data": data_str,
                    "produto_id": produto_id,
                    "qtd_telas": 0,
                    "un_por_tela": None,
                    "qtd_soltos": 0,
                    "total_unidades": 0,
                    "pronto": bool(pronto),
                    "updated_at": agora_iso(),
                },
            )
        return {"pronto": pronto, "producao": self.carregar_producao_dia(data_str)}

    def executar_acoes_ia(self, data_str: str, acoes_brutas: list[dict[str, Any]]) -> tuple[list[str], Optional[str], dict[str, Any]]:
        mapa_prods = {p["id"]: p for p in self.listar_todos_produtos()}
        snap = self._capturar_snapshot_dia(data_str)
        agora = agora_iso()
        acoes_executadas: list[str] = []

        for acao in acoes_brutas:
            if not isinstance(acao, dict):
                continue
            tipo = acao.get("tipo")
            pid = acao.get("produto_id")
            if pid not in mapa_prods:
                continue
            prod = mapa_prods[pid]

            if tipo == "selecionar_produto":
                self._req(
                    "POST",
                    "producao_diaria",
                    params={"on_conflict": "data,produto_id"},
                    json_body={"data": data_str, "produto_id": pid, "qtd_telas": 0, "un_por_tela": None, "qtd_soltos": 0, "total_unidades": 0, "pronto": False, "updated_at": agora},
                    prefer="resolution=ignore-duplicates",
                )
                acoes_executadas.append(f"Selecionado: {prod['nome']}")
            elif tipo == "remover_produto_dia":
                self._req("DELETE", "fornadas", params={"data": f"eq.{data_str}", "produto_id": f"eq.{pid}"})
                self._req("DELETE", "producao_diaria", params={"data": f"eq.{data_str}", "produto_id": f"eq.{pid}"})
                acoes_executadas.append(f"Removido do dia: {prod['nome']}")
            elif tipo == "zerar_produto_dia":
                self._req("DELETE", "fornadas", params={"data": f"eq.{data_str}", "produto_id": f"eq.{pid}"})
                self._sync_pd(data_str, pid)
                acoes_executadas.append(f"Zerado no dia: {prod['nome']}")
            elif tipo == "lancar_fornada":
                modo = acao.get("modo") if acao.get("modo") in ("tela", "unidade") else "unidade"
                qtd_telas = int(acao.get("qtd_telas") or 0)
                un_tela = int(acao["unidades_por_tela"]) if acao.get("unidades_por_tela") is not None else (prod.get("unidades_por_tela") if modo == "tela" else None)
                soltos = int(acao.get("soltos") or 0)
                total_un = int(acao.get("total_unidades") or 0)
                if modo == "tela":
                    if qtd_telas > 0 and (not un_tela or un_tela <= 0):
                        continue
                    total_calc = qtd_telas * (un_tela or 0) + soltos
                    if total_calc <= 0:
                        continue
                    self._req(
                        "POST",
                        "fornadas",
                        json_body={"data": data_str, "produto_id": pid, "modo": "tela", "qtd_telas": qtd_telas, "unidades_por_tela": un_tela, "soltos": soltos, "total_unidades": total_calc, "origem": "balcao", "criado_em": agora},
                    )
                    if acao.get("salvar_padrao") and un_tela:
                        self._req("PATCH", "produtos", params={"id": f"eq.{pid}"}, json_body={"unidades_por_tela": un_tela, "modo_padrao": "tela", "atualizado_em": agora})
                    self._sync_pd(data_str, pid)
                    acoes_executadas.append(f"+{total_calc} un em {prod['nome']} ({qtd_telas} telas)")
                else:
                    if total_un <= 0:
                        continue
                    self._req(
                        "POST",
                        "fornadas",
                        json_body={"data": data_str, "produto_id": pid, "modo": "unidade", "qtd_telas": 0, "unidades_por_tela": None, "soltos": 0, "total_unidades": total_un, "origem": "balcao", "criado_em": agora},
                    )
                    self._sync_pd(data_str, pid)
                    acoes_executadas.append(f"+{total_un} un em {prod['nome']}")

        undo_id = self._registrar_undo(snap, "Comando da IA") if acoes_executadas else None
        return acoes_executadas, undo_id, self.carregar_producao_dia(data_str)

    def aplicar_itens_foto(self, data_str: str, itens: list[dict[str, Any]]) -> dict[str, Any]:
        mapa_prods = {p["id"]: p for p in self.listar_todos_produtos()}
        snap = self._capturar_snapshot_dia(data_str)
        agora = agora_iso()
        aplicados = 0
        for item in itens:
            pid = item["produto_id"]
            if pid not in mapa_prods:
                continue
            self._req(
                "POST",
                "producao_diaria",
                params={"on_conflict": "data,produto_id"},
                json_body={"data": data_str, "produto_id": pid, "qtd_telas": 0, "un_por_tela": None, "qtd_soltos": 0, "total_unidades": 0, "pronto": False, "updated_at": agora},
                prefer="resolution=ignore-duplicates",
            )
            qtd = item.get("quantidade")
            if qtd and qtd > 0:
                self._req(
                    "POST",
                    "fornadas",
                    json_body={"data": data_str, "produto_id": pid, "modo": "unidade", "qtd_telas": 0, "unidades_por_tela": None, "soltos": 0, "total_unidades": qtd, "origem": "balcao", "criado_em": agora},
                )
                self._sync_pd(data_str, pid)
            aplicados += 1
        undo_id = self._registrar_undo(snap, f"Aplicar foto ({aplicados} itens)")
        return {"aplicados": aplicados, "undo_id": undo_id, "producao": self.carregar_producao_dia(data_str)}

    def _listar_producao_diaria_bruta(self) -> list[dict[str, Any]]:
        return self._req("GET", "producao_diaria") or []

    def _listar_fornadas_brutas(self, inicio: str, fim: str) -> list[dict[str, Any]]:
        todas = self._req("GET", "fornadas") or []
        return [f for f in todas if inicio <= str(f.get("data", "")) <= fim]

    # --- Encomendas & Empresas ---
    @staticmethod
    def _ser_avulsa(row: dict[str, Any], data_ref: str) -> dict[str, Any]:
        raw_itens = row.get("itens_json")
        if isinstance(raw_itens, str):
            try:
                itens = json.loads(raw_itens)
            except json.JSONDecodeError:
                itens = []
        else:
            itens = raw_itens or []
        concluida = bool(row.get("concluida", False))
        pronta = True if concluida else bool(row.get("pronta", False))
        urgencia, atrasada, minutos_restantes = classificar_urgencia_entrega(
            row["data"], row.get("horario", ""), concluida, pronta, data_ref
        )
        return {
            "tipo": "avulsa",
            "id": row["id"],
            "chave": f"avulsa-{row['id']}",
            "nome": row["nome"],
            "endereco": row.get("endereco", ""),
            "telefone": row.get("telefone", ""),
            "data": row["data"],
            "horario": row.get("horario", ""),
            "itens": itens,
            "total_unidades": sum(int(i.get("quantidade") or 0) for i in itens),
            "valor_total": float(row.get("valor_total") or 0),
            "valor_entrada": float(row.get("valor_entrada") or 0),
            "status_pagamento": row.get("status_pagamento", "pagar_na_retirada"),
            "prioridade": row.get("prioridade", "normal"),
            "urgencia": urgencia,
            "minutos_restantes": minutos_restantes,
            "observacoes": row.get("observacoes", ""),
            "pronta": pronta,
            "concluida": concluida,
            "atrasada": atrasada,
            "eh_hoje": row["data"] == data_ref,
            "atualizado_em": row.get("atualizado_em", ""),
        }

    def listar_encomendas_unificadas(self, data_ref: str, apenas_data: Optional[str] = None) -> list[dict[str, Any]]:
        av_params = {"data": f"eq.{apenas_data}"} if apenas_data else None
        av_rows = self._req("GET", "encomendas_avulsas", params=av_params) or []
        unificadas = [self._ser_avulsa(r, data_ref) for r in av_rows]

        emps = {str(e["id"]): e for e in self.listar_empresas() if e["ativo"]}
        lim_p = (date.fromisoformat(data_ref) - timedelta(days=3)).isoformat()
        lim_f = (date.fromisoformat(data_ref) + timedelta(days=31)).isoformat()
        cr_params = {"data": f"eq.{apenas_data}"} if apenas_data else None
        cr_rows = self._req("GET", "cronogramas_diarios", params=cr_params) or []

        for r in cr_rows:
            if r.get("sem_entrega") or int(r.get("quantidade") or 0) <= 0:
                continue
            dt = str(r.get("data") or "")
            if not apenas_data and not (lim_p <= dt <= lim_f):
                continue
            emp = emps.get(str(r.get("empresa_id")))
            if not emp:
                continue
            concluida = bool(r.get("concluida", False))
            pronta = True if concluida else bool(r.get("pronta", False))
            urgencia, atrasada, minutos_restantes = classificar_urgencia_entrega(
                dt, emp["horario_padrao"], concluida, pronta, data_ref
            )
            unificadas.append(
                {
                    "tipo": "recorrente",
                    "id": r["id"],
                    "empresa_id": emp["id"],
                    "chave": f"rec-{emp['id']}-{dt}",
                    "nome": emp["nome"],
                    "endereco": "",
                    "telefone": "",
                    "data": dt,
                    "horario": emp["horario_padrao"],
                    "itens": [{"produto_id": emp.get("produto_id"), "nome": emp["produto_nome"], "quantidade": int(r["quantidade"])}],
                    "total_unidades": int(r["quantidade"]),
                    "valor_total": 0.0,
                    "valor_entrada": 0.0,
                    "status_pagamento": "pago",
                    "prioridade": emp["prioridade"],
                    "urgencia": urgencia,
                    "minutos_restantes": minutos_restantes,
                    "observacoes": emp["observacoes"],
                    "pronta": pronta,
                    "concluida": concluida,
                    "atrasada": atrasada,
                    "eh_hoje": dt == data_ref,
                    "atualizado_em": r.get("updated_at", ""),
                }
            )
        unificadas.sort(key=chave_ordem_entrega)
        return unificadas

    def criar_encomenda_avulsa(self, dados: dict[str, Any]) -> dict[str, Any]:
        agora = agora_iso()
        criado = self._req(
            "POST",
            "encomendas_avulsas",
            json_body={
                "nome": dados["nome"],
                "endereco": dados["endereco"],
                "telefone": dados["telefone"],
                "data": dados["data"],
                "horario": dados["horario"],
                "itens_json": dados["itens"],
                "valor_total": dados["valor_total"],
                "valor_entrada": dados["valor_entrada"],
                "status_pagamento": dados["status_pagamento"],
                "prioridade": dados["prioridade"],
                "observacoes": dados["observacoes"],
                "pronta": bool(dados.get("concluida", False)),
                "concluida": bool(dados.get("concluida", False)),
                "criado_em": agora,
                "atualizado_em": agora,
            },
            prefer="return=representation",
        )
        return self._ser_avulsa(criado[0], hoje_iso())

    def atualizar_encomenda_avulsa(self, encomenda_id: str, dados: dict[str, Any]) -> dict[str, Any]:
        upd = self._req(
            "PATCH",
            "encomendas_avulsas",
            params={"id": f"eq.{encomenda_id}"},
            json_body={
                "nome": dados["nome"],
                "endereco": dados["endereco"],
                "telefone": dados["telefone"],
                "data": dados["data"],
                "horario": dados["horario"],
                "itens_json": dados["itens"],
                "valor_total": dados["valor_total"],
                "valor_entrada": dados["valor_entrada"],
                "status_pagamento": dados["status_pagamento"],
                "prioridade": dados["prioridade"],
                "observacoes": dados["observacoes"],
                "concluida": bool(dados.get("concluida", False)),
                "atualizado_em": agora_iso(),
            },
            prefer="return=representation",
        )
        if not upd:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
        return self._ser_avulsa(upd[0], hoje_iso())

    def patch_encomenda_avulsa(self, encomenda_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        body: dict[str, Any] = {"atualizado_em": agora_iso()}
        if patch.get("concluida") is not None:
            body["concluida"] = bool(patch["concluida"])
            if patch["concluida"]:
                body["pronta"] = True
        if patch.get("pronta") is not None:
            body["pronta"] = bool(patch["pronta"])
        if patch.get("status_pagamento"):
            body["status_pagamento"] = patch["status_pagamento"]
        if patch.get("prioridade"):
            body["prioridade"] = patch["prioridade"]
        upd = self._req(
            "PATCH",
            "encomendas_avulsas",
            params={"id": f"eq.{encomenda_id}"},
            json_body=body,
            prefer="return=representation",
        )
        if not upd:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
        return self._ser_avulsa(upd[0], hoje_iso())

    def excluir_encomenda_avulsa(self, encomenda_id: str) -> None:
        rows = self._req("GET", "encomendas_avulsas", params={"id": f"eq.{encomenda_id}", "select": "id"}) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Encomenda não encontrada.")
        self._req("DELETE", "encomendas_avulsas", params={"id": f"eq.{encomenda_id}"})

    def listar_empresas(self) -> list[dict[str, Any]]:
        rows = self._req("GET", "empresas_recorrentes", params={"order": "ativo.desc,nome.asc"}) or []
        return [
            {
                "id": r["id"],
                "nome": r["nome"],
                "produto_id": r.get("produto_id"),
                "produto_nome": r["produto_nome"],
                "horario_padrao": r.get("horario_padrao", ""),
                "prioridade": r.get("prioridade", "alta"),
                "observacoes": r.get("observacoes", ""),
                "ativo": bool(r.get("ativo", True)),
            }
            for r in rows
        ]

    def criar_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        agora = agora_iso()
        criado = self._req(
            "POST",
            "empresas_recorrentes",
            json_body={
                "nome": dados["nome"],
                "produto_id": dados.get("produto_id"),
                "produto_nome": dados["produto_nome"],
                "horario_padrao": dados.get("horario_padrao", ""),
                "prioridade": dados.get("prioridade", "alta"),
                "observacoes": dados.get("observacoes", ""),
                "ativo": bool(dados.get("ativo", True)),
                "criado_em": agora,
                "atualizado_em": agora,
            },
            prefer="return=representation",
        )
        r = criado[0]
        return {k: r.get(k) for k in ("id", "nome", "produto_id", "produto_nome", "horario_padrao", "prioridade", "observacoes", "ativo")}

    def atualizar_empresa(self, empresa_id: str, dados: dict[str, Any]) -> dict[str, Any]:
        upd = self._req(
            "PATCH",
            "empresas_recorrentes",
            params={"id": f"eq.{empresa_id}"},
            json_body={
                "nome": dados["nome"],
                "produto_id": dados.get("produto_id"),
                "produto_nome": dados["produto_nome"],
                "horario_padrao": dados.get("horario_padrao", ""),
                "prioridade": dados.get("prioridade", "alta"),
                "observacoes": dados.get("observacoes", ""),
                "ativo": bool(dados.get("ativo", True)),
                "atualizado_em": agora_iso(),
            },
            prefer="return=representation",
        )
        if not upd:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        r = upd[0]
        return {k: r.get(k) for k in ("id", "nome", "produto_id", "produto_nome", "horario_padrao", "prioridade", "observacoes", "ativo")}

    def excluir_empresa(self, empresa_id: str) -> None:
        rows = self._req("GET", "empresas_recorrentes", params={"id": f"eq.{empresa_id}", "select": "id"}) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        self._req("DELETE", "empresas_recorrentes", params={"id": f"eq.{empresa_id}"})

    def obter_grade_empresa(self, empresa_id: str, mes_str: str) -> dict[str, Any]:
        ano, mes_num = validar_mes_iso(mes_str)
        _, num_dias = calendar.monthrange(ano, mes_num)
        inicio = f"{ano:04d}-{mes_num:02d}-01"
        fim = f"{ano:04d}-{mes_num:02d}-{num_dias:02d}"
        emps = self._req("GET", "empresas_recorrentes", params={"id": f"eq.{empresa_id}"}) or []
        if not emps:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        emp = emps[0]
        rows = self._req("GET", "cronogramas_diarios", params={"empresa_id": f"eq.{empresa_id}"}) or []
        mapa = {r["data"]: r for r in rows if inicio <= str(r.get("data", "")) <= fim}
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
                    "quantidade": reg.get("quantidade") if reg else None,
                    "sem_entrega": bool(reg.get("sem_entrega", False)) if reg else False,
                    "pronta": bool(reg.get("pronta", False)) if reg else False,
                    "concluida": bool(reg.get("concluida", False)) if reg else False,
                }
            )
        return {
            "empresa": {k: emp.get(k) for k in ("id", "nome", "produto_id", "produto_nome", "horario_padrao", "prioridade", "observacoes", "ativo")},
            "mes": mes_str,
            "mes_label": f"{MESES_PT[mes_num]} / {ano}",
            "dias": dias,
        }

    def salvar_dia_grade(self, empresa_id: str, data_str: str, payload: dict[str, Any]) -> None:
        emps = self._req("GET", "empresas_recorrentes", params={"id": f"eq.{empresa_id}", "select": "id"}) or []
        if not emps:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        if payload.get("limpar"):
            self._req("DELETE", "cronogramas_diarios", params={"empresa_id": f"eq.{empresa_id}", "data": f"eq.{data_str}"})
            return
        atuais = self._req("GET", "cronogramas_diarios", params={"empresa_id": f"eq.{empresa_id}", "data": f"eq.{data_str}"}) or []
        atual = atuais[0] if atuais else None
        if (payload.get("concluida") is not None or payload.get("pronta") is not None) and payload.get("quantidade") is None and not payload.get("sem_entrega") and atual:
            qtd = atual.get("quantidade")
            sem_ent = bool(atual.get("sem_entrega", False))
            conc = bool(payload["concluida"]) if payload.get("concluida") is not None else bool(atual.get("concluida", False))
            pronta = bool(payload["pronta"]) if payload.get("pronta") is not None else (True if conc else bool(atual.get("pronta", False)))
        else:
            sem_ent = bool(payload.get("sem_entrega", False))
            qtd = None if sem_ent else payload.get("quantidade")
            if not sem_ent and (qtd is None or qtd <= 0):
                raise HTTPException(status_code=400, detail="Informe a quantidade ou marque como NÃO.")
            conc = bool(payload["concluida"]) if payload.get("concluida") is not None else bool((atual or {}).get("concluida", False))
            pronta = bool(payload["pronta"]) if payload.get("pronta") is not None else (True if conc else bool((atual or {}).get("pronta", False)))
        self._req(
            "POST",
            "cronogramas_diarios",
            params={"on_conflict": "empresa_id,data"},
            json_body={
                "empresa_id": int(empresa_id) if str(empresa_id).isdigit() else empresa_id,
                "data": data_str,
                "quantidade": qtd,
                "sem_entrega": sem_ent,
                "pronta": pronta,
                "concluida": conc,
                "updated_at": agora_iso(),
            },
            prefer="resolution=merge-duplicates",
        )

    def salvar_lote_grade(self, empresa_id: str, mes_str: str, dias: list[dict[str, Any]]) -> int:
        ano, mes_num = validar_mes_iso(mes_str)
        _, num_dias = calendar.monthrange(ano, mes_num)
        emps = self._req("GET", "empresas_recorrentes", params={"id": f"eq.{empresa_id}", "select": "id"}) or []
        if not emps:
            raise HTTPException(status_code=404, detail="Empresa não encontrada.")
        agora = agora_iso()
        lote = []
        emp_id_val = int(empresa_id) if str(empresa_id).isdigit() else empresa_id
        for it in dias:
            if it["dia"] > num_dias:
                continue
            d_iso = f"{ano:04d}-{mes_num:02d}-{it['dia']:02d}"
            sem_ent = bool(it.get("sem_entrega", False))
            qtd = None if sem_ent else it.get("quantidade")
            if not sem_ent and (qtd is None or qtd <= 0):
                continue
            lote.append(
                {
                    "empresa_id": emp_id_val,
                    "data": d_iso,
                    "quantidade": qtd,
                    "sem_entrega": sem_ent,
                    "pronta": False,
                    "concluida": False,
                    "updated_at": agora,
                }
            )
        if lote:
            self._req(
                "POST",
                "cronogramas_diarios",
                params={"on_conflict": "empresa_id,data"},
                json_body=lote,
                prefer="resolution=merge-duplicates",
            )
        return len(lote)

    # --- Config IA & Config Sistema ---
    def carregar_config_ia(self) -> dict[str, Any]:
        rows = self._req("GET", "config_ia", params={"id": "eq.1"}) or []
        if not rows:
            return {**IA_CONFIG_PADRAO, "foto_url": None, "atualizado_em": agora_iso()}
        d = rows[0]
        return {
            "nome": d.get("nome", IA_CONFIG_PADRAO["nome"]),
            "papel": d.get("papel", IA_CONFIG_PADRAO["papel"]),
            "personalidade": d.get("personalidade", IA_CONFIG_PADRAO["personalidade"]),
            "foto_url": d.get("foto_url"),
            "atualizado_em": d.get("atualizado_em", agora_iso()),
        }

    def salvar_config_ia(self, nome: str, papel: str, personalidade: str) -> dict[str, Any]:
        self._req(
            "POST",
            "config_ia",
            params={"on_conflict": "id"},
            json_body={"id": 1, "nome": nome, "papel": papel, "personalidade": personalidade, "atualizado_em": agora_iso()},
            prefer="resolution=merge-duplicates",
        )
        return self.carregar_config_ia()

    def atualizar_foto_ia(self, nova_url: Optional[str]) -> tuple[dict[str, Any], Optional[str]]:
        antiga = self.carregar_config_ia().get("foto_url")
        self._req(
            "PATCH",
            "config_ia",
            params={"id": "eq.1"},
            json_body={"foto_url": nova_url, "atualizado_em": agora_iso()},
        )
        return self.carregar_config_ia(), antiga

    def carregar_config_sistema(self) -> dict[str, Any]:
        rows = self._req("GET", "config_sistema", params={"id": "eq.1"}) or []
        d = rows[0] if rows else {}
        horarios = d.get("horarios_alarme_json") or list(SISTEMA_CONFIG_PADRAO["horarios_alarme"])
        if isinstance(horarios, str):
            try:
                horarios = json.loads(horarios)
            except json.JSONDecodeError:
                horarios = ["09:00"]
        return {
            "horarios_alarme": sorted({str(h).strip() for h in horarios if re.fullmatch(r"\d{2}:\d{2}", str(h).strip())}),
            "alarme_ativo": bool(d.get("alarme_ativo", True)),
            "alarme_som": bool(d.get("alarme_som", True)),
            "aviso_antecedencia_min": int(d.get("aviso_antecedencia_min") or 30),
            "pin_padrao": str(d.get("pin_patroa") or SISTEMA_CONFIG_PADRAO["pin_patroa"]) == SISTEMA_CONFIG_PADRAO["pin_patroa"],
        }

    def salvar_config_sistema(self, horarios: list[str], alarme_ativo: bool, alarme_som: bool, antecedencia: int) -> dict[str, Any]:
        self._req(
            "PATCH",
            "config_sistema",
            params={"id": "eq.1"},
            json_body={
                "horarios_alarme_json": horarios,
                "alarme_ativo": bool(alarme_ativo),
                "alarme_som": bool(alarme_som),
                "aviso_antecedencia_min": antecedencia,
                "atualizado_em": agora_iso(),
            },
        )
        return self.carregar_config_sistema()

    def obter_pin_patroa(self) -> str:
        rows = self._req("GET", "config_sistema", params={"id": "eq.1", "select": "pin_patroa"}) or []
        return str(rows[0].get("pin_patroa") or SISTEMA_CONFIG_PADRAO["pin_patroa"]) if rows else SISTEMA_CONFIG_PADRAO["pin_patroa"]

    def salvar_pin_patroa(self, pin_novo: str) -> None:
        self._req(
            "PATCH",
            "config_sistema",
            params={"id": "eq.1"},
            json_body={"pin_patroa": pin_novo, "atualizado_em": agora_iso()},
        )


# ---------------------------------------------------------------------------
# Fábrica Automática: Supabase -> Cloud Firestore -> Fallback SQLite Local
# ---------------------------------------------------------------------------

def criar_store() -> PadariaStoreBase:
    """Seleciona automaticamente: Supabase (grátis s/ cartão) -> Firestore -> SQLite local."""
    load_dotenv(BASE_DIR / ".env", override=False)

    # 1. Prioridade: Supabase (HTTPS, 100% gratuito sem cartão no Render)
    sb_url = (os.getenv("SUPABASE_URL") or "").strip()
    sb_key = (
        os.getenv("SUPABASE_SECRET_KEY")
        or os.getenv("SUPABASE_SERVICE_KEY")
        or os.getenv("SUPABASE_KEY")
        or ""
    ).strip()
    if sb_url and sb_key:
        print(f"[DB] Conectado ao Supabase ({sb_url}).")
        return SupabaseStore(sb_url, sb_key)

    # 2. Alternativa: Firebase Cloud Firestore
    cred_json_raw = (
        os.getenv("FIREBASE_CREDENTIALS_JSON")
        or os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
        or ""
    ).strip()
    cred_path = (os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
    project_id = (os.getenv("FIREBASE_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or "").strip() or None
    storage_bucket = (os.getenv("FIREBASE_STORAGE_BUCKET") or "").strip() or None
    no_cloud_run = bool(os.getenv("K_SERVICE"))
    forcar_firestore = (os.getenv("USE_FIRESTORE") or "").strip().lower() in ("1", "true", "yes", "sim")

    tem_credencial_explicita = bool(cred_json_raw) or (bool(cred_path) and Path(cred_path).is_file())
    usar_adc = no_cloud_run or forcar_firestore

    if tem_credencial_explicita or usar_adc:
        try:
            import firebase_admin
            from firebase_admin import credentials, firestore

            if cred_json_raw:
                cred_info = json.loads(cred_json_raw)
                cred = credentials.Certificate(cred_info)
                project_id = project_id or cred_info.get("project_id")
            elif cred_path and Path(cred_path).is_file():
                cred = credentials.Certificate(cred_path)
            else:
                cred = credentials.ApplicationDefault()

            if not firebase_admin._apps:
                opts: dict[str, Any] = {}
                if project_id:
                    opts["projectId"] = project_id
                if storage_bucket:
                    opts["storageBucket"] = storage_bucket
                firebase_admin.initialize_app(cred, opts or None)

            client = firestore.client()
            proj_final = project_id or getattr(client, "project", "")
            print(f"[DB] Conectado ao Firebase Cloud Firestore (projeto: {proj_final}).")
            return FirestoreStore(client, project_id=proj_final)
        except Exception as exc:
            print(f"[DB] Aviso: falha ao inicializar Firebase ({exc}). Usando fallback SQLite local.")

    # 3. Fallback local: SQLite + backups rotativos
    print(f"[DB] Usando SQLite local em {DB_PATH} (nenhum banco em nuvem configurado).")
    return SQLiteStore(DB_PATH)
