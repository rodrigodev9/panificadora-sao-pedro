import { GoogleGenAI } from "@google/genai";
import type { ConfigIA, ProducaoDiaResponse, Produto } from "./store.js";

const MODELO_GEMINI_PADRAO = "gemini-4-hydrogen";
const MODELOS_FALLBACK = ["gemini-4-hydrogen", "gemini-3.1-flash-lite"];

function modeloAtivo(): string {
  const envModel = (process.env.GEMINI_MODEL || "").trim();
  if (!envModel) return MODELO_GEMINI_PADRAO;
  // Evita modelos legados/descontinuados caso estejam no ambiente
  if (
    envModel.startsWith("gemini-1.5") ||
    envModel.startsWith("gemini-2.0") ||
    envModel === "gemini-pro"
  ) {
    return MODELO_GEMINI_PADRAO;
  }
  return envModel;
}

function carregarChaveApi(): string | null {
  const chave = (process.env.GEMINI_API_KEY || "").trim();
  return chave || null;
}

function criarCliente(): GoogleGenAI {
  const chave = carregarChaveApi();
  if (!chave) {
    throw new Error("Chave GEMINI_API_KEY não encontrada no servidor.");
  }
  return new GoogleGenAI({
    apiKey: chave,
    httpOptions: {
      headers: {
        "User-Agent": "aistudio-build",
      },
    },
  });
}

async function gerarComFallback(
  client: GoogleGenAI,
  contents: unknown,
  config: Record<string, unknown>
): Promise<{ text: string; modelo: string }> {
  const preferido = modeloAtivo();
  const candidatos = [preferido, ...MODELOS_FALLBACK.filter((m) => m !== preferido)];
  let ultimoErro: unknown = null;

  for (const modelo of candidatos) {
    try {
      const resp = await client.models.generateContent({
        model: modelo,
        contents: contents as Parameters<typeof client.models.generateContent>[0]["contents"],
        config: config as Parameters<typeof client.models.generateContent>[0]["config"],
      });
      return { text: resp.text || "{}", modelo };
    } catch (err) {
      ultimoErro = err;
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.includes("404") || msg.includes("NOT_FOUND")) {
        continue;
      }
      throw err;
    }
  }
  throw ultimoErro ?? new Error("Falha ao consultar o modelo Gemini.");
}

function extrairJson(texto: string): Record<string, unknown> {
  let limpo = (texto || "").trim();
  if (limpo.startsWith("```")) {
    limpo = limpo.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "");
  }
  try {
    return JSON.parse(limpo) as Record<string, unknown>;
  } catch {
    const match = limpo.match(/\{[\s\S]*\}/);
    if (match) {
      return JSON.parse(match[0]) as Record<string, unknown>;
    }
    throw new Error("Resposta da IA não retornou JSON válido.");
  }
}

export function statusIA(): Record<string, unknown> {
  const chave = carregarChaveApi();
  return {
    conectado: Boolean(chave),
    chave_configurada: Boolean(chave),
    sdk_instalado: true,
    modelo: modeloAtivo(),
  };
}

