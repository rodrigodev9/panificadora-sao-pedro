from __future__ import annotations

import hmac
import logging
import os
import re
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import ia as modulo_ia
import storage as modulo_storage
from db import (
    BACKUPS_DIR,
    DIAS_SEMANA_PT,
    FOTOS_DIR,
    IA_CONFIG_PADRAO,
    PadariaStoreBase,
    criar_store,
    hoje_iso,
    validar_data_iso,
    validar_mes_iso,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB por imagem
PIN_MAX_TENTATIVAS = 5
PIN_JANELA_SEGUNDOS = 300  # 5 minutos

logger = logging.getLogger("panificadora")
_pin_falhas_por_ip: dict[str, list[float]] = defaultdict(list)

store: PadariaStoreBase = criar_store()


def _ip_cliente(request: Request) -> str:
    encaminhado = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if encaminhado:
        return encaminhado
    return request.client.host if request.client else "desconhecido"


def _checar_limite_pin(ip: str) -> None:
    agora = time.monotonic()
    recentes = [t for t in _pin_falhas_por_ip[ip] if agora - t < PIN_JANELA_SEGUNDOS]
    _pin_falhas_por_ip[ip] = recentes
    if len(recentes) >= PIN_MAX_TENTATIVAS:
        restante = int(PIN_JANELA_SEGUNDOS - (agora - recentes[0])) + 1
        raise HTTPException(
            status_code=429,
            detail=f"Muitas tentativas de PIN incorreto. Aguarde {restante} segundos.",
        )


def _registrar_falha_pin(ip: str) -> None:
    _pin_falhas_por_ip[ip].append(time.monotonic())


def _limpar_falhas_pin(ip: str) -> None:
    _pin_falhas_por_ip.pop(ip, None)


async def _ler_imagem_segura(file: UploadFile, mensagem_vazio: str) -> bytes:
    """Lê upload em blocos com corte imediato se ultrapassar MAX_UPLOAD_BYTES."""
    buffer = bytearray()
    while True:
        bloco = await file.read(1024 * 1024)
        if not bloco:
            break
        buffer.extend(bloco)
        if len(buffer) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Imagem muito grande (máximo 15 MB).")
    if not buffer:
        raise HTTPException(status_code=400, detail=mensagem_vazio)
    return bytes(buffer)


def _sanitizar_erro_ia(exc: Exception, acao: str) -> str:
    """Loga erro no servidor sem expor chaves nem detalhes internos ao navegador."""
    texto = str(exc)
    if "GEMINI_API_KEY" in texto:
        return "Chave da IA não configurada no servidor."
    logger.warning("Falha na IA (%s): %s", acao, type(exc).__name__)
    return f"Não foi possível {acao} agora. Tente novamente em instantes."


# ---------------------------------------------------------------------------
# Utilitários de Texto e Cálculo
# ---------------------------------------------------------------------------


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


def calcular_dados_fornada(
    modo: str,
    qtd_telas: int,
    unidades_por_tela: Optional[int],
    soltos: int,
    total_unidades: Optional[int],
) -> tuple[int, Optional[int], int, int]:
    """Valida e calcula (qtd_telas, unidades_por_tela, soltos, total_unidades) — zero uso de kg."""
    if modo == "tela":
        if qtd_telas > 0 and (unidades_por_tela is None or unidades_por_tela <= 0):
            raise HTTPException(status_code=400, detail="Informe quantas unidades cabem em cada tela.")
        un_tela = unidades_por_tela if qtd_telas > 0 else (unidades_por_tela or None)
        total = (qtd_telas * (un_tela or 0)) + soltos
        if total <= 0:
            raise HTTPException(status_code=400, detail="Informe pelo menos 1 tela ou unidades soltas para lançar.")
        return qtd_telas, un_tela, soltos, total

    if total_unidades is None or total_unidades <= 0:
        raise HTTPException(status_code=400, detail="Informe uma quantidade de unidades maior que zero.")
    return 0, None, 0, total_unidades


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


class ProducaoProntoPatch(BaseModel):
    pronto: bool


class ChatIARequest(BaseModel):
    mensagem: str = Field(..., min_length=1, max_length=2000)
    data: str = Field(default_factory=hoje_iso)
    historico: list[dict[str, str]] = Field(default_factory=list)


class ConfigIAUpdate(BaseModel):
    nome: str = Field(..., min_length=1, max_length=60)
    papel: str = Field(default="", max_length=120)
    personalidade: str = Field(default="", max_length=4000)


class ItemFotoConfirmado(BaseModel):
    produto_id: str = Field(..., min_length=1)
    quantidade: Optional[int] = Field(default=None, ge=1, le=100000)


class AplicarFotoRequest(BaseModel):
    data: str = Field(default_factory=hoje_iso)
    itens: list[ItemFotoConfirmado] = Field(default_factory=list)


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


# ---------------------------------------------------------------------------
# Aplicação FastAPI
# ---------------------------------------------------------------------------

def inicializar_banco() -> None:
    store.inicializar()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    inicializar_banco()
    yield


_em_producao = bool(
    os.getenv("RENDER")
    or os.getenv("K_SERVICE")
    or (os.getenv("AMBIENTE") or "").strip().lower() in ("producao", "production")
)

app = FastAPI(
    title="Panificadora São Pedro — Controle de Produção",
    version="2.0.0",
    lifespan=lifespan,
    docs_url=None if _em_producao else "/docs",
    redoc_url=None if _em_producao else "/redoc",
    openapi_url=None if _em_producao else "/openapi.json",
)


@app.middleware("http")
async def aplicar_headers_seguranca(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), payment=()")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response

STATIC_DIR.mkdir(parents=True, exist_ok=True)
FOTOS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/fotos-produtos/{nome_arq}", include_in_schema=False)
def servir_foto_produto(nome_arq: str):
    conteudo = modulo_storage.ler_foto(nome_arq)
    if conteudo is None:
        raise HTTPException(status_code=404, detail="Foto não encontrada.")
    return Response(
        content=conteudo,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/", include_in_schema=False)
def pagina_inicial():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/manifest.json", include_in_schema=False)
def manifesto_pwa():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "data_servidor": hoje_iso(),
        "banco": store.info_conexao(),
        "storage": modulo_storage.info_storage(),
    }


# ---------------------------------------------------------------------------
# Rotas — Catálogo de Produtos
# ---------------------------------------------------------------------------

@app.get("/api/produtos")
def listar_produtos(
    busca: str = Query(default="", max_length=100),
    categoria: str = Query(default="", max_length=80),
    incluir_inativos: bool = Query(default=False),
):
    return store.listar_produtos_filtrados(busca=busca, categoria=categoria, incluir_inativos=incluir_inativos)


@app.post("/api/produtos", status_code=201)
def criar_produto(payload: ProdutoCreate):
    nome = payload.nome.strip()
    categoria = payload.categoria.strip()
    if not nome or not categoria:
        raise HTTPException(status_code=400, detail="Nome e categoria são obrigatórios.")
    return store.criar_produto(nome, categoria, payload.modo_padrao, payload.unidades_por_tela, payload.ativo)


@app.put("/api/produtos/{produto_id}")
def atualizar_produto(produto_id: str, payload: ProdutoUpdate):
    return store.atualizar_produto(
        produto_id=produto_id,
        nome=payload.nome,
        categoria=payload.categoria,
        modo_padrao=payload.modo_padrao,
        unidades_por_tela=payload.unidades_por_tela,
        limpar_unidades_por_tela=payload.limpar_unidades_por_tela,
        ativo=payload.ativo,
    )


@app.delete("/api/produtos/{produto_id}")
def excluir_produto(produto_id: str):
    nome, foto_antiga = store.excluir_produto(produto_id)
    modulo_storage.remover_foto(foto_antiga)
    return {"excluido": True, "produto_id": produto_id, "nome": nome}


@app.post("/api/produtos/{produto_id}/foto")
async def enviar_foto_produto(produto_id: str, file: UploadFile = File(...)):
    conteudo = await _ler_imagem_segura(file, "Selecione uma imagem válida.")
    nova_url = modulo_storage.salvar_foto(produto_id, conteudo)
    try:
        produto_atualizado, foto_antiga = store.atualizar_foto_produto(produto_id, nova_url)
    except Exception:
        modulo_storage.remover_foto(nova_url)
        raise
    modulo_storage.remover_foto(foto_antiga)
    return produto_atualizado


@app.delete("/api/produtos/{produto_id}/foto")
def remover_foto_produto(produto_id: str):
    produto_atualizado, foto_antiga = store.atualizar_foto_produto(produto_id, None)
    modulo_storage.remover_foto(foto_antiga)
    return produto_atualizado


# ---------------------------------------------------------------------------
# Rotas — Produção Diária e Desfazer
# ---------------------------------------------------------------------------

@app.get("/api/producao/{data_str}")
def obter_producao_dia(data_str: str):
    validar_data_iso(data_str)
    return store.carregar_producao_dia(data_str)


@app.post("/api/producao/{data_str}/selecao/toggle")
def alternar_produto_do_dia(data_str: str, payload: ToggleSelecaoRequest):
    validar_data_iso(data_str)
    return store.alternar_produto_do_dia(data_str, payload.produto_id, payload.forcar_remocao)


@app.delete("/api/producao/{data_str}/produtos/{produto_id}")
def remover_produto_do_dia(data_str: str, produto_id: str):
    validar_data_iso(data_str)
    return store.remover_produto_do_dia(data_str, produto_id)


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
    return store.lancar_fornada(
        data_str=data_str,
        produto_id=payload.produto_id,
        modo=payload.modo,
        qtd_telas=qtd_telas,
        un_tela=un_tela,
        soltos=soltos,
        total_unidades=total_unidades,
        salvar_padrao=payload.salvar_padrao,
        origem=payload.origem,
    )


@app.put("/api/fornadas/{fornada_id}")
def editar_fornada(fornada_id: str, payload: FornadaUpdate):
    qtd_telas, un_tela, soltos, total_unidades = calcular_dados_fornada(
        modo=payload.modo,
        qtd_telas=payload.qtd_telas,
        unidades_por_tela=payload.unidades_por_tela,
        soltos=payload.soltos,
        total_unidades=payload.total_unidades,
    )
    return store.editar_fornada(
        fornada_id=fornada_id,
        modo=payload.modo,
        qtd_telas=qtd_telas,
        un_tela=un_tela,
        soltos=soltos,
        total_unidades=total_unidades,
        salvar_padrao=payload.salvar_padrao,
    )


@app.delete("/api/fornadas/{fornada_id}")
def excluir_fornada(fornada_id: str):
    return store.excluir_fornada(fornada_id)


@app.delete("/api/producao/{data_str}/produtos/{produto_id}/fornadas")
def zerar_fornadas_produto(data_str: str, produto_id: str):
    validar_data_iso(data_str)
    return store.zerar_fornadas_produto(data_str, produto_id)


@app.patch("/api/producao/{data_str}/produtos/{produto_id}/pronto")
def alternar_pronto_produto(data_str: str, produto_id: str, payload: ProducaoProntoPatch):
    validar_data_iso(data_str)
    return store.alternar_pronto_produto(data_str, produto_id, payload.pronto)


@app.post("/api/undo/{undo_id}")
def desfazer_acao(undo_id: str):
    return store.desfazer_acao(undo_id)


# ---------------------------------------------------------------------------
# Rotas — Resumo, Estatísticas e Backups
# ---------------------------------------------------------------------------

@app.get("/api/resumo/{data_str}")
def obter_resumo_dia(data_str: str):
    data_obj = validar_data_iso(data_str)
    producao = store.carregar_producao_dia(data_str)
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
    return store.calcular_estatisticas(mes_base, data_base)


@app.get("/api/backups")
def listar_backups():
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    arquivos = sorted(BACKUPS_DIR.glob("padaria_*.db"), reverse=True)
    return {
        "backend": store.backend_nome,
        "total": len(arquivos),
        "backups": [{"arquivo": arq.name, "tamanho_bytes": arq.stat().st_size} for arq in arquivos],
    }


# ---------------------------------------------------------------------------
# Rotas — IA (Bruna / Gemini API)
# ---------------------------------------------------------------------------

@app.get("/api/ia/status")
def obter_status_ia():
    return {**modulo_ia.status_ia(), "config": store.carregar_config_ia()}


@app.get("/api/ia/config")
def obter_config_ia():
    return {**store.carregar_config_ia(), "padrao": IA_CONFIG_PADRAO}


@app.put("/api/ia/config")
def atualizar_config_ia(payload: ConfigIAUpdate):
    nome = payload.nome.strip()
    if not nome:
        raise HTTPException(status_code=400, detail="Informe o nome da assistente.")
    cfg = store.salvar_config_ia(nome, payload.papel.strip(), payload.personalidade.strip())
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.post("/api/ia/config/restaurar")
def restaurar_config_ia():
    cfg = store.salvar_config_ia(
        IA_CONFIG_PADRAO["nome"],
        IA_CONFIG_PADRAO["papel"],
        IA_CONFIG_PADRAO["personalidade"],
    )
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.post("/api/ia/config/foto")
async def enviar_foto_perfil_ia(file: UploadFile = File(...)):
    conteudo = await _ler_imagem_segura(file, "Selecione uma imagem válida.")
    nova_url = modulo_storage.salvar_foto("perfil-bruna", conteudo)
    cfg, antiga = store.atualizar_foto_ia(nova_url)
    modulo_storage.remover_foto(antiga)
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.delete("/api/ia/config/foto")
def remover_foto_perfil_ia():
    cfg, antiga = store.atualizar_foto_ia(None)
    modulo_storage.remover_foto(antiga)
    return {**cfg, "padrao": IA_CONFIG_PADRAO}


@app.post("/api/ia/chat")
def chat_ia(payload: ChatIARequest):
    validar_data_iso(payload.data)
    catalogo = store.listar_todos_produtos()
    producao_atual = store.carregar_producao_dia(payload.data)
    config_ia = store.carregar_config_ia()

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
        raise HTTPException(status_code=502, detail=_sanitizar_erro_ia(exc, "conectar com a Bruna")) from exc

    acoes_brutas = resultado.get("acoes") or []
    acoes_executadas, undo_id, prod_atualizada = (
        store.executar_acoes_ia(payload.data, acoes_brutas)
        if acoes_brutas
        else ([], None, producao_atual)
    )
    return {
        "resposta": resultado["resposta"],
        "acoes_executadas": acoes_executadas,
        "undo_id": undo_id,
        "producao": prod_atualizada,
    }


@app.post("/api/ia/ler-foto")
async def ler_foto_ia(
    file: UploadFile = File(...),
    data: str = Form(default_factory=hoje_iso),
):
    validar_data_iso(data)
    conteudo = await _ler_imagem_segura(file, "Envie uma imagem válida.")
    catalogo = store.listar_todos_produtos()
    try:
        leitura = modulo_ia.ler_foto_producao(conteudo, catalogo)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_sanitizar_erro_ia(exc, "ler a foto")) from exc
    return {"data": data, **leitura}


