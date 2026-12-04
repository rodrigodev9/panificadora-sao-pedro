import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const BASE_DIR = process.cwd();
const CATALOGO_JSON_PATH = path.join(BASE_DIR, "dados", "catalogo_base.json");

export const DIAS_SEMANA_PT = [
  "Segunda-feira",
  "Terça-feira",
  "Quarta-feira",
  "Quinta-feira",
  "Sexta-feira",
  "Sábado",
  "Domingo",
];

export const DIAS_SEMANA_CURTO = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

export const MESES_PT = [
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
];

export const IA_CONFIG_PADRAO = {
  nome: "Bruna",
  papel: "Dona da Panificadora São Pedro",
  personalidade:
    "Você é a Bruna, dona da Panificadora São Pedro. " +
    "Fale com carinho, firmeza e praticidade de quem conhece o dia a dia da padaria de perto. " +
    "Seja direta, acolhedora e objetiva nas respostas durante o turno, comemorando quando a produção " +
    "rende bem e ajudando rápido nos cálculos e lançamentos sem enrolação.",
};

export const SISTEMA_CONFIG_PADRAO = {
  pin_patroa: "1234",
  horarios_alarme: ["09:00"],
  alarme_ativo: true,
  alarme_som: true,
  aviso_antecedencia_min: 30,
};

export class HttpError extends Error {
  status: number;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

export interface Produto {
  id: string;
  nome: string;
  categoria: string;
  modo_padrao: "tela" | "unidade";
  unidades_por_tela: number | null;
  foto_url: string | null;
  ativo: boolean;
  ordem: number;
  criado_em?: string;
  atualizado_em?: string;
}

export interface Fornada {
  id: number;
  data: string;
  produto_id: string;
  modo: "tela" | "unidade";
  qtd_telas: number;
  unidades_por_tela: number | null;
  soltos: number;
  total_unidades: number;
  origem: "balcao" | "encomenda";
  criado_em: string;
}

export interface ProducaoDiariaRegistro {
  id: number;
  data: string;
  produto_id: string;
  qtd_telas: number;
  un_por_tela: number | null;
  qtd_soltos: number;
  total_unidades: number;
  pronto: boolean;
  updated_at: string;
}

export interface ProducaoDiaItem {
  registro_id: number;
  produto: Produto;
  total_unidades: number;
  total_telas: number;
  un_por_tela: number | null;
  total_soltos: number;
  pronto: boolean;
  qtd_fornadas: number;
  updated_at: string;
  fornadas: Fornada[];
}

export interface ProducaoDiaResponse {
  data: string;
  totais: {
    produtos_selecionados: number;
    produtos_lancados: number;
    produtos_prontos: number;
    total_unidades: number;
    total_telas: number;
    total_soltos: number;
    total_fornadas: number;
  };
  itens: ProducaoDiaItem[];
}

export interface ItemEncomenda {
  produto_id?: string | null;
  nome: string;
  quantidade: number;
}

export interface EncomendaAvulsaRow {
  id: number;
  nome: string;
  endereco: string;
  telefone: string;
  data: string;
  horario: string;
  itens: ItemEncomenda[];
  valor_total: number;
  valor_entrada: number;
  status_pagamento: "pago" | "entrada_paga" | "pagar_na_retirada";
  prioridade: "alta" | "normal" | "baixa";
  observacoes: string;
  pronta: boolean;
  concluida: boolean;
  criado_em: string;
  atualizado_em: string;
}

export interface EmpresaRecorrenteRow {
  id: number;
  nome: string;
  produto_id: string | null;
  produto_nome: string;
  horario_padrao: string;
  prioridade: "alta" | "normal" | "baixa";
  observacoes: string;
  ativo: boolean;
  criado_em: string;
  atualizado_em: string;
}

export interface CronogramaDiarioRow {
  id: number;
  empresa_id: number;
  data: string;
  quantidade: number | null;
  sem_entrega: boolean;
  pronta: boolean;
  concluida: boolean;
  updated_at: string;
}

export interface EncomendaUnificada {
  tipo: "avulsa" | "recorrente";
  id: number;
  empresa_id?: number;
  chave: string;
  nome: string;
  endereco: string;
  telefone: string;
  data: string;
  horario: string;
  itens: ItemEncomenda[];
  total_unidades: number;
  valor_total: number;
  valor_entrada: number;
  status_pagamento: "pago" | "entrada_paga" | "pagar_na_retirada";
  prioridade: "alta" | "normal" | "baixa";
  urgencia: string;
  minutos_restantes: number | null;
  observacoes: string;
  pronta: boolean;
  concluida: boolean;
  atrasada: boolean;
  eh_hoje: boolean;
  atualizado_em: string;
}

export interface ConfigIA {
  nome: string;
  papel: string;
  personalidade: string;
  foto_url: string | null;
  atualizado_em: string;
}

export interface ConfigSistemaInterna {
  pin_patroa: string;
  horarios_alarme: string[];
  alarme_ativo: boolean;
  alarme_som: boolean;
  aviso_antecedencia_min: number;
  atualizado_em: string;
}

// ---------------------------------------------------------------------------
// Utilitários de Data / Fuso (America/Sao_Paulo)
// ---------------------------------------------------------------------------

function partesAgora(): { year: string; month: string; day: string; hour: string; minute: string; second: string } {
  const tz = process.env.TZ || "America/Sao_Paulo";
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: tz,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).formatToParts(new Date());

  const get = (type: string) => parts.find((p) => p.type === type)?.value || "00";
  const hour = get("hour") === "24" ? "00" : get("hour");
  return {
    year: get("year"),
    month: get("month"),
    day: get("day"),
    hour,
    minute: get("minute"),
    second: get("second"),
  };
}