export async function conversarComIA(params: {
  mensagem: string;
  dataStr: string;
  catalogo: Produto[];
  producaoDia: ProducaoDiaResponse;
  historico?: Array<{ role?: string; text?: string }>;
  configIA?: ConfigIA;
}): Promise<{ resposta: string; acoes: Record<string, unknown>[]; modelo: string }> {
  const client = criarCliente();
  const cfg = params.configIA;
  const nomeIA = (cfg?.nome || "Bruna").trim();
  const papelIA = (cfg?.papel || "Dona da Panificadora São Pedro").trim();
  const textoPersonalidade = (cfg?.personalidade || "").trim();

  const catalogoResumido = params.catalogo
    .filter((p) => p.ativo)
    .map((p) => ({
      id: p.id,
      nome: p.nome,
      categoria: p.categoria,
      modo_padrao: p.modo_padrao,
      unidades_por_tela: p.unidades_por_tela,
    }));

  const producaoResumida = (params.producaoDia.itens || []).map((i) => ({
    produto_id: i.produto.id,
    nome: i.produto.nome,
    total_unidades: i.total_unidades,
    total_telas: i.total_telas,
    total_soltos: i.total_soltos,
  }));

  let historicoTexto = "";
  if (params.historico && params.historico.length > 0) {
    const ultimas = params.historico.slice(-6);
    const linhas = ultimas.map(
      (m) => `- ${m.role === "user" ? "Usuário" : nomeIA}: ${m.text || ""}`
    );
    historicoTexto = `\nHistórico recente da conversa:\n${linhas.join("\n")}`;
  }

  const blocoIdentidade = `Seu nome é ${nomeIA}${papelIA ? ` (${papelIA}).` : "."}`;
  const blocoPersonalidade = textoPersonalidade
    ? `\nPERSONALIDADE E INSTRUÇÕES PERSONALIZADAS PELO USUÁRIO (SIGA RIGOROSAMENTE O TOM E ESTILO ABAIXO):\n${textoPersonalidade}\n`
    : "";

  const prompt = `${blocoIdentidade}
Você atua na Panificadora São Pedro e responde sempre em português brasileiro.${blocoPersonalidade}

REGRAS OPERACIONAIS OBRIGATÓRIAS:
1. O controle de produção da padaria usa EXCLUSIVAMENTE unidades e telas (zero uso de kg nos lançamentos).
2. Você PODE fazer cálculos rápidos de peso sob demanda quando o usuário perguntar (ex.: "Quanto pesa 1.000 pães de 80g?"), apenas na resposta textual, sem gravar kg no banco.
3. Só inclua itens em "acoes" quando o usuário pedir EXPLICITAMENTE para lançar, somar, selecionar, remover ou zerar algo na produção do dia (${params.dataStr}).
4. Use SEMPRE o "id" exato do catálogo abaixo ao gerar ações.
5. Se o usuário pedir para lançar telas de um produto sem \`unidades_por_tela\` cadastrado e não informar quantas unidades cabem por tela, NÃO invente: peça gentilmente o número de unidades por tela com \`acoes: []\`.
6. Se o usuário informar "X telas de Y" (ex.: "3 telas de 24"), use \`modo: "tela"\`, \`qtd_telas: X\`, \`unidades_por_tela: Y\`, \`salvar_padrao: true\`. Se o produto já tiver \`unidades_por_tela\` cadastrado e o usuário disser "3 telas de pão doce", use o \`unidades_por_tela\` cadastrado.

Data selecionada no sistema: ${params.dataStr}
Produção atual do dia: ${JSON.stringify(producaoResumida)}
Catálogo ativo (59+ itens): ${JSON.stringify(catalogoResumido)}
${historicoTexto}

Mensagem do usuário: "${params.mensagem}"

Retorne APENAS um JSON válido neste formato exato:
{
  "resposta": "Sua resposta clara e objetiva para o usuário",
  "acoes": [
    {
      "tipo": "lancar_fornada" | "selecionar_produto" | "remover_produto_dia" | "zerar_produto_dia",
      "produto_id": "id-exato-do-catalogo",
      "modo": "tela" | "unidade",
      "qtd_telas": 0,
      "unidades_por_tela": null,
      "soltos": 0,
      "total_unidades": 0,
      "salvar_padrao": false
    }
  ]
}
Se for apenas conversa, dúvida ou cálculo, retorne \`"acoes": []\`.`;

  const { text, modelo } = await gerarComFallback(client, prompt, {
    responseMimeType: "application/json",
  });

  const dados = extrairJson(text);
  const resposta = String(dados.resposta || "Pronto!").trim();
  const acoes = Array.isArray(dados.acoes)
    ? (dados.acoes as Record<string, unknown>[])
    : [];

  return { resposta, acoes, modelo };
}