@app.post("/api/ia/aplicar-foto")
def aplicar_itens_foto(payload: AplicarFotoRequest):
    validar_data_iso(payload.data)
    if not payload.itens:
        raise HTTPException(status_code=400, detail="Selecione ao menos 1 item para aplicar.")
    return store.aplicar_itens_foto(payload.data, [i.model_dump() for i in payload.itens])


@app.post("/api/ia/ler-talao")
async def ler_foto_talao_ia(
    file: UploadFile = File(...),
    data: str = Form(default_factory=hoje_iso),
):
    validar_data_iso(data)
    conteudo = await _ler_imagem_segura(file, "Envie uma imagem válida do talão.")
    try:
        return modulo_ia.ler_foto_talao(conteudo, data)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_sanitizar_erro_ia(exc, "ler o talão")) from exc


@app.post("/api/ia/ler-cronograma")
async def ler_foto_cronograma_ia(file: UploadFile = File(...)):
    conteudo = await _ler_imagem_segura(file, "Envie uma imagem válida do bilhete.")
    try:
        return modulo_ia.ler_foto_cronograma(conteudo)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_sanitizar_erro_ia(exc, "ler o cronograma")) from exc


# ---------------------------------------------------------------------------
# Rotas — Encomendas (Prioridade Automática por Data e Horário + Empresas Fixas)
# ---------------------------------------------------------------------------

