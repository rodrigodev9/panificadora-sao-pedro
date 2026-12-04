import "dotenv/config";
import crypto from "node:crypto";
import path from "node:path";
import express, { type NextFunction, type Request, type Response } from "express";
import multer from "multer";

import {
  conversarComIA,
  lerFotoCronograma,
  lerFotoProducao,
  lerFotoTalao,
  statusIA,
} from "./src/ia.js";
import {
  infoStorage,
  lerFoto,
  removerFoto,
  salvarFoto,
  StorageError,
} from "./src/storage.js";
import {
  DIAS_SEMANA_PT,
  formatarDataBr,
  hojeIso,
  HttpError,
  IA_CONFIG_PADRAO,
  store,
  validarDataIso,
  validarMesIso,
  weekdayPython,
  type ProducaoDiaResponse,
} from "./src/store.js";

const STATIC_DIR = path.join(process.cwd(), "src", "static");
const MAX_UPLOAD_BYTES = 15 * 1024 * 1024; // 15 MB
const PIN_MAX_TENTATIVAS = 5;
const PIN_JANELA_MS = 300_000; // 5 minutos

store.inicializar();

const app = express();
app.use(express.json({ limit: "2mb" }));

const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: MAX_UPLOAD_BYTES },
});

// Rate limit de tentativas de PIN por IP
const pinFalhasPorIp = new Map<string, number[]>();

function ipCliente(req: Request): string {
  const fwd = String(req.headers["x-forwarded-for"] || "")
    .split(",")[0]
    .trim();
  if (fwd) return fwd;
  return req.ip || req.socket.remoteAddress || "desconhecido";
}

function checarLimitePin(ip: string): void {
  const agora = Date.now();
  const recentes = (pinFalhasPorIp.get(ip) || []).filter(
    (t) => agora - t < PIN_JANELA_MS
  );
  pinFalhasPorIp.set(ip, recentes);
  if (recentes.length >= PIN_MAX_TENTATIVAS) {
    const restante = Math.floor((PIN_JANELA_MS - (agora - recentes[0])) / 1000) + 1;
    throw new HttpError(
      429,
      `Muitas tentativas de PIN incorreto. Aguarde ${restante} segundos.`
    );
  }
}

function registrarFalhaPin(ip: string): void {
  const lista = pinFalhasPorIp.get(ip) || [];
  lista.push(Date.now());
  pinFalhasPorIp.set(ip, lista);
}

function limparFalhasPin(ip: string): void {
  pinFalhasPorIp.delete(ip);
}

function compararSegredo(a: string, b: string): boolean {
  const bufA = Buffer.from(a);
  const bufB = Buffer.from(b);
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
}

function sanitizarErroIA(err: unknown, acao: string): string {
  const texto = err instanceof Error ? err.message : String(err);
  if (texto.includes("GEMINI_API_KEY")) {
    return "Chave da IA não configurada no servidor.";
  }
  console.warn(`[IA] Falha ao ${acao}:`, texto);
  return `Não foi possível ${acao} agora. Tente novamente em instantes.`;
}

function formatarResumoTexto(dataStr: string, producao: ProducaoDiaResponse): string {
  const dataBr = formatarDataBr(dataStr);
  const diaSemana = DIAS_SEMANA_PT[weekdayPython(dataStr)];
  const itensProduzidos = producao.itens.filter((i) => i.total_unidades > 0);
  const linhas = [
    "PANIFICADORA SÃO PEDRO",
    `Resumo de Produção — ${dataBr} (${diaSemana})`,
    "--------------------------------",
  ];
  if (itensProduzidos.length === 0) {
    linhas.push("Nenhuma produção lançada nesta data.");
    return linhas.join("\n");
  }

  for (const item of itensProduzidos) {
    const nome = item.produto.nome;
    const un = item.total_unidades;
    const telas = item.total_telas;
    const soltos = item.total_soltos;

    let detalheTelas = "";
    if (telas > 0) {
      const rotuloTela = telas === 1 ? "tela" : "telas";
      if (soltos > 0) {
        const rotuloSolto = soltos === 1 ? "solto" : "soltos";
        detalheTelas = ` (${telas} ${rotuloTela} + ${soltos} ${rotuloSolto})`;
      } else {
        detalheTelas = ` (${telas} ${rotuloTela})`;
      }
    }
    linhas.push(`• ${nome}: ${un} un${detalheTelas}`);
  }

  const totais = producao.totais;
  linhas.push("--------------------------------");
  let resumoTotal = `TOTAL DO DIA: ${totais.total_unidades} unidades`;
  if (totais.total_telas > 0) {
    const rotuloTotalTelas = totais.total_telas === 1 ? "tela" : "telas";
    resumoTotal += ` | ${totais.total_telas} ${rotuloTotalTelas}`;
  }
  linhas.push(resumoTotal);
  linhas.push(`Itens produzidos: ${totais.produtos_lancados}`);
  return linhas.join("\n");
}

