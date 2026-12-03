from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
MODELO_GEMINI_PADRAO = "gemini-3.5-flash-lite"
MODELOS_FALLBACK = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash-lite",
]


def _modelo_ativo() -> str:
    load_dotenv(BASE_DIR / ".env", override=True)
    return (os.getenv("GEMINI_MODEL") or MODELO_GEMINI_PADRAO).strip()


def _gerar_com_fallback(client, contents, config):
    preferido = _modelo_ativo()
    candidatos = [preferido] + [m for m in MODELOS_FALLBACK if m != preferido]
    ultimo_erro = None
    for modelo in candidatos:
        try:
            resp = client.models.generate_content(
                model=modelo,
                contents=contents,
                config=config,
            )
            return resp, modelo
        except Exception as exc:
            ultimo_erro = exc
            msg = str(exc)
            if "404" in msg or "NOT_FOUND" in msg:
                continue
            raise
    raise ultimo_erro  # type: ignore[misc]


def _carregar_chave_api() -> Optional[str]:
    load_dotenv(BASE_DIR / ".env", override=True)
    chave = (os.getenv("GEMINI_API_KEY") or "").strip()
    return chave or None


def _criar_cliente():
    chave = _carregar_chave_api()
    if not chave:
        raise RuntimeError(
            "Chave GEMINI_API_KEY não encontrada no arquivo .env."
        )
    from google import genai

    return genai.Client(api_key=chave)


def status_ia() -> dict[str, Any]:
    chave = _carregar_chave_api()
    sdk_ok = False
    try:
        from google import genai  # noqa: F401

        sdk_ok = True
    except ImportError:
        sdk_ok = False

    return {
        "conectado": bool(chave and sdk_ok),
        "chave_configurada": bool(chave),
        "sdk_instalado": sdk_ok,
        "modelo": _modelo_ativo(),
    }


def _extrair_json(texto: str) -> dict[str, Any]:
    limpo = (texto or "").strip()
    if limpo.startswith("```"):
        limpo = re.sub(r"^```(?:json)?\s*", "", limpo)
        limpo = re.sub(r"\s*```$", "", limpo)
    try:
        return json.loads(limpo)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", limpo, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def conversar_com_ia(
    mensagem: str,
    data_str: str,
    catalogo: list[dict[str, Any]],
    producao_dia: dict[str, Any],
    historico: Optional[list[dict[str, str]]] = None,
    config_ia: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Processa perguntas, cálculos rápidos e comandos operacionais via Gemini."""
    client = _criar_cliente()
    from google.genai import types

    cfg = config_ia or {}
    nome_ia = str(cfg.get("nome") or "Bruna").strip()
    papel_ia = str(cfg.get("papel") or "Dona da Panificadora São Pedro").strip()
    texto_personalidade = str(cfg.get("personalidade") or "").strip()

    catalogo_resumido = [
        {
            "id": p["id"],
            "nome": p["nome"],
            "categoria": p["categoria"],
            "modo_padrao": p["modo_padrao"],
            "unidades_por_tela": p["unidades_por_tela"],
        }
        for p in catalogo
        if p.get("ativo", True)
    ]

    producao_resumida = [
        {
            "produto_id": i["produto"]["id"],
            "nome": i["produto"]["nome"],
            "total_unidades": i["total_unidades"],
            "total_telas": i["total_telas"],
            "total_soltos": i["total_soltos"],
        }
        for i in producao_dia.get("itens", [])
    ]

    historico_texto = ""
    if historico:
        ultimas = historico[-6:]
        linhas = [
            f"- {'Usuário' if m.get('role') == 'user' else nome_ia}: {m.get('text', '')}"
            for m in ultimas
        ]
        historico_texto = "\nHistórico recente da conversa:\n" + "\n".join(linhas)

    bloco_identidade = f"Seu nome é {nome_ia}" + (f" ({papel_ia})." if papel_ia else ".")
    bloco_personalidade = (
        f"\nPERSONALIDADE E INSTRUÇÕES PERSONALIZADAS PELO USUÁRIO (SIGA RIGOROSAMENTE O TOM E ESTILO ABAIXO):\n{texto_personalidade}\n"
        if texto_personalidade
        else ""
    )

    prompt = f"""{bloco_identidade}