@app.get("/api/encomendas/agenda")
def listar_agenda_encomendas(
    data_ref: Optional[str] = Query(default=None),
    filtro: Literal["ativas", "hoje", "urgentes", "concluidas"] = Query(default="ativas"),
):
    ref = data_ref or hoje_iso()
    validar_data_iso(ref)
    todas = store.listar_encomendas_unificadas(ref)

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
    itens = store.listar_encomendas_unificadas(data_str, apenas_data=data_str)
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
    dados = payload.model_dump()
    dados["nome"] = dados["nome"].strip()
    dados["endereco"] = dados["endereco"].strip()
    dados["telefone"] = dados["telefone"].strip()
    dados["horario"] = dados["horario"].strip()
    dados["observacoes"] = dados["observacoes"].strip()
    return store.criar_encomenda_avulsa(dados)


@app.put("/api/encomendas/avulsas/{encomenda_id}")
def atualizar_encomenda_avulsa(encomenda_id: str, payload: EncomendaAvulsaPayload):
    validar_data_iso(payload.data)
    if not payload.itens:
        raise HTTPException(status_code=400, detail="Adicione pelo menos 1 produto na encomenda.")
    dados = payload.model_dump()
    dados["nome"] = dados["nome"].strip()
    dados["endereco"] = dados["endereco"].strip()
    dados["telefone"] = dados["telefone"].strip()
    dados["horario"] = dados["horario"].strip()
    dados["observacoes"] = dados["observacoes"].strip()
    return store.atualizar_encomenda_avulsa(encomenda_id, dados)