function calcularDadosFornada(body: Record<string, unknown>): {
  modo: "tela" | "unidade";
  qtdTelas: number;
  unTela: number | null;
  soltos: number;
  totalUnidades: number;
} {
  const modo = body.modo === "tela" ? "tela" : body.modo === "unidade" ? "unidade" : null;
  if (!modo) {
    throw new HttpError(400, "Modo de lançamento inválido (use 'tela' ou 'unidade').");
  }
  const qtdTelas = Number.parseInt(String(body.qtd_telas ?? 0), 10) || 0;
  const unTelaRaw =
    body.unidades_por_tela !== undefined && body.unidades_por_tela !== null
      ? Number.parseInt(String(body.unidades_por_tela), 10)
      : null;
  const soltos = Number.parseInt(String(body.soltos ?? 0), 10) || 0;
  const totalUnRaw =
    body.total_unidades !== undefined && body.total_unidades !== null
      ? Number.parseInt(String(body.total_unidades), 10)
      : null;

  if (modo === "tela") {
    if (qtdTelas > 0 && (!unTelaRaw || unTelaRaw <= 0)) {
      throw new HttpError(400, "Informe quantas unidades cabem em cada tela.");
    }
    const unTela = qtdTelas > 0 ? unTelaRaw : unTelaRaw && unTelaRaw > 0 ? unTelaRaw : null;
    const total = qtdTelas * (unTela || 0) + soltos;
    if (total <= 0) {
      throw new HttpError(
        400,
        "Informe pelo menos 1 tela ou unidades soltas para lançar."
      );
    }
    return { modo, qtdTelas, unTela, soltos, totalUnidades: total };
  }

  if (!totalUnRaw || totalUnRaw <= 0) {
    throw new HttpError(400, "Informe uma quantidade de unidades maior que zero.");
  }
  return { modo, qtdTelas: 0, unTela: null, soltos: 0, totalUnidades: totalUnRaw };
}

function parseIntId(raw: string, label: string): number {
  const num = Number.parseInt(raw, 10);
  if (!Number.isFinite(num)) {
    throw new HttpError(404, `${label} não encontrada.`);
  }
  return num;
}

// Headers básicos de segurança (sem X-Frame-Options: DENY para funcionar no iframe)
app.use((req, res, next) => {
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Referrer-Policy", "no-referrer");
  if (req.path.startsWith("/api/")) {
    res.setHeader("Cache-Control", "no-store");
  }
  next();
});

// Estáticos e PWA
app.use("/static", express.static(STATIC_DIR));

app.get("/fotos-produtos/:nome_arq", async (req, res, next) => {
  try {
    const foto = await lerFoto(req.params.nome_arq);
    if (!foto) {
      throw new HttpError(404, "Foto não encontrada.");
    }
    res.setHeader("Content-Type", foto.contentType);
    res.setHeader("Cache-Control", "public, max-age=31536000, immutable");
    res.send(foto.data);
  } catch (err) {
    next(err);
  }
});

app.get("/", (_req, res) => {
  res.sendFile(path.join(STATIC_DIR, "index.html"));
});

app.get("/manifest.json", (_req, res) => {
  res.type("application/manifest+json");
  res.sendFile(path.join(STATIC_DIR, "manifest.json"));
});

app.get("/api/health", (_req, res) => {
  res.json({
    status: "ok",
    data_servidor: hojeIso(),
    banco: store.infoConexao(),
    storage: infoStorage(),
  });
});

// ---------------------------------------------------------------------------
// Rotas — Catálogo de Produtos
// ---------------------------------------------------------------------------

app.get("/api/produtos", (req, res) => {
  const busca = String(req.query.busca || "");
  const categoria = String(req.query.categoria || "");
  const incluirInativos = String(req.query.incluir_inativos || "").toLowerCase() === "true";
  res.json(store.listarProdutosFiltrados(busca, categoria, incluirInativos));
});