Você atua na Panificadora São Pedro e responde sempre em português brasileiro.{bloco_personalidade}

REGRAS OPERACIONAIS OBRIGATÓRIAS:
1. O controle de produção da padaria usa EXCLUSIVAMENTE unidades e telas (zero uso de kg nos lançamentos).
2. Você PODE fazer cálculos rápidos de peso sob demanda quando o usuário perguntar (ex.: "Quanto pesa 1.000 pães de 80g?"), apenas na resposta textual, sem gravar kg no banco.
3. Só inclua itens em "acoes" quando o usuário pedir EXPLICITAMENTE para lançar, somar, selecionar, remover ou zerar algo na produção do dia ({data_str}).
4. Use SEMPRE o "id" exato do catálogo abaixo ao gerar ações.
5. Se o usuário pedir para lançar telas de um produto sem `unidades_por_tela` cadastrado e não informar quantas unidades cabem por tela, NÃO invente: peça gentilmente o número de unidades por tela com `acoes: []`.
6. Se o usuário informar "X telas de Y" (ex.: "3 telas de 24"), use `modo: "tela"`, `qtd_telas: X`, `unidades_por_tela: Y`, `salvar_padrao: true`. Se o produto já tiver `unidades_por_tela` cadastrado e o usuário disser "3 telas de pão doce", use o `unidades_por_tela` cadastrado.

Data selecionada no sistema: {data_str}
Produção atual do dia: {json.dumps(producao_resumida, ensure_ascii=False)}
Catálogo ativo (59+ itens): {json.dumps(catalogo_resumido, ensure_ascii=False)}
{historico_texto}

Mensagem do usuário: "{mensagem}"

Retorne APENAS um JSON válido neste formato exato:
{{
  "resposta": "Sua resposta clara e objetiva para o usuário",
  "acoes": [
    {{
      "tipo": "lancar_fornada" | "selecionar_produto" | "remover_produto_dia" | "zerar_produto_dia",
      "produto_id": "id-exato-do-catalogo",
      "modo": "tela" | "unidade",
      "qtd_telas": 0,
      "unidades_por_tela": null,
      "soltos": 0,
      "total_unidades": 0,
      "salvar_padrao": false
    }}
  ]
}}
Se for apenas conversa, dúvida ou cálculo, retorne `"acoes": []`."""

    resp, modelo_usado = _gerar_com_fallback(
        client,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2,
        ),
    )

    dados = _extrair_json(resp.text or "{}")
    return {
        "resposta": str(dados.get("resposta") or "Pronto!").strip(),
        "acoes": dados.get("acoes") if isinstance(dados.get("acoes"), list) else [],
        "modelo": modelo_usado,
    }


def ler_foto_producao(
    imagem_bytes: bytes,
    catalogo: list[dict[str, Any]],
) -> dict[str, Any]:
    """Lê foto da folha impressa de produção e mapeia os itens marcados para o catálogo."""
    client = _criar_cliente()
    from google.genai import types
    from PIL import Image, ImageOps

    imagem = Image.open(io.BytesIO(imagem_bytes))
    imagem = ImageOps.exif_transpose(imagem)

    catalogo_resumido = [
        {
            "id": p["id"],
            "nome": p["nome"],
            "categoria": p["categoria"],
            "modo_padrao": p["modo_padrao"],
            "unidades_por_tela": p["unidades_por_tela"],
        }
        for p in catalogo
        if p.get("ativo", True)
    ]

    prompt = f"""Analise esta foto da folha de produção da Panificadora São Pedro ("LISTA DE PROD-PADARIA" ou anotação manual de produção).