@app.patch("/api/encomendas/avulsas/{encomenda_id}/rapido")
def atualizar_encomenda_avulsa_rapido(encomenda_id: str, payload: EncomendaRapidaPatch):
    return store.patch_encomenda_avulsa(encomenda_id, payload.model_dump(exclude_none=True))


@app.delete("/api/encomendas/avulsas/{encomenda_id}")
def excluir_encomenda_avulsa(encomenda_id: str):
    store.excluir_encomenda_avulsa(encomenda_id)
    return {"excluida": True, "id": encomenda_id}


@app.get("/api/empresas")
def listar_empresas():
    return {"empresas": store.listar_empresas()}


@app.post("/api/empresas", status_code=201)
def criar_empresa(payload: EmpresaRecorrentePayload):
    dados = payload.model_dump()
    dados["nome"] = dados["nome"].strip()
    dados["produto_nome"] = dados["produto_nome"].strip()
    dados["horario_padrao"] = dados["horario_padrao"].strip()
    dados["observacoes"] = dados["observacoes"].strip()
    return store.criar_empresa(dados)


@app.put("/api/empresas/{empresa_id}")
def atualizar_empresa(empresa_id: str, payload: EmpresaRecorrentePayload):
    dados = payload.model_dump()
    dados["nome"] = dados["nome"].strip()
    dados["produto_nome"] = dados["produto_nome"].strip()
    dados["horario_padrao"] = dados["horario_padrao"].strip()
    dados["observacoes"] = dados["observacoes"].strip()
    return store.atualizar_empresa(empresa_id, dados)