app.post("/api/produtos", (req, res) => {
  const body = (req.body || {}) as Record<string, unknown>;
  const nome = String(body.nome || "").trim();
  const categoria = String(body.categoria || "").trim();
  if (!nome || !categoria) {
    throw new HttpError(400, "Nome e categoria são obrigatórios.");
  }
  const modoPadrao: "tela" | "unidade" = body.modo_padrao === "tela" ? "tela" : "unidade";
  const unTela =
    body.unidades_por_tela !== undefined && body.unidades_por_tela !== null
      ? Number.parseInt(String(body.unidades_por_tela), 10)
      : null;
  const ativo = body.ativo !== false;
  res.status(201).json(store.criarProduto(nome, categoria, modoPadrao, unTela, ativo));
});

app.put("/api/produtos/:produto_id", (req, res) => {
  const body = (req.body || {}) as Record<string, unknown>;
  res.json(
    store.atualizarProduto({
      produtoId: req.params.produto_id,
      nome: body.nome !== undefined ? String(body.nome) : undefined,
      categoria: body.categoria !== undefined ? String(body.categoria) : undefined,
      modoPadrao:
        body.modo_padrao === "tela" || body.modo_padrao === "unidade"
          ? body.modo_padrao
          : undefined,
      unidadesPorTela:
        body.unidades_por_tela !== undefined && body.unidades_por_tela !== null
          ? Number.parseInt(String(body.unidades_por_tela), 10)
          : undefined,
      limparUnidadesPorTela: Boolean(body.limpar_unidades_por_tela),
      ativo: typeof body.ativo === "boolean" ? body.ativo : undefined,
    })
  );
});

app.delete("/api/produtos/:produto_id", async (req, res, next) => {
  try {
    const { nome, fotoAntiga } = store.excluirProduto(req.params.produto_id);
    await removerFoto(fotoAntiga);
    res.json({ excluido: true, produto_id: req.params.produto_id, nome });
  } catch (err) {
    next(err);
  }
});

app.post("/api/produtos/:produto_id/foto", upload.single("file"), async (req, res, next) => {
  try {
    if (!req.file || req.file.buffer.length === 0) {
      throw new HttpError(400, "Selecione uma imagem válida.");
    }
    const produtoId = String(req.params.produto_id || "");
    const novaUrl = await salvarFoto(produtoId, req.file.buffer, req.file.mimetype);
    try {
      const { produto, fotoAntiga } = store.atualizarFotoProduto(produtoId, novaUrl);
      await removerFoto(fotoAntiga);
      res.json(produto);
    } catch (err) {
      await removerFoto(novaUrl);
      throw err;
    }
  } catch (err) {
    next(err);
  }
});

app.delete("/api/produtos/:produto_id/foto", async (req, res, next) => {
  try {
    const { produto, fotoAntiga } = store.atualizarFotoProduto(req.params.produto_id, null);
    await removerFoto(fotoAntiga);
    res.json(produto);
  } catch (err) {
    next(err);
  }
});

// ---------------------------------------------------------------------------
// Rotas — Produção Diária e Desfazer
// ---------------------------------------------------------------------------

app.get("/api/producao/:data_str", (req, res) => {
  validarDataIso(req.params.data_str);
  res.json(store.carregarProducaoDia(req.params.data_str));
});

app.post("/api/producao/:data_str/selecao/toggle", (req, res) => {
  validarDataIso(req.params.data_str);
  const body = (req.body || {}) as Record<string, unknown>;
  const produtoId = String(body.produto_id || "").trim();
  if (!produtoId) throw new HttpError(400, "Informe o produto.");
  res.json(
    store.alternarProdutoDoDia(
      req.params.data_str,
      produtoId,
      Boolean(body.forcar_remocao)
    )
  );
});

app.delete("/api/producao/:data_str/produtos/:produto_id", (req, res) => {
  validarDataIso(req.params.data_str);
  res.json(store.removerProdutoDoDia(req.params.data_str, req.params.produto_id));
});

app.post("/api/producao/:data_str/fornadas", (req, res) => {
  validarDataIso(req.params.data_str);
  const body = (req.body || {}) as Record<string, unknown>;
  const produtoId = String(body.produto_id || "").trim();
  if (!produtoId) throw new HttpError(400, "Informe o produto.");
  const calc = calcularDadosFornada(body);
  const origem: "balcao" | "encomenda" =
    body.origem === "encomenda" ? "encomenda" : "balcao";
  res.status(201).json(
    store.lancarFornada({
      dataStr: req.params.data_str,
      produtoId,
      modo: calc.modo,
      qtdTelas: calc.qtdTelas,
      unTela: calc.unTela,
      soltos: calc.soltos,
      totalUnidades: calc.totalUnidades,
      salvarPadrao: Boolean(body.salvar_padrao),
      origem,
    })
  );
});