export function agoraIso(): string {
  const p = partesAgora();
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}`;
}

export function hojeIso(): string {
  const p = partesAgora();
  return `${p.year}-${p.month}-${p.day}`;
}

export function validarDataIso(dataStr: string): { year: number; month: number; day: number } {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dataStr || "");
  if (!match) {
    throw new HttpError(400, "Data inválida. Use o formato AAAA-MM-DD.");
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const dt = new Date(Date.UTC(year, month - 1, day));
  if (
    dt.getUTCFullYear() !== year ||
    dt.getUTCMonth() + 1 !== month ||
    dt.getUTCDate() !== day
  ) {
    throw new HttpError(400, "Data inválida. Use o formato AAAA-MM-DD.");
  }
  return { year, month, day };
}

export function validarMesIso(mesStr: string): { year: number; month: number } {
  const match = /^(\d{4})-(\d{2})$/.exec(mesStr || "");
  if (!match) {
    throw new HttpError(400, "Mês inválido. Use AAAA-MM.");
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  if (month < 1 || month > 12) {
    throw new HttpError(400, "Mês fora do intervalo 01..12.");
  }
  return { year, month };
}

/** Retorna índice do dia da semana igual ao Python date.weekday(): 0=Segunda .. 6=Domingo */
export function weekdayPython(dataStr: string): number {
  const { year, month, day } = validarDataIso(dataStr);
  const jsDay = new Date(Date.UTC(year, month - 1, day)).getUTCDay(); // 0=Sun..6=Sat
  return (jsDay + 6) % 7;
}

export function diasNoMes(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

export function somarDiasIso(dataStr: string, deltaDias: number): string {
  const { year, month, day } = validarDataIso(dataStr);
  const dt = new Date(Date.UTC(year, month - 1, day + deltaDias));
  const y = dt.getUTCFullYear();
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function formatarDataBr(dataStr: string): string {
  const { year, month, day } = validarDataIso(dataStr);
  return `${String(day).padStart(2, "0")}/${String(month).padStart(2, "0")}/${year}`;
}

export function gerarSlug(texto: string): string {
  const semAcentos = texto
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "");
  const slug = semAcentos
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "produto";
}

export function normalizarHorarioOrdem(horario: string): string {
  const txt = (horario || "").trim().toLowerCase();
  if (!txt) return "99:99";
  const m = /^(\d{1,2})(?::|h)?(\d{2})?/.exec(txt);
  if (!m) return "98:00";
  const hh = String(Number(m[1])).padStart(2, "0");
  const mm = String(Number(m[2] || 0)).padStart(2, "0");
  return `${hh}:${mm}`;
}

export function classificarUrgenciaEntrega(
  dataItem: string,
  horarioItem: string,
  concluida: boolean,
  pronta: boolean,
  dataRef: string
): { urgencia: string; atrasada: boolean; minutosRestantes: number | null } {
  const hojeReal = hojeIso();
  const horaNorm = normalizarHorarioOrdem(horarioItem);

  if (concluida) {
    return { urgencia: "entregue", atrasada: false, minutosRestantes: null };
  }
  if (dataItem < dataRef) {
    return { urgencia: "atrasada", atrasada: true, minutosRestantes: -9999 };
  }

  const amanhaIso = somarDiasIso(dataRef, 1);
  if (dataItem === dataRef) {
    let minutosRestantes: number | null = null;
    if (dataItem === hojeReal && horaNorm < "90:00") {
      const [hhStr, mmStr] = horaNorm.split(":");
      const hh = Number(hhStr);
      const mm = Number(mmStr);
      if (Number.isFinite(hh) && Number.isFinite(mm)) {
        const agora = partesAgora();
        const agoraMin = Number(agora.hour) * 60 + Number(agora.minute);
        const alvoMin = hh * 60 + mm;
        minutosRestantes = alvoMin - agoraMin;
        if (minutosRestantes < 0 && !pronta) {
          return { urgencia: "atrasada", atrasada: true, minutosRestantes };
        }
        if (minutosRestantes <= 120) {
          return { urgencia: "proxima", atrasada: false, minutosRestantes };
        }
      }
    }
    return { urgencia: "hoje", atrasada: false, minutosRestantes };
  }

  if (dataItem === amanhaIso) {
    return { urgencia: "amanha", atrasada: false, minutosRestantes: null };
  }
  return { urgencia: "futura", atrasada: false, minutosRestantes: null };
}

function compararOrdemEntrega(a: EncomendaUnificada, b: EncomendaUnificada): number {
  const concA = a.concluida ? 1 : 0;
  const concB = b.concluida ? 1 : 0;
  if (concA !== concB) return concA - concB;

  const atrA = a.atrasada ? 0 : 1;
  const atrB = b.atrasada ? 0 : 1;
  if (atrA !== atrB) return atrA - atrB;

  if (a.data !== b.data) return a.data.localeCompare(b.data);

  const hA = normalizarHorarioOrdem(a.horario);
  const hB = normalizarHorarioOrdem(b.horario);
  if (hA !== hB) return hA.localeCompare(hB);

  const pA = a.pronta ? 1 : 0;
  const pB = b.pronta ? 1 : 0;
  if (pA !== pB) return pA - pB;

  return a.nome.toLowerCase().localeCompare(b.nome.toLowerCase());
}

// ---------------------------------------------------------------------------
// Store em Memória (Fiel ao SQLiteStore / FirestoreStore originais)
// ---------------------------------------------------------------------------

interface UndoEntry {
  descricao: string;
  snapshot: {
    data: string;
    producao_diaria: ProducaoDiariaRegistro[];
    fornadas: Fornada[];
  };
  criado_em: string;
}

export class PadariaMemoryStore {
  backendNome = "memoria";

  private produtos = new Map<string, Produto>();
  private producaoDiaria = new Map<string, ProducaoDiariaRegistro>(); // key: `${data}__${produto_id}`
  private fornadas = new Map<number, Fornada>();
  private encomendasAvulsas = new Map<number, EncomendaAvulsaRow>();
  private empresas = new Map<number, EmpresaRecorrenteRow>();
  private cronogramas = new Map<string, CronogramaDiarioRow>(); // key: `${empresa_id}__${data}`
  private configIA: ConfigIA;
  private configSistema: ConfigSistemaInterna;

  private undoStore = new Map<string, UndoEntry>();
  private maxUndo = 60;
  private nextId = 1;

  constructor() {
    const agora = agoraIso();
    this.configIA = {
      ...IA_CONFIG_PADRAO,
      foto_url: null,
      atualizado_em: agora,
    };
    this.configSistema = {
      ...SISTEMA_CONFIG_PADRAO,
      horarios_alarme: [...SISTEMA_CONFIG_PADRAO.horarios_alarme],
      atualizado_em: agora,
    };
  }

  private gerarId(): number {
    return this.nextId++;
  }

  private pdKey(dataStr: string, produtoId: string): string {
    return `${dataStr}__${produtoId}`;
  }

  private cronKey(empresaId: number, dataStr: string): string {
    return `${empresaId}__${dataStr}`;
  }

  infoConexao(): Record<string, unknown> {
    return {
      backend: this.backendNome,
      detalhe: "Memória local (Node.js)",
      backups_locais: false,
    };
  }

  inicializar(): void {
    if (this.produtos.size > 0) return;
    const agora = agoraIso();
    let itens: Array<Record<string, unknown>> = [];
    try {
      if (fs.existsSync(CATALOGO_JSON_PATH)) {
        const raw = JSON.parse(fs.readFileSync(CATALOGO_JSON_PATH, "utf-8")) as {
          produtos?: Array<Record<string, unknown>>;
        };
        itens = Array.isArray(raw.produtos) ? raw.produtos : [];
      }
    } catch {
      itens = [];
    }

    itens.forEach((item, idx) => {
      const id = String(item.id || gerarSlug(String(item.nome || `produto-${idx}`)));
      const modo = item.modo_padrao === "tela" ? "tela" : "unidade";
      const unTela =
        typeof item.unidades_por_tela === "number" && item.unidades_por_tela > 0
          ? item.unidades_por_tela
          : null;
      this.produtos.set(id, {
        id,
        nome: String(item.nome || id),
        categoria: String(item.categoria || "Outros"),
        modo_padrao: modo,
        unidades_por_tela: unTela,
        foto_url: null,
        ativo: item.ativo !== false,
        ordem: idx,
        criado_em: agora,
        atualizado_em: agora,
      });
    });
  }

  private serProd(p: Produto): Produto {
    return {
      id: p.id,
      nome: p.nome,
      categoria: p.categoria,
      modo_padrao: p.modo_padrao,
      unidades_por_tela: p.unidades_por_tela,
      foto_url: p.foto_url ?? null,
      ativo: p.ativo,
      ordem: p.ordem,
    };
  }

  private capturarSnapshotDia(dataStr: string) {
    const pds = Array.from(this.producaoDiaria.values())
      .filter((r) => r.data === dataStr)
      .map((r) => ({ ...r }));
    const forns = Array.from(this.fornadas.values())
      .filter((f) => f.data === dataStr)
      .sort((a, b) => a.id - b.id)
      .map((f) => ({ ...f }));
    return { data: dataStr, producao_diaria: pds, fornadas: forns };
  }

  private registrarUndo(
    snapshot: UndoEntry["snapshot"],
    descricao: string
  ): string {
    const undoId = crypto.randomBytes(6).toString("hex");
    this.undoStore.set(undoId, {
      descricao,
      snapshot,
      criado_em: agoraIso(),
    });
    if (this.undoStore.size > this.maxUndo) {
      const primeiro = this.undoStore.keys().next().value;
      if (primeiro) this.undoStore.delete(primeiro);
    }
    return undoId;
  }

  desfazerAcao(undoId: string) {
    const reg = this.undoStore.get(undoId);
    if (!reg) {
      throw new HttpError(404, "Ação já desfeita ou expirada.");
    }
    this.undoStore.delete(undoId);
    const { data, producao_diaria, fornadas } = reg.snapshot;

    for (const [k, f] of this.fornadas.entries()) {
      if (f.data === data) this.fornadas.delete(k);
    }
    for (const [k, pd] of this.producaoDiaria.entries()) {
      if (pd.data === data) this.producaoDiaria.delete(k);
    }
    for (const r of producao_diaria) {
      this.producaoDiaria.set(this.pdKey(r.data, r.produto_id), { ...r });
    }
    for (const f of fornadas) {
      this.fornadas.set(f.id, { ...f });
    }

    return {
      desfeito: true,
      descricao: reg.descricao,
      data,
      producao: this.carregarProducaoDia(data),
    };
  }

  private syncPd(dataStr: string, produtoId: string): void {
    const rows = Array.from(this.fornadas.values())
      .filter((f) => f.data === dataStr && f.produto_id === produtoId)
      .sort((a, b) => a.id - b.id);

    const somaTelas = rows.reduce((acc, r) => acc + r.qtd_telas, 0);
    const somaSoltos = rows.reduce((acc, r) => acc + r.soltos, 0);
    const somaUnidades = rows.reduce((acc, r) => acc + r.total_unidades, 0);
    let ultimoUnTela: number | null = null;
    for (let i = rows.length - 1; i >= 0; i--) {
      if (rows[i].unidades_por_tela) {
        ultimoUnTela = rows[i].unidades_por_tela;
        break;
      }
    }

    const key = this.pdKey(dataStr, produtoId);
    const existente = this.producaoDiaria.get(key);
    this.producaoDiaria.set(key, {
      id: existente ? existente.id : this.gerarId(),
      data: dataStr,
      produto_id: produtoId,
      qtd_telas: somaTelas,
      un_por_tela: ultimoUnTela,
      qtd_soltos: somaSoltos,
      total_unidades: somaUnidades,
      pronto: existente ? existente.pronto : false,
      updated_at: agoraIso(),
    });
  }

  // --- Produtos ---

  listarTodosProdutos(): Produto[] {
    return Array.from(this.produtos.values())
      .map((p) => this.serProd(p))
      .sort((a, b) => a.ordem - b.ordem || a.nome.toLowerCase().localeCompare(b.nome.toLowerCase()));
  }

  listarProdutosFiltrados(busca = "", categoria = "", incluirInativos = false) {
    const todos = this.listarTodosProdutos();
    const catOrdem = new Map<string, number>();
    for (const p of todos) {
      if (!catOrdem.has(p.categoria)) {
        catOrdem.set(p.categoria, p.ordem);
      }
    }
    const categorias = Array.from(catOrdem.keys()).sort((a, b) => {
      const oa = catOrdem.get(a) ?? 0;
      const ob = catOrdem.get(b) ?? 0;
      return oa - ob || a.toLowerCase().localeCompare(b.toLowerCase());
    });

    let produtos = todos;
    if (!incluirInativos) {
      produtos = produtos.filter((p) => p.ativo);
    }
    const catTrim = categoria.trim();
    if (catTrim) {
      produtos = produtos.filter((p) => p.categoria === catTrim);
    }
    const termo = busca.trim();
    if (termo) {
      const termoNorm = gerarSlug(termo).replace(/-/g, " ");
      const termoLower = termo.toLowerCase();
      produtos = produtos.filter(
        (p) =>
          p.nome.toLowerCase().includes(termoLower) ||
          p.categoria.toLowerCase().includes(termoLower) ||
          gerarSlug(p.nome).replace(/-/g, " ").includes(termoNorm)
      );
    }

    return { categorias, produtos };
  }

  criarProduto(
    nome: string,
    categoria: string,
    modoPadrao: "tela" | "unidade",
    unidadesPorTela: number | null,
    ativo: boolean
  ): Produto {
    const baseId = gerarSlug(nome);
    let pid = baseId;
    let contador = 2;
    while (this.produtos.has(pid)) {
      pid = `${baseId}-${contador++}`;
    }
    let maxOrdem = 0;
    for (const p of this.produtos.values()) {
      if (p.ordem > maxOrdem) maxOrdem = p.ordem;
    }
    const agora = agoraIso();
    const novo: Produto = {
      id: pid,
      nome,
      categoria,
      modo_padrao: modoPadrao,
      unidades_por_tela: unidadesPorTela,
      foto_url: null,
      ativo,
      ordem: maxOrdem + 1,
      criado_em: agora,
      atualizado_em: agora,
    };
    this.produtos.set(pid, novo);
    return this.serProd(novo);
  }

  atualizarProduto(params: {
    produtoId: string;
    nome?: string | null;
    categoria?: string | null;
    modoPadrao?: "tela" | "unidade" | null;
    unidadesPorTela?: number | null;
    limparUnidadesPorTela?: boolean;
    ativo?: boolean | null;
  }): Produto {
    const atual = this.produtos.get(params.produtoId);
    if (!atual) {
      throw new HttpError(404, "Produto não encontrado.");
    }
    const nome = params.nome !== undefined && params.nome !== null ? params.nome.trim() : atual.nome;
    const categoria =
      params.categoria !== undefined && params.categoria !== null
        ? params.categoria.trim()
        : atual.categoria;
    if (!nome || !categoria) {
      throw new HttpError(400, "Nome e categoria não podem ficar vazios.");
    }
    const modoPadrao = params.modoPadrao ?? atual.modo_padrao;
    const unidadesPorTela = params.limparUnidadesPorTela
      ? null
      : params.unidadesPorTela !== undefined && params.unidadesPorTela !== null
        ? params.unidadesPorTela
        : atual.unidades_por_tela;
    const ativo = params.ativo !== undefined && params.ativo !== null ? params.ativo : atual.ativo;

    atual.nome = nome;
    atual.categoria = categoria;
    atual.modo_padrao = modoPadrao;
    atual.unidades_por_tela = unidadesPorTela;
    atual.ativo = ativo;
    atual.atualizado_em = agoraIso();

    return this.serProd(atual);
  }

  atualizarFotoProduto(
    produtoId: string,
    novaUrl: string | null
  ): { produto: Produto; fotoAntiga: string | null } {
    const atual = this.produtos.get(produtoId);
    if (!atual) {
      throw new HttpError(404, "Produto não encontrado.");
    }
    const fotoAntiga = atual.foto_url;
    atual.foto_url = novaUrl;
    atual.atualizado_em = agoraIso();
    return { produto: this.serProd(atual), fotoAntiga };
  }

  excluirProduto(produtoId: string): { nome: string; fotoAntiga: string | null } {
    const atual = this.produtos.get(produtoId);
    if (!atual) {
      throw new HttpError(404, "Produto não encontrado.");
    }
    const nome = atual.nome;
    const fotoAntiga = atual.foto_url;
    this.produtos.delete(produtoId);

    for (const [k, pd] of this.producaoDiaria.entries()) {
      if (pd.produto_id === produtoId) this.producaoDiaria.delete(k);
    }
    for (const [k, f] of this.fornadas.entries()) {
      if (f.produto_id === produtoId) this.fornadas.delete(k);
    }
    for (const emp of this.empresas.values()) {
      if (emp.produto_id === produtoId) emp.produto_id = null;
    }
    return { nome, fotoAntiga };
  }

  // --- Produção Diária ---

  carregarProducaoDia(dataStr: string): ProducaoDiaResponse {
    const forns = Array.from(this.fornadas.values())
      .filter((f) => f.data === dataStr)
      .sort((a, b) => a.id - b.id);

    const porProd = new Map<string, Fornada[]>();
    for (const f of forns) {
      const lista = porProd.get(f.produto_id) || [];
      lista.push({ ...f });
      porProd.set(f.produto_id, lista);
    }

    const regs = Array.from(this.producaoDiaria.values())
      .filter((r) => r.data === dataStr && this.produtos.has(r.produto_id))
      .sort((a, b) => {
        const pa = a.pronto ? 1 : 0;
        const pb = b.pronto ? 1 : 0;
        if (pa !== pb) return pa - pb;
        const prodA = this.produtos.get(a.produto_id)!;
        const prodB = this.produtos.get(b.produto_id)!;
        if (prodA.ordem !== prodB.ordem) return prodA.ordem - prodB.ordem;
        return prodA.nome.toLowerCase().localeCompare(prodB.nome.toLowerCase());
      });

    let tUn = 0;
    let tTelas = 0;
    let tSoltos = 0;
    let tForn = 0;
    let pLanc = 0;
    let pPront = 0;

    const itens: ProducaoDiaItem[] = regs.map((row) => {
      const prod = this.serProd(this.produtos.get(row.produto_id)!);
      const fList = porProd.get(prod.id) || [];
      if (row.total_unidades > 0) pLanc++;
      if (row.pronto) pPront++;
      tUn += row.total_unidades;
      tTelas += row.qtd_telas;
      tSoltos += row.qtd_soltos;
      tForn += fList.length;

      return {
        registro_id: row.id,
        produto: prod,
        total_unidades: row.total_unidades,
        total_telas: row.qtd_telas,
        un_por_tela: row.un_por_tela,
        total_soltos: row.qtd_soltos,
        pronto: row.pronto,
        qtd_fornadas: fList.length,
        updated_at: row.updated_at,
        fornadas: fList,
      };
    });

    return {
      data: dataStr,
      totais: {
        produtos_selecionados: itens.length,
        produtos_lancados: pLanc,
        produtos_prontos: pPront,
        total_unidades: tUn,
        total_telas: tTelas,
        total_soltos: tSoltos,
        total_fornadas: tForn,
      },
      itens,
    };
  }

  alternarProdutoDoDia(dataStr: string, produtoId: string, forcarRemocao: boolean) {
    const prod = this.produtos.get(produtoId);
    if (!prod) {
      throw new HttpError(404, "Produto não encontrado.");
    }
    const key = this.pdKey(dataStr, produtoId);
    const reg = this.producaoDiaria.get(key);
    let undoId: string | null = null;
    let selecionado: boolean;

    if (reg) {
      if (reg.total_unidades > 0 && !forcarRemocao) {
        throw new HttpError(
          409,
          "Este produto já possui fornadas lançadas hoje. Zere as fornadas ou confirme a remoção."
        );
      }
      const snap = this.capturarSnapshotDia(dataStr);
      for (const [fk, f] of this.fornadas.entries()) {
        if (f.data === dataStr && f.produto_id === produtoId) this.fornadas.delete(fk);
      }
      this.producaoDiaria.delete(key);
      undoId = this.registrarUndo(snap, `Remoção de ${prod.nome}`);
      selecionado = false;
    } else {
      this.producaoDiaria.set(key, {
        id: this.gerarId(),
        data: dataStr,
        produto_id: produtoId,
        qtd_telas: 0,
        un_por_tela: null,
        qtd_soltos: 0,
        total_unidades: 0,
        pronto: false,
        updated_at: agoraIso(),
      });
      selecionado = true;
    }

    return {
      data: dataStr,
      produto_id: produtoId,
      selecionado,
      undo_id: undoId,
    };
  }

  removerProdutoDoDia(dataStr: string, produtoId: string) {
    const prod = this.produtos.get(produtoId);
    const snap = this.capturarSnapshotDia(dataStr);
    for (const [fk, f] of this.fornadas.entries()) {
      if (f.data === dataStr && f.produto_id === produtoId) this.fornadas.delete(fk);
    }
    this.producaoDiaria.delete(this.pdKey(dataStr, produtoId));
    const undoId = this.registrarUndo(snap, `Remoção de ${prod ? prod.nome : produtoId}`);
    return {
      removido: true,
      produto_id: produtoId,
      undo_id: undoId,
      producao: this.carregarProducaoDia(dataStr),
    };
  }

  lancarFornada(params: {
    dataStr: string;
    produtoId: string;
    modo: "tela" | "unidade";
    qtdTelas: number;
    unTela: number | null;
    soltos: number;
    totalUnidades: number;
    salvarPadrao: boolean;
    origem: "balcao" | "encomenda";
  }) {
    const prod = this.produtos.get(params.produtoId);
    if (!prod) {
      throw new HttpError(404, "Produto não encontrado.");
    }
    const snap = this.capturarSnapshotDia(params.dataStr);
    const agora = agoraIso();
    const fornada: Fornada = {
      id: this.gerarId(),
      data: params.dataStr,
      produto_id: params.produtoId,
      modo: params.modo,
      qtd_telas: params.qtdTelas,
      unidades_por_tela: params.unTela,
      soltos: params.soltos,
      total_unidades: params.totalUnidades,
      origem: params.origem,
      criado_em: agora,
    };
    this.fornadas.set(fornada.id, fornada);
    this.syncPd(params.dataStr, params.produtoId);

    if (params.salvarPadrao && params.modo === "tela" && params.unTela) {
      prod.unidades_por_tela = params.unTela;
      prod.modo_padrao = "tela";
      prod.atualizado_em = agora;
    }

    const undoId = this.registrarUndo(snap, `Lançamento em ${prod.nome}`);
    return {
      fornada: { ...fornada },
      undo_id: undoId,
      producao: this.carregarProducaoDia(params.dataStr),
    };
  }

  editarFornada(params: {
    fornadaId: number;
    modo: "tela" | "unidade";
    qtdTelas: number;
    unTela: number | null;
    soltos: number;
    totalUnidades: number;
    salvarPadrao: boolean;
  }) {
    const atual = this.fornadas.get(params.fornadaId);
    if (!atual) {
      throw new HttpError(404, "Fornada não encontrada.");
    }
    const snap = this.capturarSnapshotDia(atual.data);
    atual.modo = params.modo;
    atual.qtd_telas = params.qtdTelas;
    atual.unidades_por_tela = params.unTela;
    atual.soltos = params.soltos;
    atual.total_unidades = params.totalUnidades;
    this.syncPd(atual.data, atual.produto_id);

    if (params.salvarPadrao && params.modo === "tela" && params.unTela) {
      const prod = this.produtos.get(atual.produto_id);
      if (prod) {
        prod.unidades_por_tela = params.unTela;
        prod.modo_padrao = "tela";
        prod.atualizado_em = agoraIso();
      }
    }

    const undoId = this.registrarUndo(snap, "Edição de fornada");
    return {
      fornada: { ...atual },
      undo_id: undoId,
      producao: this.carregarProducaoDia(atual.data),
    };
  }

  excluirFornada(fornadaId: number) {
    const atual = this.fornadas.get(fornadaId);
    if (!atual) {
      throw new HttpError(404, "Fornada não encontrada.");
    }
    const snap = this.capturarSnapshotDia(atual.data);
    this.fornadas.delete(fornadaId);
    this.syncPd(atual.data, atual.produto_id);
    const undoId = this.registrarUndo(snap, "Exclusão de fornada");
    return {
      excluida_id: String(fornadaId),
      undo_id: undoId,
      producao: this.carregarProducaoDia(atual.data),
    };
  }

  zerarFornadasProduto(dataStr: string, produtoId: string) {
    const snap = this.capturarSnapshotDia(dataStr);
    for (const [fk, f] of this.fornadas.entries()) {
      if (f.data === dataStr && f.produto_id === produtoId) this.fornadas.delete(fk);
    }
    this.syncPd(dataStr, produtoId);
    const undoId = this.registrarUndo(snap, "Zerar produção do item");
    return {
      zerado: true,
      undo_id: undoId,
      producao: this.carregarProducaoDia(dataStr),
    };
  }

  alternarProntoProduto(dataStr: string, produtoId: string, pronto: boolean) {
    const key = this.pdKey(dataStr, produtoId);
    const existente = this.producaoDiaria.get(key);
    if (existente) {
      existente.pronto = pronto;
      existente.updated_at = agoraIso();
    } else {
      this.producaoDiaria.set(key, {
        id: this.gerarId(),
        data: dataStr,
        produto_id: produtoId,
        qtd_telas: 0,
        un_por_tela: null,
        qtd_soltos: 0,
        total_unidades: 0,
        pronto,
        updated_at: agoraIso(),
      });
    }
    return {
      pronto,
      producao: this.carregarProducaoDia(dataStr),
    };
  }

  executarAcoesIA(
    dataStr: string,
    acoesBrutas: Record<string, unknown>[]
  ): { acoesExecutadas: string[]; undoId: string | null; producao: ProducaoDiaResponse } {
    const acoesExecutadas: string[] = [];
    let undoId: string | null = null;
    const snap = this.capturarSnapshotDia(dataStr);
    const agora = agoraIso();

    for (const acao of acoesBrutas) {
      if (!acao || typeof acao !== "object") continue;
      const tipo = String(acao.tipo || "");
      const pid = String(acao.produto_id || "");
      const prod = this.produtos.get(pid);
      if (!prod) continue;

      const key = this.pdKey(dataStr, pid);
      if (tipo === "selecionar_produto") {
        if (!this.producaoDiaria.has(key)) {
          this.producaoDiaria.set(key, {
            id: this.gerarId(),
            data: dataStr,
            produto_id: pid,
            qtd_telas: 0,
            un_por_tela: null,
            qtd_soltos: 0,
            total_unidades: 0,
            pronto: false,
            updated_at: agora,
          });
        }
        acoesExecutadas.push(`Selecionado: ${prod.nome}`);
      } else if (tipo === "remover_produto_dia") {
        for (const [fk, f] of this.fornadas.entries()) {
          if (f.data === dataStr && f.produto_id === pid) this.fornadas.delete(fk);
        }
        this.producaoDiaria.delete(key);
        acoesExecutadas.push(`Removido do dia: ${prod.nome}`);
      } else if (tipo === "zerar_produto_dia") {
        for (const [fk, f] of this.fornadas.entries()) {
          if (f.data === dataStr && f.produto_id === pid) this.fornadas.delete(fk);
        }
        this.syncPd(dataStr, pid);
        acoesExecutadas.push(`Zerado no dia: ${prod.nome}`);
      } else if (tipo === "lancar_fornada") {
        const modo: "tela" | "unidade" = acao.modo === "tela" ? "tela" : "unidade";
        const qtdTelas = Number.parseInt(String(acao.qtd_telas ?? 0), 10) || 0;
        const unTela =
          acao.unidades_por_tela !== undefined && acao.unidades_por_tela !== null
            ? Number.parseInt(String(acao.unidades_por_tela), 10)
            : modo === "tela"
              ? prod.unidades_por_tela
              : null;
        const soltos = Number.parseInt(String(acao.soltos ?? 0), 10) || 0;
        const totalUn = Number.parseInt(String(acao.total_unidades ?? 0), 10) || 0;

        if (modo === "tela") {
          if (qtdTelas > 0 && (!unTela || unTela <= 0)) continue;
          const totalCalc = qtdTelas * (unTela || 0) + soltos;
          if (totalCalc <= 0) continue;
          const fornada: Fornada = {
            id: this.gerarId(),
            data: dataStr,
            produto_id: pid,
            modo: "tela",
            qtd_telas: qtdTelas,
            unidades_por_tela: unTela,
            soltos,
            total_unidades: totalCalc,
            origem: "balcao",
            criado_em: agora,
          };
          this.fornadas.set(fornada.id, fornada);
          if (acao.salvar_padrao && unTela) {
            prod.unidades_por_tela = unTela;
            prod.modo_padrao = "tela";
            prod.atualizado_em = agora;
          }
          this.syncPd(dataStr, pid);
          acoesExecutadas.push(`+${totalCalc} un em ${prod.nome} (${qtdTelas} telas)`);
        } else {
          if (totalUn <= 0) continue;
          const fornada: Fornada = {
            id: this.gerarId(),
            data: dataStr,
            produto_id: pid,
            modo: "unidade",
            qtd_telas: 0,
            unidades_por_tela: null,
            soltos: 0,
            total_unidades: totalUn,
            origem: "balcao",
            criado_em: agora,
          };
          this.fornadas.set(fornada.id, fornada);
          this.syncPd(dataStr, pid);
          acoesExecutadas.push(`+${totalUn} un em ${prod.nome}`);
        }
      }
    }

    if (acoesExecutadas.length > 0) {
      undoId = this.registrarUndo(snap, "Comando da IA");
    }

    return {
      acoesExecutadas,
      undoId,
      producao: this.carregarProducaoDia(dataStr),
    };
  }

  aplicarItensFoto(
    dataStr: string,
    itens: Array<{ produto_id: string; quantidade?: number | null }>
  ) {
    const snap = this.capturarSnapshotDia(dataStr);
    const agora = agoraIso();
    let aplicados = 0;

    for (const item of itens) {
      const pid = item.produto_id;
      if (!this.produtos.has(pid)) continue;
      const key = this.pdKey(dataStr, pid);
      if (!this.producaoDiaria.has(key)) {
        this.producaoDiaria.set(key, {
          id: this.gerarId(),
          data: dataStr,
          produto_id: pid,
          qtd_telas: 0,
          un_por_tela: null,
          qtd_soltos: 0,
          total_unidades: 0,
          pronto: false,
          updated_at: agora,
        });
      }
      if (item.quantidade && item.quantidade > 0) {
        const fornada: Fornada = {
          id: this.gerarId(),
          data: dataStr,
          produto_id: pid,
          modo: "unidade",
          qtd_telas: 0,
          unidades_por_tela: null,
          soltos: 0,
          total_unidades: item.quantidade,
          origem: "balcao",
          criado_em: agora,
        };
        this.fornadas.set(fornada.id, fornada);
        this.syncPd(dataStr, pid);
      }
      aplicados++;
    }

    const undoId = this.registrarUndo(snap, `Aplicar foto (${aplicados} itens)`);
    return {
      aplicados,
      undo_id: undoId,
      producao: this.carregarProducaoDia(dataStr),
    };
  }

  // --- Estatísticas ---

  calcularEstatisticas(mesStr: string, dataRefStr: string) {
    const { year: ano, month: mes } = validarMesIso(mesStr);
    validarDataIso(dataRefStr);
    const numDiasMes = diasNoMes(ano, mes);
    const inicioMes = `${String(ano).padStart(4, "0")}-${String(mes).padStart(2, "0")}-01`;
    const fimMes = `${String(ano).padStart(4, "0")}-${String(mes).padStart(2, "0")}-${String(numDiasMes).padStart(2, "0")}`;

    const todasPd = Array.from(this.producaoDiaria.values()).filter(
      (r) => r.total_unidades > 0
    );
    const fornadasMes = Array.from(this.fornadas.values()).filter(
      (f) => f.data >= inicioMes && f.data <= fimMes
    );

    // 1. Mapa de calor do mês
    const mapaPorData = new Map<string, [number, number]>();
    for (const r of todasPd) {
      if (r.data >= inicioMes && r.data <= fimMes) {
        const par = mapaPorData.get(r.data) || [0, 0];
        par[0] += r.total_unidades;
        par[1] += r.qtd_telas;
        mapaPorData.set(r.data, par);
      }
    }

    let picoMes = 0;
    for (const [un] of mapaPorData.values()) {
      if (un > picoMes) picoMes = un;
    }

    const primeiroWeekday = weekdayPython(inicioMes);
    const mapaCalor: Array<Record<string, unknown>> = [];
    let totalUnMes = 0;
    let totalTelasMes = 0;
    let diasComProducao = 0;

    for (let dia = 1; dia <= numDiasMes; dia++) {
      const dIso = `${String(ano).padStart(4, "0")}-${String(mes).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
      const [un, telas] = mapaPorData.get(dIso) || [0, 0];
      if (un > 0) {
        diasComProducao++;
        totalUnMes += un;
        totalTelasMes += telas;
      }
      let nivel = 0;
      if (un > 0 && picoMes > 0) {
        const ratio = un / picoMes;
        nivel = ratio <= 0.25 ? 1 : ratio <= 0.5 ? 2 : ratio <= 0.75 ? 3 : 4;
      }
      mapaCalor.push({
        data: dIso,
        dia,
        dia_semana_idx: weekdayPython(dIso),
        total_unidades: un,
        total_telas: telas,
        nivel,
      });
    }

    // 2. Volume acumulado e média por dia da semana
    const somaPorDataHist = new Map<string, number>();
    for (const r of todasPd) {
      somaPorDataHist.set(r.data, (somaPorDataHist.get(r.data) || 0) + r.total_unidades);
    }

    const somaWd = [0, 0, 0, 0, 0, 0, 0];
    const contWd = [0, 0, 0, 0, 0, 0, 0];
    for (const [dt, un] of somaPorDataHist.entries()) {
      try {
        const wd = weekdayPython(dt);
        somaWd[wd] += un;
        contWd[wd] += 1;
      } catch {
        // Ignora datas inválidas
      }
    }

    const volumePorDiaSemana = Array.from({ length: 7 }, (_, i) => ({
      dia_semana_idx: i,
      label: DIAS_SEMANA_CURTO[i],
      nome_completo: DIAS_SEMANA_PT[i],
      total_unidades: somaWd[i],
      dias_registrados: contWd[i],
      media_unidades: contWd[i] > 0 ? Math.round(somaWd[i] / contWd[i]) : 0,
    }));

    // 3. Média histórica para o dia da semana atual
    const wdRef = weekdayPython(dataRefStr);
    const prodWd = new Map<string, { produto_id: string; nome: string; soma: number; dias: number }>();
    for (const r of todasPd) {
      try {
        if (weekdayPython(r.data) !== wdRef) continue;
      } catch {
        continue;
      }
      const prod = this.produtos.get(r.produto_id);
      if (!prod) continue;
      const entry = prodWd.get(r.produto_id) || {
        produto_id: r.produto_id,
        nome: prod.nome,
        soma: 0,
        dias: 0,
      };
      entry.soma += r.total_unidades;
      entry.dias += 1;
      prodWd.set(r.produto_id, entry);
    }

    const porProdutoWd = Array.from(prodWd.values())
      .map((v) => ({
        produto_id: v.produto_id,
        nome: v.nome,
        media_unidades: Math.round(v.soma / v.dias),
        dias_base: v.dias,
      }))
      .sort((a, b) => b.media_unidades - a.media_unidades || a.nome.localeCompare(b.nome))
      .slice(0, 8);

    const mediaDiaSemanaAtual = {
      data_ref: dataRefStr,
      dia_semana: DIAS_SEMANA_PT[wdRef],
      dia_semana_idx: wdRef,
      media_total_unidades: volumePorDiaSemana[wdRef].media_unidades,
      dias_base: volumePorDiaSemana[wdRef].dias_registrados,
      por_produto: porProdutoWd,
    };

    // 4. Ranking + Frequência no mês + Tendência
    const dtFimRec = dataRefStr;
    const dtIniRec = somarDiasIso(dataRefStr, -13);
    const dtFimAnt = somarDiasIso(dataRefStr, -14);
    const dtIniAnt = somarDiasIso(dataRefStr, -27);

    const rankAcc = new Map<
      string,
      {
        produto_id: string;
        nome: string;
        categoria: string;
        total_unidades: number;
        total_telas: number;
        dias: Set<string>;
      }
    >();
    const mapaRec = new Map<string, number>();
    const mapaAnt = new Map<string, number>();

    for (const r of todasPd) {
      if (r.data >= dtIniRec && r.data <= dtFimRec) {
        mapaRec.set(r.produto_id, (mapaRec.get(r.produto_id) || 0) + r.total_unidades);
      } else if (r.data >= dtIniAnt && r.data <= dtFimAnt) {
        mapaAnt.set(r.produto_id, (mapaAnt.get(r.produto_id) || 0) + r.total_unidades);
      }

      if (r.data >= inicioMes && r.data <= fimMes) {
        const prod = this.produtos.get(r.produto_id);
        if (!prod) continue;
        const acc = rankAcc.get(r.produto_id) || {
          produto_id: r.produto_id,
          nome: prod.nome,
          categoria: prod.categoria,
          total_unidades: 0,
          total_telas: 0,
          dias: new Set<string>(),
        };
        acc.total_unidades += r.total_unidades;
        acc.total_telas += r.qtd_telas;
        acc.dias.add(r.data);
        rankAcc.set(r.produto_id, acc);
      }
    }

    const rankingProdutos = Array.from(rankAcc.values())
      .sort((a, b) => b.total_unidades - a.total_unidades || a.nome.localeCompare(b.nome))
      .map((acc) => {
        const recente = mapaRec.get(acc.produto_id) || 0;
        const anterior = mapaAnt.get(acc.produto_id) || 0;
        let tendencia = "estavel";
        let variacaoPct = 0;
        if (anterior > 0) {
          variacaoPct = Math.round(((recente - anterior) / anterior) * 100);
          tendencia =
            variacaoPct >= 10 ? "subindo" : variacaoPct <= -10 ? "caindo" : "estavel";
        }
        return {
          produto_id: acc.produto_id,
          nome: acc.nome,
          categoria: acc.categoria,
          total_unidades: acc.total_unidades,
          total_telas: acc.total_telas,
          frequencia_dias_mes: acc.dias.size,
          tendencia,
          variacao_pct: variacaoPct,
        };
      });

    // 5. Balcão vs Encomenda
    const balcaoUn = fornadasMes
      .filter((f) => (f.origem || "balcao") === "balcao")
      .reduce((acc, f) => acc + f.total_unidades, 0);
    const encomendaUn = fornadasMes
      .filter((f) => f.origem === "encomenda")
      .reduce((acc, f) => acc + f.total_unidades, 0);
    const somaOrigem = balcaoUn + encomendaUn;
    const balcaoPct = somaOrigem > 0 ? Math.round((balcaoUn / somaOrigem) * 100) : 0;
    const encomendaPct = somaOrigem > 0 ? 100 - balcaoPct : 0;

    return {
      mes: mesStr,
      mes_label: `${MESES_PT[mes]} / ${ano}`,
      primeiro_weekday: primeiroWeekday,
      resumo_mes: {
        total_unidades: totalUnMes,
        total_telas: totalTelasMes,
        dias_com_producao: diasComProducao,
        media_por_dia_ativo:
          diasComProducao > 0 ? Math.round(totalUnMes / diasComProducao) : 0,
      },
      mapa_calor: mapaCalor,
      volume_por_dia_semana: volumePorDiaSemana,
      media_dia_semana_atual: mediaDiaSemanaAtual,
      ranking_produtos: rankingProdutos,
      balcao_vs_encomenda: {
        balcao_unidades: balcaoUn,
        encomenda_unidades: encomendaUn,
        balcao_pct: balcaoPct,
        encomenda_pct: encomendaPct,
      },
    };
  }

  // --- Encomendas & Empresas Fixas ---

  private serAvulsa(row: EncomendaAvulsaRow, dataRef: string): EncomendaUnificada {
    const concluida = Boolean(row.concluida);
    const pronta = concluida ? true : Boolean(row.pronta);
    const { urgencia, atrasada, minutosRestantes } = classificarUrgenciaEntrega(
      row.data,
      row.horario,
      concluida,
      pronta,
      dataRef
    );
    return {
      tipo: "avulsa",
      id: row.id,
      chave: `avulsa-${row.id}`,
      nome: row.nome,
      endereco: row.endereco,
      telefone: row.telefone,
      data: row.data,
      horario: row.horario,
      itens: row.itens,
      total_unidades: row.itens.reduce((acc, i) => acc + (i.quantidade || 0), 0),
      valor_total: Number(row.valor_total || 0),
      valor_entrada: Number(row.valor_entrada || 0),
      status_pagamento: row.status_pagamento,
      prioridade: row.prioridade,
      urgencia,
      minutos_restantes: minutosRestantes,
      observacoes: row.observacoes,
      pronta,
      concluida,
      atrasada,
      eh_hoje: row.data === dataRef,
      atualizado_em: row.atualizado_em,
    };
  }

  private serEmp(row: EmpresaRecorrenteRow) {
    return {
      id: row.id,
      nome: row.nome,
      produto_id: row.produto_id,
      produto_nome: row.produto_nome,
      horario_padrao: row.horario_padrao,
      prioridade: row.prioridade,
      observacoes: row.observacoes,
      ativo: row.ativo,
    };
  }

  listarEncomendasUnificadas(dataRef: string, apenasData?: string): EncomendaUnificada[] {
    const avRows = Array.from(this.encomendasAvulsas.values()).filter((r) =>
      apenasData ? r.data === apenasData : true
    );

    const limP = somarDiasIso(dataRef, -3);
    const limF = somarDiasIso(dataRef, 31);

    const unificadas: EncomendaUnificada[] = avRows.map((r) => this.serAvulsa(r, dataRef));

    for (const c of this.cronogramas.values()) {
      const emp = this.empresas.get(c.empresa_id);
      if (!emp || !emp.ativo) continue;
      if (c.sem_entrega || !c.quantidade || c.quantidade <= 0) continue;
      if (apenasData) {
        if (c.data !== apenasData) continue;
      } else {
        if (c.data < limP || c.data > limF) continue;
      }

      const concluida = Boolean(c.concluida);
      const pronta = concluida ? true : Boolean(c.pronta);
      const { urgencia, atrasada, minutosRestantes } = classificarUrgenciaEntrega(
        c.data,
        emp.horario_padrao,
        concluida,
        pronta,
        dataRef
      );

      unificadas.push({
        tipo: "recorrente",
        id: c.id,
        empresa_id: c.empresa_id,
        chave: `rec-${c.empresa_id}-${c.data}`,
        nome: emp.nome,
        endereco: "",
        telefone: "",
        data: c.data,
        horario: emp.horario_padrao,
        itens: [
          {
            produto_id: emp.produto_id,
            nome: emp.produto_nome,
            quantidade: c.quantidade,
          },
        ],
        total_unidades: c.quantidade,
        valor_total: 0,
        valor_entrada: 0,
        status_pagamento: "pago",
        prioridade: emp.prioridade,
        urgencia,
        minutos_restantes: minutosRestantes,
        observacoes: emp.observacoes,
        pronta,
        concluida,
        atrasada,
        eh_hoje: c.data === dataRef,
        atualizado_em: c.updated_at,
      });
    }

    unificadas.sort(compararOrdemEntrega);
    return unificadas;
  }

  criarEncomendaAvulsa(dados: Omit<EncomendaAvulsaRow, "id" | "pronta" | "criado_em" | "atualizado_em">) {
    const agora = agoraIso();
    const row: EncomendaAvulsaRow = {
      ...dados,
      id: this.gerarId(),
      pronta: Boolean(dados.concluida),
      criado_em: agora,
      atualizado_em: agora,
    };
    this.encomendasAvulsas.set(row.id, row);
    return this.serAvulsa(row, hojeIso());
  }

  atualizarEncomendaAvulsa(
    encomendaId: number,
    dados: Omit<EncomendaAvulsaRow, "id" | "pronta" | "criado_em" | "atualizado_em">
  ) {
    const atual = this.encomendasAvulsas.get(encomendaId);
    if (!atual) {
      throw new HttpError(404, "Encomenda não encontrada.");
    }
    atual.nome = dados.nome;
    atual.endereco = dados.endereco;
    atual.telefone = dados.telefone;
    atual.data = dados.data;
    atual.horario = dados.horario;
    atual.itens = dados.itens;
    atual.valor_total = dados.valor_total;
    atual.valor_entrada = dados.valor_entrada;
    atual.status_pagamento = dados.status_pagamento;
    atual.prioridade = dados.prioridade;
    atual.observacoes = dados.observacoes;
    atual.concluida = dados.concluida;
    atual.atualizado_em = agoraIso();
    return this.serAvulsa(atual, hojeIso());
  }

  patchEncomendaAvulsa(
    encomendaId: number,
    patch: {
      pronta?: boolean;
      concluida?: boolean;
      status_pagamento?: "pago" | "entrada_paga" | "pagar_na_retirada";
      prioridade?: "alta" | "normal" | "baixa";
    }
  ) {
    const atual = this.encomendasAvulsas.get(encomendaId);
    if (!atual) {
      throw new HttpError(404, "Encomenda não encontrada.");
    }
    if (patch.concluida !== undefined) {
      atual.concluida = patch.concluida;
    }
    if (patch.pronta !== undefined) {
      atual.pronta = patch.pronta;
    } else if (patch.concluida === true) {
      atual.pronta = true;
    }
    if (patch.status_pagamento !== undefined) {
      atual.status_pagamento = patch.status_pagamento;
    }
    if (patch.prioridade !== undefined) {
      atual.prioridade = patch.prioridade;
    }
    atual.atualizado_em = agoraIso();
    return this.serAvulsa(atual, hojeIso());
  }

  excluirEncomendaAvulsa(encomendaId: number): void {
    if (!this.encomendasAvulsas.has(encomendaId)) {
      throw new HttpError(404, "Encomenda não encontrada.");
    }
    this.encomendasAvulsas.delete(encomendaId);
  }

  listarEmpresas() {
    return Array.from(this.empresas.values())
      .sort((a, b) => {
        if (a.ativo !== b.ativo) return a.ativo ? -1 : 1;
        return a.nome.toLowerCase().localeCompare(b.nome.toLowerCase());
      })
      .map((e) => this.serEmp(e));
  }

  criarEmpresa(dados: Omit<EmpresaRecorrenteRow, "id" | "criado_em" | "atualizado_em">) {
    const agora = agoraIso();
    const row: EmpresaRecorrenteRow = {
      ...dados,
      id: this.gerarId(),
      criado_em: agora,
      atualizado_em: agora,
    };
    this.empresas.set(row.id, row);
    return this.serEmp(row);
  }

  atualizarEmpresa(
    empresaId: number,
    dados: Omit<EmpresaRecorrenteRow, "id" | "criado_em" | "atualizado_em">
  ) {
    const atual = this.empresas.get(empresaId);
    if (!atual) {
      throw new HttpError(404, "Empresa não encontrada.");
    }
    atual.nome = dados.nome;
    atual.produto_id = dados.produto_id;
    atual.produto_nome = dados.produto_nome;
    atual.horario_padrao = dados.horario_padrao;
    atual.prioridade = dados.prioridade;
    atual.observacoes = dados.observacoes;
    atual.ativo = dados.ativo;
    atual.atualizado_em = agoraIso();
    return this.serEmp(atual);
  }

  excluirEmpresa(empresaId: number): void {
    if (!this.empresas.has(empresaId)) {
      throw new HttpError(404, "Empresa não encontrada.");
    }
    this.empresas.delete(empresaId);
    for (const [k, c] of this.cronogramas.entries()) {
      if (c.empresa_id === empresaId) this.cronogramas.delete(k);
    }
  }

  obterGradeEmpresa(empresaId: number, mesStr: string) {
    const { year: ano, month: mesNum } = validarMesIso(mesStr);
    const emp = this.empresas.get(empresaId);
    if (!emp) {
      throw new HttpError(404, "Empresa não encontrada.");
    }
    const numDias = diasNoMes(ano, mesNum);
    const dias: Array<Record<string, unknown>> = [];

    for (let dia = 1; dia <= numDias; dia++) {
      const dIso = `${String(ano).padStart(4, "0")}-${String(mesNum).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
      const reg = this.cronogramas.get(this.cronKey(empresaId, dIso));
      dias.push({
        dia,
        data: dIso,
        dia_semana: DIAS_SEMANA_CURTO[weekdayPython(dIso)],
        quantidade: reg ? reg.quantidade : null,
        sem_entrega: reg ? reg.sem_entrega : false,
        pronta: reg ? reg.pronta : false,
        concluida: reg ? reg.concluida : false,
      });
    }

    return {
      empresa: this.serEmp(emp),
      mes: mesStr,
      mes_label: `${MESES_PT[mesNum]} / ${ano}`,
      dias,
    };
  }

  salvarDiaGrade(
    empresaId: number,
    dataStr: string,
    payload: {
      quantidade?: number | null;
      sem_entrega?: boolean;
      limpar?: boolean;
      pronta?: boolean | null;
      concluida?: boolean | null;
    }
  ): void {
    if (!this.empresas.has(empresaId)) {
      throw new HttpError(404, "Empresa não encontrada.");
    }
    const key = this.cronKey(empresaId, dataStr);
    if (payload.limpar) {
      this.cronogramas.delete(key);
      return;
    }

    const atual = this.cronogramas.get(key);
    let qtd: number | null;
    let semEnt: boolean;
    let conc: boolean;
    let pronta: boolean;

    if (
      (payload.concluida !== undefined && payload.concluida !== null ||
        payload.pronta !== undefined && payload.pronta !== null) &&
      (payload.quantidade === undefined || payload.quantidade === null) &&
      !payload.sem_entrega &&
      atual
    ) {
      qtd = atual.quantidade;
      semEnt = atual.sem_entrega;
      conc =
        payload.concluida !== undefined && payload.concluida !== null
          ? payload.concluida
          : atual.concluida;
      pronta =
        payload.pronta !== undefined && payload.pronta !== null
          ? payload.pronta
          : conc
            ? true
            : atual.pronta;
    } else {
      semEnt = Boolean(payload.sem_entrega);
      qtd = semEnt ? null : (payload.quantidade ?? null);
      if (!semEnt && (qtd === null || qtd <= 0)) {
        throw new HttpError(400, "Informe a quantidade ou marque como NÃO.");
      }
      conc =
        payload.concluida !== undefined && payload.concluida !== null
          ? payload.concluida
          : atual
            ? atual.concluida
            : false;
      pronta =
        payload.pronta !== undefined && payload.pronta !== null
          ? payload.pronta
          : conc
            ? true
            : atual
              ? atual.pronta
              : false;
    }

    this.cronogramas.set(key, {
      id: atual ? atual.id : this.gerarId(),
      empresa_id: empresaId,
      data: dataStr,
      quantidade: qtd,
      sem_entrega: semEnt,
      pronta,
      concluida: conc,
      updated_at: agoraIso(),
    });
  }

  salvarLoteGrade(
    empresaId: number,
    mesStr: string,
    dias: Array<{ dia: number; quantidade?: number | null; sem_entrega?: boolean }>
  ): number {
    const { year: ano, month: mesNum } = validarMesIso(mesStr);
    if (!this.empresas.has(empresaId)) {
      throw new HttpError(404, "Empresa não encontrada.");
    }
    const numDias = diasNoMes(ano, mesNum);
    const agora = agoraIso();
    let aplicados = 0;

    for (const it of dias) {
      if (it.dia < 1 || it.dia > numDias) continue;
      const dIso = `${String(ano).padStart(4, "0")}-${String(mesNum).padStart(2, "0")}-${String(it.dia).padStart(2, "0")}`;
      const semEnt = Boolean(it.sem_entrega);
      const qtd = semEnt ? null : (it.quantidade ?? null);
      if (!semEnt && (qtd === null || qtd <= 0)) continue;

      const key = this.cronKey(empresaId, dIso);
      const atual = this.cronogramas.get(key);
      this.cronogramas.set(key, {
        id: atual ? atual.id : this.gerarId(),
        empresa_id: empresaId,
        data: dIso,
        quantidade: qtd,
        sem_entrega: semEnt,
        pronta: atual ? atual.pronta : false,
        concluida: atual ? atual.concluida : false,
        updated_at: agora,
      });
      aplicados++;
    }
    return aplicados;
  }

  // --- Config IA & Config Sistema ---

  carregarConfigIA(): ConfigIA {
    return { ...this.configIA };
  }

  salvarConfigIA(nome: string, papel: string, personalidade: string): ConfigIA {
    this.configIA = {
      ...this.configIA,
      nome,
      papel,
      personalidade,
      atualizado_em: agoraIso(),
    };
    return this.carregarConfigIA();
  }

  atualizarFotoIA(novaUrl: string | null): { config: ConfigIA; antiga: string | null } {
    const antiga = this.configIA.foto_url;
    this.configIA.foto_url = novaUrl;
    this.configIA.atualizado_em = agoraIso();
    return { config: this.carregarConfigIA(), antiga };
  }

  carregarConfigSistema() {
    return {
      horarios_alarme: [...this.configSistema.horarios_alarme],
      alarme_ativo: this.configSistema.alarme_ativo,
      alarme_som: this.configSistema.alarme_som,
      aviso_antecedencia_min: this.configSistema.aviso_antecedencia_min,
      pin_padrao: this.configSistema.pin_patroa === SISTEMA_CONFIG_PADRAO.pin_patroa,
    };
  }

  salvarConfigSistema(
    horarios: string[],
    alarmeAtivo: boolean,
    alarmeSom: boolean,
    antecedencia: number
  ) {
    this.configSistema.horarios_alarme = horarios;
    this.configSistema.alarme_ativo = alarmeAtivo;
    this.configSistema.alarme_som = alarmeSom;
    this.configSistema.aviso_antecedencia_min = antecedencia;
    this.configSistema.atualizado_em = agoraIso();
    return this.carregarConfigSistema();
  }

  obterPinPatroa(): string {
    return this.configSistema.pin_patroa;
  }

  salvarPinPatroa(pinNovo: string): void {
    this.configSistema.pin_patroa = pinNovo;
    this.configSistema.atualizado_em = agoraIso();
  }
}

export const store = new PadariaMemoryStore();