Identifique TODOS os produtos que estejam marcados com "X", riscados, circulados ou com alguma quantidade numérica anotada ao lado.

REGRAS:
1. Ignore "TRIGO (QUILO)" ou qualquer insumo em quilo.
2. Unifique "BISCOITO VOV" / "BISCOITO VOVÓ" em `biscoito-vovo`.
3. Mapeie cada produto identificado para o `produto_id` EXATO da lista do catálogo abaixo.
4. Se houver um número anotado ao lado (ex.: 12, 60, 36, 10, 4), coloque em `quantidade` (inteiro). Se tiver apenas um "X" ou marcação sem número, coloque `quantidade: null`.

Catálogo oficial:
{json.dumps(catalogo_resumido, ensure_ascii=False)}

Retorne APENAS um JSON válido neste formato exato:
{{
  "resumo": "Breve frase resumindo o que foi lido na foto",
  "itens": [
    {{
      "produto_id": "id-exato-do-catalogo",
      "quantidade": 12,
      "observacao": "anotação curta opcional (ex.: marcado com X)"
    }}
  ]
}}"""

    resp, modelo_usado = _gerar_com_fallback(
        client,
        contents=[imagem, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )

    dados = _extrair_json(resp.text or "{}")
    itens_brutos = dados.get("itens") if isinstance(dados.get("itens"), list) else []

    mapa_cat = {p["id"]: p for p in catalogo}
    itens_limpos = []
    vistos = set()
    for item in itens_brutos:
        pid = item.get("produto_id")
        if pid not in mapa_cat or pid in vistos:
            continue
        vistos.add(pid)
        prod = mapa_cat[pid]
        qtd = item.get("quantidade")
        if isinstance(qtd, str) and qtd.isdigit():
            qtd = int(qtd)
        elif not isinstance(qtd, int) or qtd <= 0:
            qtd = None

        itens_limpos.append(
            {
                "produto_id": pid,
                "nome": prod["nome"],
                "categoria": prod["categoria"],
                "modo_padrao": prod["modo_padrao"],
                "unidades_por_tela": prod["unidades_por_tela"],
                "quantidade": qtd,
                "observacao": str(item.get("observacao") or "").strip(),
            }
        )

    return {
        "resumo": str(
            dados.get("resumo")
            or f"Identifiquei {len(itens_limpos)} itens marcados na foto."
        ).strip(),
        "itens": itens_limpos,
    }


def ler_foto_talao(imagem_bytes: bytes, data_padrao: str) -> dict[str, Any]:
    """Lê foto de um Talão Avulso de Encomenda da Panificadora São Pedro."""
    client = _criar_cliente()
    from google.genai import types
    from PIL import Image, ImageOps

    imagem = Image.open(io.BytesIO(imagem_bytes))
    imagem = ImageOps.exif_transpose(imagem)

    prompt = f"""Leia esta foto de um Talão de Encomenda manuscrito da Panificadora São Pedro.
Extraia TODOS os campos preenchidos com precisão.
- Data padrão caso esteja ilegível ou sem ano: use o ano de {data_padrao[:4]} e formato AAAA-MM-DD.
- Horário no formato HH:MM quando possível (ex.: "7h" -> "07:00", "14h30" -> "14:30").
- Status de pagamento DEVE ser um destes valores exatos:
  - "pago" (se estiver escrito pago, quitado, etc.)
  - "entrada_paga" (se houver valor de entrada/sinal pago)
  - "pagar_na_retirada" (padrão quando não pago)
- Extraia todos os produtos e suas quantidades em "itens" (ex.: "30 pães cachorro quente" -> {{"nome": "Pão de Cachorro Quente", "quantidade": 30}}).