app.put("/api/fornadas/:fornada_id", (req, res) => {
  const fornadaId = parseIntId(req.params.fornada_id, "Fornada");
  const body = (req.body || {}) as Record<string, unknown>;
  const calc = calcularDadosFornada(body);
  res.json(
    store.editarFornada({
      fornadaId,
      modo: calc.modo,
      qtdTelas: calc.qtdTelas,
      unTela: calc.unTela,
      soltos: calc.soltos,
      totalUnidades: calc.totalUnidades,
      salvarPadrao: Boolean(body.salvar_padrao),
    })
  );
});

app.delete("/api/fornadas/:fornada_id", (req, res) => {
  const fornadaId = parseIntId(req.params.fornada_id, "Fornada");
  res.json(store.excluirFornada(fornadaId));
});

app.delete("/api/producao/:data_str/produtos/:produto_id/fornadas", (req, res) => {
  validarDataIso(req.params.data_str);
  res.json(store.zerarFornadasProduto(req.params.data_str, req.params.produto_id));
});

app.patch("/api/producao/:data_str/produtos/:produto_id/pronto", (req, res) => {
  validarDataIso(req.params.data_str);
  const body = (req.body || {}) as Record<string, unknown>;
  res.json(
    store.alternarProntoProduto(
      req.params.data_str,
      req.params.produto_id,
      Boolean(body.pronto)
    )
  );
});

app.post("/api/undo/:undo_id", (req, res) => {
  res.json(store.desfazerAcao(req.params.undo_id));
});

// ---------------------------------------------------------------------------
// Rotas — Resumo, Estatísticas e Backups
// ---------------------------------------------------------------------------

app.get("/api/resumo/:data_str", (req, res) => {
  const dataStr = req.params.data_str;
  validarDataIso(dataStr);
  const producao = store.carregarProducaoDia(dataStr);
  const itensProduzidos = producao.itens.filter((i) => i.total_unidades > 0);
  res.json({
    data: dataStr,
    data_formatada: formatarDataBr(dataStr),
    dia_semana: DIAS_SEMANA_PT[weekdayPython(dataStr)],
    totais: producao.totais,
    itens: itensProduzidos,
    texto: formatarResumoTexto(dataStr, producao),
  });
});

app.get("/api/estatisticas", (req, res) => {
  const dataBase = String(req.query.data_ref || "").trim() || hojeIso();
  validarDataIso(dataBase);
  const mesBase = String(req.query.mes || "").trim() || dataBase.slice(0, 7);
  validarMesIso(mesBase);
  res.json(store.calcularEstatisticas(mesBase, dataBase));
});

app.get("/api/backups", (_req, res) => {
  res.json({
    backend: store.backendNome,
    total: 0,
    backups: [],
  });
});

// ---------------------------------------------------------------------------
// Rotas — IA (Bruna / Gemini API)
// ---------------------------------------------------------------------------

app.get("/api/ia/status", (_req, res) => {
  res.json({ ...statusIA(), config: store.carregarConfigIA() });
});

app.get("/api/ia/config", (_req, res) => {
  res.json({ ...store.carregarConfigIA(), padrao: IA_CONFIG_PADRAO });
});

app.put("/api/ia/config", (req, res) => {
  const body = (req.body || {}) as Record<string, unknown>;
  const nome = String(body.nome || "").trim();
  if (!nome) {
    throw new HttpError(400, "Informe o nome da assistente.");
  }
  const cfg = store.salvarConfigIA(
    nome,
    String(body.papel || "").trim(),
    String(body.personalidade || "").trim()
  );
  res.json({ ...cfg, padrao: IA_CONFIG_PADRAO });
});

app.post("/api/ia/config/restaurar", (_req, res) => {
  const cfg = store.salvarConfigIA(
    IA_CONFIG_PADRAO.nome,
    IA_CONFIG_PADRAO.papel,
    IA_CONFIG_PADRAO.personalidade
  );
  res.json({ ...cfg, padrao: IA_CONFIG_PADRAO });
});