export async function lerFotoProducao(
  imagemBytes: Buffer,
  mimeType: string,
  catalogo: Produto[]
): Promise<{
  resumo: string;
  itens: Array<{
    produto_id: string;
    nome: string;
    categoria: string;
    modo_padrao: string;
    unidades_por_tela: number | null;
    quantidade: number | null;
    observacao: string;
  }>;
}> {
  const client = criarCliente();
  const catalogoResumido = catalogo
    .filter((p) => p.ativo)
    .map((p) => ({
      id: p.id,
      nome: p.nome,
      categoria: p.categoria,
      modo_padrao: p.modo_padrao,
      unidades_por_tela: p.unidades_por_tela,
    }));

  const prompt = `Analise esta foto da folha de produção da Panificadora São Pedro ("LISTA DE PROD-PADARIA" ou anotação manual de produção).
Identifique TODOS os produtos que estejam marcados com "X", riscados, circulados ou com alguma quantidade numérica anotada ao lado.

REGRAS:
1. Ignore "TRIGO (QUILO)" ou qualquer insumo em quilo.
2. Unifique "BISCOITO VOV" / "BISCOITO VOVÓ" em \`biscoito-vovo\`.
3. Mapeie cada produto identificado para o \`produto_id\` EXATO da lista do catálogo abaixo.
4. Se houver um número anotado ao lado (ex.: 12, 60, 36, 10, 4), coloque em \`quantidade\` (inteiro). Se tiver apenas um "X" ou marcação sem número, coloque \`quantidade: null\`.

Catálogo oficial:
${JSON.stringify(catalogoResumido)}

Retorne APENAS um JSON válido neste formato exato:
{
  "resumo": "Breve frase resumindo o que foi lido na foto",
  "itens": [
    {
      "produto_id": "id-exato-do-catalogo",
      "quantidade": 12,
      "observacao": "anotação curta opcional (ex.: marcado com X)"
    }
  ]
}`;

  const { text } = await gerarComFallback(
    client,
    {
      parts: [
        {
          inlineData: {
            mimeType: mimeType || "image/jpeg",
            data: imagemBytes.toString("base64"),
          },
        },
        { text: prompt },
      ],
    },
    { responseMimeType: "application/json" }
  );

  const dados = extrairJson(text);
  const itensBrutos = Array.isArray(dados.itens) ? dados.itens : [];
  const mapaCat = new Map(catalogo.map((p) => [p.id, p]));
  const vistos = new Set<string>();
  const itensLimpos: Array<{
    produto_id: string;
    nome: string;
    categoria: string;
    modo_padrao: string;
    unidades_por_tela: number | null;
    quantidade: number | null;
    observacao: string;
  }> = [];

  for (const raw of itensBrutos) {
    if (!raw || typeof raw !== "object") continue;
    const item = raw as Record<string, unknown>;
    const pid = String(item.produto_id || "");
    const prod = mapaCat.get(pid);
    if (!prod || vistos.has(pid)) continue;
    vistos.add(pid);

    let qtd: number | null = null;
    if (typeof item.quantidade === "number" && Number.isFinite(item.quantidade) && item.quantidade > 0) {
      qtd = Math.round(item.quantidade);
    } else if (typeof item.quantidade === "string" && /^\d+$/.test(item.quantidade.trim())) {
      const n = parseInt(item.quantidade.trim(), 10);
      if (n > 0) qtd = n;
    }

    itensLimpos.push({
      produto_id: pid,
      nome: prod.nome,
      categoria: prod.categoria,
      modo_padrao: prod.modo_padrao,
      unidades_por_tela: prod.unidades_por_tela,
      quantidade: qtd,
      observacao: String(item.observacao || "").trim(),
    });
  }

  return {
    resumo: String(
      dados.resumo || `Identifiquei ${itensLimpos.length} itens marcados na foto.`
    ).trim(),
    itens: itensLimpos,
  };
}