Retorne APENAS um JSON válido neste formato exato:
{{
  "nome": "Nome do cliente",
  "endereco": "",
  "telefone": "",
  "data": "{data_padrao}",
  "horario": "07:00",
  "valor_total": 0.0,
  "valor_entrada": 0.0,
  "status_pagamento": "pagar_na_retirada",
  "itens": [
    {{"nome": "Nome do produto", "quantidade": 10}}
  ],
  "observacoes": ""
}}"""

    resp, _ = _gerar_com_fallback(
        client,
        contents=[imagem, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    dados = _extrair_json(resp.text or "{}")

    status = dados.get("status_pagamento")
    if status not in ("pago", "entrada_paga", "pagar_na_retirada"):
        status = "pagar_na_retirada"

    itens_limpos = []
    for it in dados.get("itens") or []:
        if not isinstance(it, dict):
            continue
        nome_it = str(it.get("nome") or "").strip()
        if not nome_it:
            continue
        try:
            qtd = int(it.get("quantidade") or 1)
        except (TypeError, ValueError):
            qtd = 1
        itens_limpos.append({"nome": nome_it, "quantidade": max(1, qtd)})

    def _to_float(val: Any) -> float:
        try:
            if isinstance(val, str):
                val = val.replace("R$", "").replace(".", "").replace(",", ".").strip()
            return max(0.0, float(val or 0))
        except (TypeError, ValueError):
            return 0.0

    return {
        "nome": str(dados.get("nome") or "").strip(),
        "endereco": str(dados.get("endereco") or "").strip(),
        "telefone": str(dados.get("telefone") or "").strip(),
        "data": str(dados.get("data") or data_padrao).strip(),
        "horario": str(dados.get("horario") or "").strip(),
        "valor_total": _to_float(dados.get("valor_total")),
        "valor_entrada": _to_float(dados.get("valor_entrada")),
        "status_pagamento": status,
        "itens": itens_limpos,
        "observacoes": str(dados.get("observacoes") or "").strip(),
    }


def ler_foto_cronograma(imagem_bytes: bytes) -> dict[str, Any]:
    """Lê foto de bilhete/grade mensal recorrente de empresa (modelo Tindolelé)."""
    client = _criar_cliente()
    from google.genai import types
    from PIL import Image, ImageOps

    imagem = Image.open(io.BytesIO(imagem_bytes))
    imagem = ImageOps.exif_transpose(imagem)

    prompt = """Leia esta foto de um bilhete/cronograma mensal de encomendas recorrentes de uma empresa (exemplo: Tindolelé).
Normalmente cada linha tem o número do dia do mês seguido da quantidade (ex.: "1 - 70", "3 - 50") ou "NÃO" quando não há entrega naquele dia (ex.: "2 - NÃO").

Retorne APENAS um JSON válido neste formato exato:
{
  "empresa": "Nome da empresa se estiver visível",
  "dias": [
    {"dia": 1, "quantidade": 70, "sem_entrega": false},
    {"dia": 2, "quantidade": null, "sem_entrega": true}
  ]
}"""

    resp, _ = _gerar_com_fallback(
        client,
        contents=[imagem, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    dados = _extrair_json(resp.text or "{}")

    dias_limpos = []
    vistos = set()
    for d in dados.get("dias") or []:
        if not isinstance(d, dict):
            continue
        try:
            dia_num = int(d.get("dia"))
        except (TypeError, ValueError):
            continue
        if not (1 <= dia_num <= 31) or dia_num in vistos:
            continue
        vistos.add(dia_num)
        sem_entrega = bool(d.get("sem_entrega"))
        qtd = d.get("quantidade")
        if sem_entrega:
            qtd_final = None
        else:
            try:
                qtd_final = int(qtd)
                if qtd_final <= 0:
                    sem_entrega = True
                    qtd_final = None
            except (TypeError, ValueError):
                sem_entrega = True
                qtd_final = None
        dias_limpos.append(
            {"dia": dia_num, "quantidade": qtd_final, "sem_entrega": sem_entrega}
        )

    dias_limpos.sort(key=lambda x: x["dia"])
    return {
        "empresa": str(dados.get("empresa") or "").strip(),
        "dias": dias_limpos,
    }