app.post("/api/ia/config/foto", upload.single("file"), async (req, res, next) => {
  try {
    if (!req.file || req.file.buffer.length === 0) {
      throw new HttpError(400, "Selecione uma imagem válida.");
    }
    const novaUrl = await salvarFoto("perfil-bruna", req.file.buffer, req.file.mimetype);
    const { config, antiga } = store.atualizarFotoIA(novaUrl);
    await removerFoto(antiga);
    res.json({ ...config, padrao: IA_CONFIG_PADRAO });
  } catch (err) {
    next(err);
  }
});

app.delete("/api/ia/config/foto", async (_req, res, next) => {
  try {
    const { config, antiga } = store.atualizarFotoIA(null);
    await removerFoto(antiga);
    res.json({ ...config, padrao: IA_CONFIG_PADRAO });
  } catch (err) {
    next(err);
  }
});

app.post("/api/ia/chat", async (req, res, next) => {
  try {
    const body = (req.body || {}) as Record<string, unknown>;
    const mensagem = String(body.mensagem || "").trim();
    if (!mensagem) {
      throw new HttpError(400, "Digite uma mensagem para a assistente.");
    }
    const dataStr = String(body.data || "").trim() || hojeIso();
    validarDataIso(dataStr);
    const historico = Array.isArray(body.historico)
      ? (body.historico as Array<{ role?: string; text?: string }>)
      : [];

    const catalogo = store.listarTodosProdutos();
    const producaoAtual = store.carregarProducaoDia(dataStr);
    const configIA = store.carregarConfigIA();

    let resultado: { resposta: string; acoes: Record<string, unknown>[]; modelo: string };
    try {
      resultado = await conversarComIA({
        mensagem,
        dataStr,
        catalogo,
        producaoDia: producaoAtual,
        historico,
        configIA,
      });
    } catch (err) {
      throw new HttpError(502, sanitizarErroIA(err, "conectar com a Bruna"));
    }

    const acoesBrutas = resultado.acoes || [];
    const { acoesExecutadas, undoId, producao } =
      acoesBrutas.length > 0
        ? store.executarAcoesIA(dataStr, acoesBrutas)
        : { acoesExecutadas: [], undoId: null, producao: producaoAtual };

    res.json({
      resposta: resultado.resposta,
      acoes_executadas: acoesExecutadas,
      undo_id: undoId,
      producao,
    });
  } catch (err) {
    next(err);
  }
});

app.post("/api/ia/ler-foto", upload.single("file"), async (req, res, next) => {
  try {
    const dataStr = String(req.body?.data || "").trim() || hojeIso();
    validarDataIso(dataStr);
    if (!req.file || req.file.buffer.length === 0) {
      throw new HttpError(400, "Envie uma imagem válida.");
    }
    const catalogo = store.listarTodosProdutos();
    try {
      const leitura = await lerFotoProducao(req.file.buffer, req.file.mimetype, catalogo);
      res.json({ data: dataStr, ...leitura });
    } catch (err) {
      throw new HttpError(502, sanitizarErroIA(err, "ler a foto"));
    }
  } catch (err) {
    next(err);
  }
});

app.post("/api/ia/aplicar-foto", (req, res) => {
  const body = (req.body || {}) as Record<string, unknown>;
  const dataStr = String(body.data || "").trim() || hojeIso();
  validarDataIso(dataStr);
  const itens = Array.isArray(body.itens)
    ? (body.itens as Array<{ produto_id: string; quantidade?: number | null }>)
    : [];
  if (itens.length === 0) {
    throw new HttpError(400, "Selecione ao menos 1 item para aplicar.");
  }
  res.json(store.aplicarItensFoto(dataStr, itens));
});

app.post("/api/ia/ler-talao", upload.single("file"), async (req, res, next) => {
  try {
    const dataStr = String(req.body?.data || "").trim() || hojeIso();
    validarDataIso(dataStr);
    if (!req.file || req.file.buffer.length === 0) {
      throw new HttpError(400, "Envie uma imagem válida do talão.");
    }
    try {
      const dados = await lerFotoTalao(req.file.buffer, req.file.mimetype, dataStr);
      res.json(dados);
    } catch (err) {
      throw new HttpError(502, sanitizarErroIA(err, "ler o talão"));
    }
  } catch (err) {
    next(err);
  }
});

app.post("/api/ia/ler-cronograma", upload.single("file"), async (req, res, next) => {
  try {
    if (!req.file || req.file.buffer.length === 0) {
      throw new HttpError(400, "Envie uma imagem válida do bilhete.");
    }
    try {
      const dados = await lerFotoCronograma(req.file.buffer, req.file.mimetype);
      res.json(dados);
    } catch (err) {
      throw new HttpError(502, sanitizarErroIA(err, "ler o cronograma"));
    }
  } catch (err) {
    next(err);
  }
});