@app.delete("/api/empresas/{empresa_id}")
def excluir_empresa(empresa_id: str):
    store.excluir_empresa(empresa_id)
    return {"excluida": True, "id": empresa_id}


@app.get("/api/empresas/{empresa_id}/grade")
def obter_grade_empresa(empresa_id: str, mes: Optional[str] = Query(default=None)):
    mes_base = mes or hoje_iso()[:7]
    validar_mes_iso(mes_base)
    return store.obter_grade_empresa(empresa_id, mes_base)


@app.put("/api/empresas/{empresa_id}/grade/{data_str}")
def salvar_dia_grade_empresa(empresa_id: str, data_str: str, payload: CronogramaDiaPayload):
    validar_data_iso(data_str)
    store.salvar_dia_grade(empresa_id, data_str, payload.model_dump())
    return {"salvo": True, "empresa_id": empresa_id, "data": data_str}


@app.post("/api/empresas/{empresa_id}/grade/lote")
def salvar_lote_grade_empresa(empresa_id: str, payload: CronogramaLotePayload):
    validar_mes_iso(payload.mes)
    aplicados = store.salvar_lote_grade(empresa_id, payload.mes, [d.model_dump() for d in payload.dias])
    return {"aplicados": aplicados, "mes": payload.mes}


# ---------------------------------------------------------------------------
# Rotas — Perfis de Acesso (Produção / Patroa), Alarme e Conferência
# ---------------------------------------------------------------------------