export async function lerFotoTalao(
  imagemBytes: Buffer,
  mimeType: string,
  dataPadrao: string
): Promise<Record<string, unknown>> {
  const client = criarCliente();
  const prompt = `Leia esta foto de um Talão de Encomenda manuscrito da Panificadora São Pedro.
Extraia TODOS os campos preenchidos com precisão.
- Data padrão caso esteja ilegível ou sem ano: use o ano de ${dataPadrao.slice(0, 4)} e formato AAAA-MM-DD.
- Horário no formato HH:MM quando possível (ex.: "7h" -> "07:00", "14h30" -> "14:30").
- Status de pagamento DEVE ser um destes valores exatos:
  - "pago" (se estiver escrito pago, quitado, etc.)
  - "entrada_paga" (se houver valor de entrada/sinal pago)
  - "pagar_na_retirada" (padrão quando não pago)
- Extraia todos os produtos e suas quantidades em "itens" (ex.: "30 pães cachorro quente" -> {"nome": "Pão de Cachorro Quente", "quantidade": 30}).

Retorne APENAS um JSON válido neste formato exato:
{
  "nome": "Nome do cliente",
  "endereco": "",
  "telefone": "",
  "data": "${dataPadrao}",
  "horario": "07:00",
  "valor_total": 0.0,
  "valor_entrada": 0.0,
  "status_pagamento": "pagar_na_retirada",
  "itens": [
    {"nome": "Nome do produto", "quantidade": 10}
  ],
  "observacoes": ""
}`;

  const { text } = await gerarComFallback(
    client,
    {
      parts: [
        {
          inlineData: {
            mimeType: mimeType || "image/jpeg",
            data: imagemBytes.toString("base64"),
          },
        },
        { text: prompt },
      ],
    },
    { responseMimeType: "application/json" }
  );

  const dados = extrairJson(text);
  const statusVal = String(dados.status_pagamento || "");
  const status =
    statusVal === "pago" || statusVal === "entrada_paga" || statusVal === "pagar_na_retirada"
      ? statusVal
      : "pagar_na_retirada";

  const itensLimpos: Array<{ nome: string; quantidade: number }> = [];
  if (Array.isArray(dados.itens)) {
    for (const raw of dados.itens) {
      if (!raw || typeof raw !== "object") continue;
      const it = raw as Record<string, unknown>;
      const nomeIt = String(it.nome || "").trim();
      if (!nomeIt) continue;
      const parsed = Number.parseInt(String(it.quantidade ?? 1), 10);
      itensLimpos.push({
        nome: nomeIt,
        quantidade: Number.isFinite(parsed) && parsed > 0 ? parsed : 1,
      });
    }
  }

  const toFloat = (val: unknown): number => {
    if (typeof val === "number" && Number.isFinite(val)) return Math.max(0, val);
    if (typeof val === "string") {
      const cleaned = val.replace(/R\$/g, "").replace(/\./g, "").replace(",", ".").trim();
      const num = Number.parseFloat(cleaned);
      return Number.isFinite(num) ? Math.max(0, num) : 0;
    }
    return 0;
  };

  return {
    nome: String(dados.nome || "").trim(),
    endereco: String(dados.endereco || "").trim(),
    telefone: String(dados.telefone || "").trim(),
    data: String(dados.data || dataPadrao).trim(),
    horario: String(dados.horario || "").trim(),
    valor_total: toFloat(dados.valor_total),
    valor_entrada: toFloat(dados.valor_entrada),
    status_pagamento: status,
    itens: itensLimpos,
    observacoes: String(dados.observacoes || "").trim(),
  };
}

export async function lerFotoCronograma(
  imagemBytes: Buffer,
  mimeType: string
): Promise<{
  empresa: string;
  dias: Array<{ dia: number; quantidade: number | null; sem_entrega: boolean }>;
}> {
  const client = criarCliente();
  const prompt = `Leia esta foto de um bilhete/cronograma mensal de encomendas recorrentes de uma empresa (exemplo: Tindolelé).
Normalmente cada linha tem o número do dia do mês seguido da quantidade (ex.: "1 - 70", "3 - 50") ou "NÃO" quando não há entrega naquele dia (ex.: "2 - NÃO").

Retorne APENAS um JSON válido neste formato exato:
{
  "empresa": "Nome da empresa se estiver visível",
  "dias": [
    {"dia": 1, "quantidade": 70, "sem_entrega": false},
    {"dia": 2, "quantidade": null, "sem_entrega": true}
  ]
}`;

  const { text } = await gerarComFallback(
    client,
    {
      parts: [
        {
          inlineData: {
            mimeType: mimeType || "image/jpeg",
            data: imagemBytes.toString("base64"),
          },
        },
        { text: prompt },
      ],
    },
    { responseMimeType: "application/json" }
  );

  const dados = extrairJson(text);
  const vistos = new Set<number>();
  const diasLimpos: Array<{ dia: number; quantidade: number | null; sem_entrega: boolean }> = [];

  if (Array.isArray(dados.dias)) {
    for (const raw of dados.dias) {
      if (!raw || typeof raw !== "object") continue;
      const d = raw as Record<string, unknown>;
      const diaNum = Number.parseInt(String(d.dia ?? ""), 10);
      if (!Number.isFinite(diaNum) || diaNum < 1 || diaNum > 31 || vistos.has(diaNum)) {
        continue;
      }
      vistos.add(diaNum);
      let semEntrega = Boolean(d.sem_entrega);
      let qtdFinal: number | null = null;
      if (!semEntrega) {
        const parsed = Number.parseInt(String(d.quantidade ?? ""), 10);
        if (Number.isFinite(parsed) && parsed > 0) {
          qtdFinal = parsed;
        } else {
          semEntrega = true;
          qtdFinal = null;
        }
      }
      diasLimpos.push({ dia: diaNum, quantidade: qtdFinal, sem_entrega: semEntrega });
    }
  }

  diasLimpos.sort((a, b) => a.dia - b.dia);
  return {
    empresa: String(dados.empresa || "").trim(),
    dias: diasLimpos,
  };
}