// ---------------------------------------------------------------------------
// Rotas — Encomendas & Empresas Fixas
// ---------------------------------------------------------------------------

app.get("/api/encomendas/agenda", (req, res) => {
  const ref = String(req.query.data_ref || "").trim() || hojeIso();
  validarDataIso(ref);
  const filtroRaw = String(req.query.filtro || "ativas");
  const filtro =
    filtroRaw === "hoje" || filtroRaw === "urgentes" || filtroRaw === "concluidas"
      ? filtroRaw
      : "ativas";

  const todas = store.listarEncomendasUnificadas(ref);
  const ativas = todas.filter((i) => !i.concluida);
  const pendentesHoje = ativas.filter((i) => i.data === ref);
  const atrasadas = ativas.filter((i) => i.atrasada);
  const urgentes = ativas.filter(
    (i) => i.urgencia === "atrasada" || i.urgencia === "proxima" || i.urgencia === "hoje"
  );

  let filtradas = ativas;
  if (filtro === "hoje") {
    filtradas = todas.filter((i) => i.data === ref);
  } else if (filtro === "urgentes") {
    filtradas = urgentes;
  } else if (filtro === "concluidas") {
    filtradas = todas
      .filter((i) => i.concluida)
      .sort((a, b) => b.data.localeCompare(a.data) || b.horario.localeCompare(a.horario));
  }

  res.json({
    data_ref: ref,
    filtro,
    contadores: {
      total_ativas: ativas.length,
      pendentes_hoje: pendentesHoje.length,
      atrasadas: atrasadas.length,
      urgentes: urgentes.length,
      concluidas: todas.length - ativas.length,
    },
    encomendas: filtradas,
  });
});

app.get("/api/encomendas/dia/:data_str", (req, res) => {
  const dataStr = req.params.data_str;
  validarDataIso(dataStr);
  const itens = store.listarEncomendasUnificadas(dataStr, dataStr);
  const pendentes = itens.filter((i) => !i.concluida);
  res.json({
    data: dataStr,
    total: itens.length,
    pendentes: pendentes.length,
    total_unidades: itens.reduce((acc, i) => acc + i.total_unidades, 0),
    encomendas: itens,
  });
});

function parseEncomendaPayload(body: Record<string, unknown>) {
  const nome = String(body.nome || "").trim();
  if (!nome) throw new HttpError(400, "Informe o nome do cliente.");
  const data = String(body.data || "").trim();
  validarDataIso(data);

  const rawItens = Array.isArray(body.itens) ? body.itens : [];
  const itens = rawItens
    .filter((i): i is Record<string, unknown> => Boolean(i && typeof i === "object"))
    .map((i) => ({
      produto_id: i.produto_id ? String(i.produto_id) : null,
      nome: String(i.nome || "").trim(),
      quantidade: Math.max(1, Number.parseInt(String(i.quantidade ?? 1), 10) || 1),
    }))
    .filter((i) => i.nome.length > 0);

  if (itens.length === 0) {
    throw new HttpError(400, "Adicione pelo menos 1 produto na encomenda.");
  }

  const sp = body.status_pagamento;
  const statusPagamento: "pago" | "entrada_paga" | "pagar_na_retirada" =
    sp === "pago" || sp === "entrada_paga" ? sp : "pagar_na_retirada";

  const pr = body.prioridade;
  const prioridade: "alta" | "normal" | "baixa" =
    pr === "alta" || pr === "baixa" ? pr : "normal";

  return {
    nome,
    endereco: String(body.endereco || "").trim(),
    telefone: String(body.telefone || "").trim(),
    data,
    horario: String(body.horario || "").trim(),
    itens,
    valor_total: Math.max(0, Number(body.valor_total || 0) || 0),
    valor_entrada: Math.max(0, Number(body.valor_entrada || 0) || 0),
    status_pagamento: statusPagamento,
    prioridade,
    observacoes: String(body.observacoes || "").trim(),
    concluida: Boolean(body.concluida),
  };
}

app.post("/api/encomendas/avulsas", (req, res) => {
  const dados = parseEncomendaPayload((req.body || {}) as Record<string, unknown>);
  res.status(201).json(store.criarEncomendaAvulsa(dados));
});