@app.get("/api/sistema/config")
def obter_config_sistema():
    return store.carregar_config_sistema()


@app.put("/api/sistema/config")
def atualizar_config_sistema(payload: SistemaConfigUpdate):
    horarios_limpos = sorted(
        {h.strip() for h in payload.horarios_alarme if re.fullmatch(r"\d{2}:\d{2}", h.strip())}
    ) or ["09:00"]
    return store.salvar_config_sistema(
        horarios=horarios_limpos,
        alarme_ativo=payload.alarme_ativo,
        alarme_som=payload.alarme_som,
        antecedencia=payload.aviso_antecedencia_min,
    )


@app.post("/api/perfil/validar-patroa")
def validar_pin_patroa(payload: ValidarPinRequest, request: Request):
    ip = _ip_cliente(request)
    _checar_limite_pin(ip)
    pin_correto = store.obter_pin_patroa()
    if not hmac.compare_digest(payload.pin.strip(), pin_correto):
        _registrar_falha_pin(ip)
        raise HTTPException(status_code=403, detail="PIN incorreto.")
    _limpar_falhas_pin(ip)
    return {"autorizado": True, "perfil": "patroa"}


@app.put("/api/perfil/alterar-pin")
def alterar_pin_patroa(payload: AlterarPinRequest, request: Request):
    ip = _ip_cliente(request)
    _checar_limite_pin(ip)
    pin_novo = payload.pin_novo.strip()
    if not pin_novo.isdigit() or not (4 <= len(pin_novo) <= 8):
        raise HTTPException(status_code=400, detail="O novo PIN deve ter de 4 a 8 números.")
    pin_correto = store.obter_pin_patroa()
    if not hmac.compare_digest(payload.pin_atual.strip(), pin_correto):
        _registrar_falha_pin(ip)
        raise HTTPException(status_code=403, detail="PIN atual incorreto.")
    _limpar_falhas_pin(ip)
    store.salvar_pin_patroa(pin_novo)
    return {"alterado": True}


@app.get("/api/conferencia/{data_str}")
def obter_conferencia_dia(data_str: str):
    validar_data_iso(data_str)
    producao = store.carregar_producao_dia(data_str)
    todas_enc = store.listar_encomendas_unificadas(data_str)
    encomendas_conf = [
        e for e in todas_enc if (e["data"] == data_str) or (e["atrasada"] and not e["concluida"])
    ]
    enc_prontas = sum(1 for e in encomendas_conf if e["pronta"] or e["concluida"])
    return {
        "data": data_str,
        "encomendas": encomendas_conf,
        "producao": producao["itens"],
        "totais": {
            "encomendas_total": len(encomendas_conf),
            "encomendas_prontas": enc_prontas,
            "encomendas_pendentes": len(encomendas_conf) - enc_prontas,
            "producao_total": producao["totais"]["produtos_selecionados"],
            "producao_prontos": producao["totais"]["produtos_prontos"],
        },
    }


if __name__ == "__main__":
    import uvicorn

    porta = int(os.getenv("PORT", "8000"))
    uvicorn.run("app:app", host="0.0.0.0", port=porta, app_dir=str(Path(__file__).resolve().parent))