app.put("/api/encomendas/avulsas/:encomenda_id", (req, res) => {
  const id = parseIntId(req.params.encomenda_id, "Encomenda");
  const dados = parseEncomendaPayload((req.body || {}) as Record<string, unknown>);
  res.json(store.atualizarEncomendaAvulsa(id, dados));
});

app.patch("/api/encomendas/avulsas/:encomenda_id/rapido", (req, res) => {
  const id = parseIntId(req.params.encomenda_id, "Encomenda");
  const body = (req.body || {}) as Record<string, unknown>;
  res.json(
    store.patchEncomendaAvulsa(id, {
      pronta: typeof body.pronta === "boolean" ? body.pronta : undefined,
      concluida: typeof body.concluida === "boolean" ? body.concluida : undefined,
      status_pagamento:
        body.status_pagamento === "pago" ||
        body.status_pagamento === "entrada_paga" ||
        body.status_pagamento === "pagar_na_retirada"
          ? body.status_pagamento
          : undefined,
      prioridade:
        body.prioridade === "alta" ||
        body.prioridade === "normal" ||
        body.prioridade === "baixa"
          ? body.prioridade
          : undefined,
    })
  );
});

app.delete("/api/encomendas/avulsas/:encomenda_id", (req, res) => {
  const id = parseIntId(req.params.encomenda_id, "Encomenda");
  store.excluirEncomendaAvulsa(id);
  res.json({ excluida: true, id: req.params.encomenda_id });
});

function parseEmpresaPayload(body: Record<string, unknown>) {
  const nome = String(body.nome || "").trim();
  const produtoNome = String(body.produto_nome || "").trim();
  if (!nome || !produtoNome) {
    throw new HttpError(400, "Informe o nome da empresa e o produto.");
  }
  const pr = body.prioridade;
  const prioridade: "alta" | "normal" | "baixa" =
    pr === "normal" || pr === "baixa" ? pr : "alta";
  return {
    nome,
    produto_id: body.produto_id ? String(body.produto_id) : null,
    produto_nome: produtoNome,
    horario_padrao: String(body.horario_padrao || "").trim(),
    prioridade,
    observacoes: String(body.observacoes || "").trim(),
    ativo: body.ativo !== false,
  };
}

app.get("/api/empresas", (_req, res) => {
  res.json({ empresas: store.listarEmpresas() });
});

app.post("/api/empresas", (req, res) => {
  const dados = parseEmpresaPayload((req.body || {}) as Record<string, unknown>);
  res.status(201).json(store.criarEmpresa(dados));
});

app.put("/api/empresas/:empresa_id", (req, res) => {
  const id = parseIntId(req.params.empresa_id, "Empresa");
  const dados = parseEmpresaPayload((req.body || {}) as Record<string, unknown>);
  res.json(store.atualizarEmpresa(id, dados));
});

app.delete("/api/empresas/:empresa_id", (req, res) => {
  const id = parseIntId(req.params.empresa_id, "Empresa");
  store.excluirEmpresa(id);
  res.json({ excluida: true, id: req.params.empresa_id });
});

app.get("/api/empresas/:empresa_id/grade", (req, res) => {
  const id = parseIntId(req.params.empresa_id, "Empresa");
  const mesBase = String(req.query.mes || "").trim() || hojeIso().slice(0, 7);
  validarMesIso(mesBase);
  res.json(store.obterGradeEmpresa(id, mesBase));
});

app.put("/api/empresas/:empresa_id/grade/:data_str", (req, res) => {
  const id = parseIntId(req.params.empresa_id, "Empresa");
  validarDataIso(req.params.data_str);
  const body = (req.body || {}) as Record<string, unknown>;
  store.salvarDiaGrade(id, req.params.data_str, {
    quantidade:
      body.quantidade !== undefined && body.quantidade !== null
        ? Number.parseInt(String(body.quantidade), 10)
        : null,
    sem_entrega: Boolean(body.sem_entrega),
    limpar: Boolean(body.limpar),
    pronta: typeof body.pronta === "boolean" ? body.pronta : null,
    concluida: typeof body.concluida === "boolean" ? body.concluida : null,
  });
  res.json({ salvo: true, empresa_id: req.params.empresa_id, data: req.params.data_str });
});

app.post("/api/empresas/:empresa_id/grade/lote", (req, res) => {
  const id = parseIntId(req.params.empresa_id, "Empresa");
  const body = (req.body || {}) as Record<string, unknown>;
  const mes = String(body.mes || "").trim();
  validarMesIso(mes);
  const dias = Array.isArray(body.dias)
    ? (body.dias as Array<{ dia: number; quantidade?: number | null; sem_entrega?: boolean }>)
    : [];
  const aplicados = store.salvarLoteGrade(id, mes, dias);
  res.json({ aplicados, mes });
});

// ---------------------------------------------------------------------------
// Rotas — Perfis de Acesso (Produção / Patroa), Alarme e Conferência
// ---------------------------------------------------------------------------

app.get("/api/sistema/config", (_req, res) => {
  res.json(store.carregarConfigSistema());
});

app.put("/api/sistema/config", (req, res) => {
  const body = (req.body || {}) as Record<string, unknown>;
  const rawHorarios = Array.isArray(body.horarios_alarme) ? body.horarios_alarme : ["09:00"];
  const limposSet = new Set<string>();
  for (const h of rawHorarios) {
    const s = String(h || "").trim();
    if (/^\d{2}:\d{2}$/.test(s)) limposSet.add(s);
  }
  const horariosLimpos = limposSet.size > 0 ? Array.from(limposSet).sort() : ["09:00"];
  const antecedencia = Math.min(
    240,
    Math.max(5, Number.parseInt(String(body.aviso_antecedencia_min ?? 30), 10) || 30)
  );
  res.json(
    store.salvarConfigSistema(
      horariosLimpos,
      body.alarme_ativo !== false,
      body.alarme_som !== false,
      antecedencia
    )
  );
});

app.post("/api/perfil/validar-patroa", (req, res) => {
  const ip = ipCliente(req);
  checarLimitePin(ip);
  const body = (req.body || {}) as Record<string, unknown>;
  const pin = String(body.pin || "").trim();
  const pinCorreto = store.obterPinPatroa();
  if (!compararSegredo(pin, pinCorreto)) {
    registrarFalhaPin(ip);
    throw new HttpError(403, "PIN incorreto.");
  }
  limparFalhasPin(ip);
  res.json({ autorizado: true, perfil: "patroa" });
});

app.put("/api/perfil/alterar-pin", (req, res) => {
  const ip = ipCliente(req);
  checarLimitePin(ip);
  const body = (req.body || {}) as Record<string, unknown>;
  const pinAtual = String(body.pin_atual || "").trim();
  const pinNovo = String(body.pin_novo || "").trim();
  if (!/^\d{4,8}$/.test(pinNovo)) {
    throw new HttpError(400, "O novo PIN deve ter de 4 a 8 números.");
  }
  const pinCorreto = store.obterPinPatroa();
  if (!compararSegredo(pinAtual, pinCorreto)) {
    registrarFalhaPin(ip);
    throw new HttpError(403, "PIN atual incorreto.");
  }
  limparFalhasPin(ip);
  store.salvarPinPatroa(pinNovo);
  res.json({ alterado: true });
});

app.get("/api/conferencia/:data_str", (req, res) => {
  const dataStr = req.params.data_str;
  validarDataIso(dataStr);
  const producao = store.carregarProducaoDia(dataStr);
  const todasEnc = store.listarEncomendasUnificadas(dataStr);
  const encomendasConf = todasEnc.filter(
    (e) => e.data === dataStr || (e.atrasada && !e.concluida)
  );
  const encProntas = encomendasConf.filter((e) => e.pronta || e.concluida).length;

  res.json({
    data: dataStr,
    encomendas: encomendasConf,
    producao: producao.itens,
    totais: {
      encomendas_total: encomendasConf.length,
      encomendas_prontas: encProntas,
      encomendas_pendentes: encomendasConf.length - encProntas,
      producao_total: producao.totais.produtos_selecionados,
      producao_prontos: producao.totais.produtos_prontos,
    },
  });
});

// Tratamento centralizado de erros no formato FastAPI ({ detail })
app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
  if (err instanceof HttpError || err instanceof StorageError) {
    res.status(err.status).json({ detail: err.message });
    return;
  }
  if (err instanceof multer.MulterError) {
    if (err.code === "LIMIT_FILE_SIZE") {
      res.status(413).json({ detail: "Imagem muito grande (máximo 15 MB)." });
      return;
    }
    res.status(400).json({ detail: "Falha ao processar o arquivo enviado." });
    return;
  }
  console.error("[Server Error]", err);
  res.status(500).json({ detail: "Erro interno do servidor." });
});

const PORT = Number.parseInt(process.env.PORT || "3000", 10) || 3000;
app.listen(PORT, "0.0.0.0", () => {
  console.log(`Panificadora São Pedro rodando em http://0.0.0.0:${PORT}`);
});
