(() => {
  "use strict";

  const DIAS_SEMANA = [
    "Domingo",
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
  ];

  const SVG_TRASH = `<svg class="btn-icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>`;
  const SVG_IMG_EMPTY = `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg>`;

  // Estado Global
  const state = {
    perfil: localStorage.getItem("padaria_perfil") === "producao" ? "producao" : "patroa",
    tab: "producao",
    resumoView: "dia", // "dia" | "estatisticas"
    encView: "agenda", // "agenda" | "empresas"
    encFiltro: "ativas",
    iaView: "chat",    // "chat" | "config"
    dataSelecionada: hojeLocalISO(),
    mesEstatisticas: hojeLocalISO().slice(0, 7),
    mesGradeEmpresa: hojeLocalISO().slice(0, 7),
    catalogo: [],
    categorias: [],
    producao: null,
    encomendasDia: null,
    agendaEncomendas: null,
    empresas: [],
    empresaSelecionadaId: null,
    gradeEmpresaAtual: null,
    resumo: null,
    estatisticas: null,
    sistemaConfig: {
      horarios_alarme: ["09:00"],
      alarme_ativo: true,
      alarme_som: true,
      aviso_antecedencia_min: 30,
      pin_padrao: true,
    },
    horariosEditando: ["09:00"],
    conferenciaDados: null,
    alarmesDisparadosHoje: new Set(),
    alertasEntregaAvisados: new Set(),
    sonecaAlarmeAte: null,

    // Filtros
    buscaCatalogo: "",
    catCatalogo: "",
    incluirInativos: false,
    buscaSeletor: "",
    catSeletor: "",

    // Modal Fornada
    itemModalAtual: null,
    modoFornada: "tela",
    editandoFornadaId: null,
    confirmarZerarArmado: false,

    // Modal Produto
    prodModoPadrao: "unidade",
    confirmarExcluirProdArmado: false,
    prodFotoArquivoPendente: null,
    prodFotoPreviewObjectUrl: null,
    prodRemoverFotoPendente: false,

    // Modal Encomenda / Empresa / Dia Grade
    encPrioridade: "normal",
    encStatusPagamento: "pagar_na_retirada",
    confirmarExcluirEncArmado: false,
    empPrioridade: "alta",
    confirmarExcluirEmpArmado: false,
    diaGradeEditando: null,

    // IA
    iaHistorico: [],
    iaEnviando: false,
    iaFotoArquivoPendente: null,
    iaFotoPreviewObjectUrl: null,
    iaRemoverFotoPendente: false,
    iaConfig: {
      nome: "Bruna",
      papel: "Dona da Panificadora São Pedro",
      personalidade: "",
      foto_url: null,
    },
    itensFotoLidos: [],
  };

  let toastTimer = null;
  let toastUndoId = null;

  // -------------------------------------------------------------------------
  // Utilitários de Data e API
  // -------------------------------------------------------------------------

  function hojeLocalISO() {
    const agora = new Date();
    const ano = agora.getFullYear();
    const mes = String(agora.getMonth() + 1).padStart(2, "0");
    const dia = String(agora.getDate()).padStart(2, "0");
    return `${ano}-${mes}-${dia}`;
  }

  function somarDiasISO(dataISO, delta) {
    const [ano, mes, dia] = dataISO.split("-").map(Number);
    const d = new Date(ano, mes - 1, dia + delta);
    const a = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    return `${a}-${m}-${dd}`;
  }

  function somarMesesISO(mesISO, delta) {
    const [ano, mes] = mesISO.split("-").map(Number);
    const d = new Date(ano, mes - 1 + delta, 1);
    const a = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    return `${a}-${m}`;
  }

  function formatarDataCabecalho(dataISO) {
    const [ano, mes, dia] = dataISO.split("-").map(Number);
    const d = new Date(ano, mes - 1, dia);
    const diaSemana = DIAS_SEMANA[d.getDay()];
    const br = `${String(dia).padStart(2, "0")}/${String(mes).padStart(2, "0")}/${ano}`;
    if (dataISO === hojeLocalISO()) {
      return `Hoje • ${br}`;
    }
    return `${diaSemana.split("-")[0]} • ${br}`;
  }

  function formatarHora(isoStr) {
    if (!isoStr || !isoStr.includes("T")) return "";
    return isoStr.split("T")[1].slice(0, 5);
  }

  function normalizarTexto(txt) {
    return (txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function apiFetch(url, options = {}) {
    const isForm = options.body instanceof FormData;
    const headers = isForm
      ? { ...(options.headers || {}) }
      : { "Content-Type": "application/json", ...(options.headers || {}) };

    const resp = await fetch(url, { ...options, headers });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.detail || "Erro ao comunicar com o servidor.");
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function showToast(msg, tipo = "", undoId = null) {
    const el = document.getElementById("toast");
    const msgEl = document.getElementById("toast-msg");
    const undoBtn = document.getElementById("toast-undo-btn");

    msgEl.textContent = msg;
    toastUndoId = undoId;
    undoBtn.classList.toggle("hidden", !undoId);
    el.className = "toast" + (tipo ? ` toast-${tipo}` : "");

    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.classList.add("hidden");
      toastUndoId = null;
    }, undoId ? 6500 : 2800);
  }

  async function executarUndo(undoId) {
    if (!undoId) return;
    try {
      const resp = await apiFetch(`/api/undo/${encodeURIComponent(undoId)}`, { method: "POST" });
      if (resp.data === state.dataSelecionada) {
        state.producao = resp.producao;
        renderProducao();
      }
      if (state.tab === "resumo") {
        await recarregarResumoOuEstatisticas();
      }
      showToast("Ação desfeita com sucesso!", "success");
      return true;
    } catch (err) {
      showToast(err.message, "error");
      return false;
    }
  }

  // -------------------------------------------------------------------------
  // Perfis de Acesso (Produção vs Patroa) & Alarme de Conferência
  // -------------------------------------------------------------------------

  function ehPatroa() {
    return state.perfil === "patroa";
  }

  function aplicarPerfilNaInterface() {
    const prodMode = !ehPatroa();
    document.body.classList.toggle("perfil-producao", prodMode);

    const pill = document.getElementById("btn-perfil-atual");
    const lbl = document.getElementById("label-perfil-atual");
    pill.classList.toggle("perfil-patroa", !prodMode);
    pill.classList.toggle("perfil-producao", prodMode);
    lbl.textContent = prodMode ? "Produção" : "Patroa";

    if (prodMode && (state.tab === "catalogo" || state.tab === "ia")) {
      mudarAba("producao");
    }
    if (prodMode && state.tab === "resumo" && state.resumoView === "estatisticas") {
      mudarSubtabResumo("dia");
    }
    if (prodMode && state.tab === "encomendas" && state.encView === "empresas") {
      mudarSubtabEncomendas("agenda");
    }
  }

  function definirPerfil(novoPerfil) {
    state.perfil = novoPerfil === "producao" ? "producao" : "patroa";
    localStorage.setItem("padaria_perfil", state.perfil);
    aplicarPerfilNaInterface();
    recarregarAbaAtual();
  }

  function abrirModalPerfil() {
    const btnProd = document.getElementById("btn-escolher-perfil-producao");
    const btnPat = document.getElementById("btn-escolher-perfil-patroa");
    const formPin = document.getElementById("form-pin-patroa");
    const formAlt = document.getElementById("form-alterar-pin");
    const dicaPin = document.getElementById("dica-pin-padrao");

    btnProd.classList.toggle("ativo", !ehPatroa());
    btnPat.classList.toggle("ativo", ehPatroa());
    formPin.classList.add("hidden");
    formAlt.classList.toggle("hidden", !ehPatroa());
    dicaPin.classList.toggle("hidden", !state.sistemaConfig.pin_padrao);
    document.getElementById("input-pin-patroa").value = "";
    document.getElementById("input-pin-atual").value = "";
    document.getElementById("input-pin-novo").value = "";
    abrirModal("modal-perfil");
  }

  async function carregarConfigSistema() {
    try {
      state.sistemaConfig = await apiFetch("/api/sistema/config");
      atualizarBarraAlarme();
    } catch (_) {
      // mantém padrão local
    }
  }

  function atualizarBarraAlarme() {
    const lbl = document.getElementById("label-alarme-status");
    if (!lbl) return;
    const cfg = state.sistemaConfig;
    if (!cfg.alarme_ativo || !cfg.horarios_alarme?.length) {
      lbl.textContent = "Conferência • Alarme desativado";
    } else {
      lbl.textContent = `Conferência • ${cfg.horarios_alarme.join(", ")}`;
    }
  }

  function tocarSomAlarme() {
    if (!state.sistemaConfig.alarme_som) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const notas = [880, 1174.66, 880, 1174.66];
      notas.forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        const inicio = ctx.currentTime + i * 0.22;
        gain.gain.setValueAtTime(0.001, inicio);
        gain.gain.exponentialRampToValueAtTime(0.22, inicio + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.001, inicio + 0.2);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(inicio);
        osc.stop(inicio + 0.21);
      });
    } catch (_) {
      // navegador pode exigir interação prévia para áudio
    }
    if (navigator.vibrate) {
      navigator.vibrate([220, 110, 220, 110, 360]);
    }
  }

  function renderHorariosAlarmeModal() {
    const el = document.getElementById("lista-horarios-alarme");
    if (!state.horariosEditando.length) {
      el.innerHTML = `<span class="stat-card-hint">Nenhum horário adicionado.</span>`;
      return;
    }
    el.innerHTML = state.horariosEditando
      .map(
        (h) => `
          <span class="horario-chip">
            ${escapeHtml(h)}
            <button type="button" data-rem-horario="${escapeHtml(h)}" aria-label="Remover ${escapeHtml(h)}">✕</button>
          </span>
        `
      )
      .join("");
  }

  async function abrirModalConfigAlarme() {
    await carregarConfigSistema();
    state.horariosEditando = [...(state.sistemaConfig.horarios_alarme || ["09:00"])];
    document.getElementById("cfg-alarme-ativo").checked = Boolean(state.sistemaConfig.alarme_ativo);
    document.getElementById("cfg-alarme-som").checked = Boolean(state.sistemaConfig.alarme_som);
    document.getElementById("cfg-alarme-antecedencia").value = String(state.sistemaConfig.aviso_antecedencia_min || 30);
    renderHorariosAlarmeModal();
    abrirModal("modal-config-alarme");
  }

  async function abrirModalConferencia(motivo = "") {
    const dataAlvo = state.dataSelecionada;
    try {
      state.conferenciaDados = await apiFetch(`/api/conferencia/${dataAlvo}`);
      document.getElementById("titulo-conferencia").textContent =
        motivo ? `Hora da Conferência (${motivo})` : "Conferência do Dia";
      renderModalConferencia();
      abrirModal("modal-conferencia");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function renderModalConferencia() {
    const c = state.conferenciaDados;
    const body = document.getElementById("conferencia-body");
    if (!c) return;

    const sub = document.getElementById("subtitulo-conferencia");
    sub.textContent =
      `Encomendas prontas: ${c.totais.encomendas_prontas}/${c.totais.encomendas_total} • Lista pronta: ${c.totais.producao_prontos}/${c.totais.producao_total}`;

    let html = `<div class="conf-sec-title conf-urgente">1. Encomendas (por horário de retirada)</div>`;
    if (!c.encomendas.length) {
      html += `<div class="ordenacao-hint">Nenhuma encomenda pendente para esta data.</div>`;
    } else {
      html += c.encomendas
        .map((enc) => {
          const pronta = enc.pronta || enc.concluida;
          const resumoItens = enc.itens.map((i) => `${i.quantidade}× ${i.nome}`).join(", ");
          const hora = enc.horario || "Sem horário";
          const attrs =
            enc.tipo === "avulsa"
              ? `data-conf-enc-avulsa="${enc.id}" data-pronta="${pronta ? "0" : "1"}"`
              : `data-conf-enc-rec="${enc.empresa_id}" data-rec-data="${enc.data}" data-pronta="${pronta ? "0" : "1"}"`;
          return `
            <button type="button" class="conf-row ${pronta ? "conf-pronto" : "conf-enc-pendente"}" ${attrs}>
              <div class="prod-info">
                <p class="prod-nome">${escapeHtml(hora)} — ${escapeHtml(enc.nome)}</p>
                <div class="qty-sub">${escapeHtml(resumoItens)}</div>
              </div>
              <span class="check-circle" aria-hidden="true">✓</span>
            </button>
          `;
        })
        .join("");
    }

    html += `<div class="conf-sec-title">2. Lista de Produção do Dia</div>`;
    if (!c.producao.length) {
      html += `<div class="ordenacao-hint">Nenhum produto selecionado na lista de hoje.</div>`;
    } else {
      html += c.producao
        .map((it) => {
          const pronto = Boolean(it.pronto);
          const qtdTxt = it.total_unidades > 0 ? `${it.total_unidades} un lançadas` : "0 un lançadas";
          return `
            <button type="button" class="conf-row ${pronto ? "conf-pronto" : ""}" data-conf-prod="${escapeHtml(it.produto.id)}" data-pronto="${pronto ? "0" : "1"}">
              <div class="prod-info">
                <p class="prod-nome">${escapeHtml(it.produto.nome)}</p>
                <div class="qty-sub">${escapeHtml(qtdTxt)}</div>
              </div>
              <span class="check-circle" aria-hidden="true">✓</span>
            </button>
          `;
        })
        .join("");
    }

    body.innerHTML = html;
  }

  function atualizarAlertaPreventivoEntregas() {
    const banner = document.getElementById("banner-alerta-entrega");
    const titulo = document.getElementById("alerta-entrega-titulo");
    const detalhe = document.getElementById("alerta-entrega-detalhe");
    const encs = state.encomendasDia?.encomendas || [];
    const antMin = state.sistemaConfig.aviso_antecedencia_min || 30;

    const critica = encs.find(
      (e) =>
        !e.concluida &&
        !e.pronta &&
        (e.atrasada || (e.minutos_restantes !== null && e.minutos_restantes <= antMin))
    );

    if (!critica) {
      banner.classList.add("hidden");
      return;
    }

    banner.classList.remove("hidden");
    const itensTxt = critica.itens.map((i) => `${i.quantidade}× ${i.nome}`).join(", ");
    if (critica.atrasada) {
      titulo.textContent = `ATRASADA • ${critica.nome} (${critica.horario || formatarDataCurtaBR(critica.data)})`;
    } else {
      titulo.textContent = `Entrega em ${Math.max(0, critica.minutos_restantes)} min • ${critica.nome} (${critica.horario})`;
    }
    detalhe.textContent = itensTxt;

    const chaveAviso = `${critica.chave}-${hojeLocalISO()}`;
    if (!state.alertasEntregaAvisados.has(chaveAviso)) {
      state.alertasEntregaAvisados.add(chaveAviso);
      tocarSomAlarme();
    }
  }

  function verificarAlarmeRelogio() {
    const cfg = state.sistemaConfig;
    if (!cfg.alarme_ativo) return;

    const agora = new Date();
    const hhmm = `${String(agora.getHours()).padStart(2, "0")}:${String(agora.getMinutes()).padStart(2, "0")}`;
    const hoje = hojeLocalISO();

    // Verifica soneca de 10 min
    if (state.sonecaAlarmeAte && Date.now() >= state.sonecaAlarmeAte) {
      state.sonecaAlarmeAte = null;
      tocarSomAlarme();
      abrirModalConferencia(`Soneca ${hhmm}`);
      return;
    }

    if ((cfg.horarios_alarme || []).includes(hhmm)) {
      const chave = `${hoje}-${hhmm}`;
      if (!state.alarmesDisparadosHoje.has(chave)) {
        state.alarmesDisparadosHoje.add(chave);
        tocarSomAlarme();
        abrirModalConferencia(hhmm);
      }
    }

    // Revalida entregas de hoje periodicamente para alerta preventivo
    if (state.dataSelecionada === hoje) {
      apiFetch(`/api/encomendas/dia/${hoje}`)
        .then((dados) => {
          state.encomendasDia = dados;
          renderBannerEncomendasDia();
          atualizarBadgeEncomendasNav();
          atualizarAlertaPreventivoEntregas();
        })
        .catch(() => {});
    }
  }

  // -------------------------------------------------------------------------
  // Carregamento de Dados
  // -------------------------------------------------------------------------

  async function carregarCatalogo() {
    const data = await apiFetch("/api/produtos?incluir_inativos=true");
    state.catalogo = data.produtos || [];
    state.categorias = data.categorias || [];
    atualizarDatalistCategorias();
  }

  async function carregarProducao() {
    const [prod, encDia] = await Promise.all([
      apiFetch(`/api/producao/${state.dataSelecionada}`),
      apiFetch(`/api/encomendas/dia/${state.dataSelecionada}`),
    ]);
    state.producao = prod;
    state.encomendasDia = encDia;
    renderProducao();
    renderBannerEncomendasDia();
    atualizarBadgeEncomendasNav();
    atualizarAlertaPreventivoEntregas();
    if (!document.getElementById("modal-seletor").classList.contains("hidden")) {
      renderSeletor();
    }
  }

  async function carregarAgendaEncomendas() {
    state.agendaEncomendas = await apiFetch(
      `/api/encomendas/agenda?data_ref=${encodeURIComponent(state.dataSelecionada)}&filtro=${encodeURIComponent(state.encFiltro)}`
    );
    renderAgendaEncomendas();
    atualizarBadgeEncomendasNav();
  }

  async function carregarEmpresas() {
    const resp = await apiFetch("/api/empresas");
    state.empresas = resp.empresas || [];
    renderListaEmpresas();
    if (state.empresaSelecionadaId) {
      const existe = state.empresas.some((e) => e.id === state.empresaSelecionadaId);
      if (existe) {
        await carregarGradeEmpresa(state.empresaSelecionadaId);
      } else {
        state.empresaSelecionadaId = null;
        document.getElementById("painel-grade-empresa").classList.add("hidden");
      }
    }
  }

  async function carregarGradeEmpresa(empresaId) {
    state.empresaSelecionadaId = empresaId;
    state.gradeEmpresaAtual = await apiFetch(
      `/api/empresas/${empresaId}/grade?mes=${encodeURIComponent(state.mesGradeEmpresa)}`
    );
    renderGradeEmpresa();
  }

  async function carregarResumo() {
    state.resumo = await apiFetch(`/api/resumo/${state.dataSelecionada}`);
    renderResumo();
  }

  async function carregarEstatisticas() {
    state.estatisticas = await apiFetch(
      `/api/estatisticas?mes=${encodeURIComponent(state.mesEstatisticas)}&data_ref=${encodeURIComponent(state.dataSelecionada)}`
    );
    renderEstatisticas();
  }

  async function recarregarResumoOuEstatisticas() {
    if (state.resumoView === "estatisticas") {
      await carregarEstatisticas();
    } else {
      await carregarResumo();
    }
  }

  function atualizarPreviewFotoIA(url, nome = "Bruna") {
    const img = document.getElementById("ia-cfg-foto-preview");
    const placeholder = document.getElementById("ia-cfg-foto-placeholder");
    const btnRemover = document.getElementById("btn-remover-foto-ia");
    const inicial = (nome || "B").trim().charAt(0).toUpperCase() || "B";
    placeholder.textContent = inicial;

    if (url) {
      img.src = url;
      img.classList.remove("hidden");
      placeholder.classList.add("hidden");
      btnRemover.classList.remove("hidden");
    } else {
      img.removeAttribute("src");
      img.classList.add("hidden");
      placeholder.classList.remove("hidden");
      btnRemover.classList.add("hidden");
    }
  }

  function limparFotoPendenteIA() {
    if (state.iaFotoPreviewObjectUrl) {
      URL.revokeObjectURL(state.iaFotoPreviewObjectUrl);
      state.iaFotoPreviewObjectUrl = null;
    }
    state.iaFotoArquivoPendente = null;
    state.iaRemoverFotoPendente = false;
    const inp = document.getElementById("ia-foto-perfil-input");
    if (inp) inp.value = "";
  }

  function aplicarConfigIANaInterface(cfg) {
    if (!cfg) return;
    state.iaConfig = cfg;
    const nome = cfg.nome || "Bruna";
    const papel = cfg.papel || "Dona da Panificadora São Pedro";
    const inicial = nome.trim().charAt(0).toUpperCase() || "B";

    document.getElementById("nav-ia-label").textContent = nome;
    document.getElementById("ia-status-titulo").textContent = nome;

    const avImg = document.getElementById("wa-avatar-img");
    const avFall = document.getElementById("wa-avatar-fallback");
    avFall.textContent = inicial;
    if (cfg.foto_url) {
      avImg.src = cfg.foto_url;
      avImg.alt = `Foto de ${nome}`;
      avImg.classList.remove("hidden");
      avFall.classList.add("hidden");
    } else {
      avImg.removeAttribute("src");
      avImg.classList.add("hidden");
      avFall.classList.remove("hidden");
    }

    const saudacao = document.getElementById("ia-saudacao-texto");
    if (saudacao) {
      saudacao.innerHTML = papel
        ? `Oi! Eu sou a <strong>${escapeHtml(nome)}</strong>, ${escapeHtml(papel)}. Me chama pra cálculos, lançamentos ou manda foto da folha!`
        : `Oi! Eu sou <strong>${escapeHtml(nome)}</strong>. Como posso te ajudar hoje?`;
    }

    document.getElementById("ia-cfg-nome").value = nome;
    document.getElementById("ia-cfg-papel").value = papel;
    document.getElementById("ia-cfg-personalidade").value = cfg.personalidade || "";
    atualizarPreviewFotoIA(cfg.foto_url || null, nome);
  }

  async function carregarConfigIA() {
    try {
      const cfg = await apiFetch("/api/ia/config");
      aplicarConfigIANaInterface(cfg);
    } catch (_) {
      // mantém estado local se falhar
    }
  }

  async function carregarStatusIA() {
    const dot = document.getElementById("ia-status-dot");
    const sub = document.getElementById("ia-status-sub");
    try {
      const st = await apiFetch("/api/ia/status");
      if (st.config) {
        aplicarConfigIANaInterface(st.config);
      }
      dot.className = "wa-online-dot " + (st.conectado ? "" : "offline");
      sub.classList.remove("typing");
      sub.textContent = st.conectado ? "online" : "offline (configure .env)";
    } catch (_) {
      dot.className = "wa-online-dot offline";
      sub.textContent = "sem conexão";
    }
  }

  async function abrirModalConfigIA() {
    limparFotoPendenteIA();
    await carregarConfigIA();
    abrirModal("modal-ia-config");
  }

  async function salvarConfigIA(event) {
    event.preventDefault();
    const nome = document.getElementById("ia-cfg-nome").value.trim();
    const papel = document.getElementById("ia-cfg-papel").value.trim();
    const personalidade = document.getElementById("ia-cfg-personalidade").value.trim();

    if (!nome) {
      showToast("Informe o nome da atendente.", "error");
      return;
    }

    try {
      let cfg = await apiFetch("/api/ia/config", {
        method: "PUT",
        body: JSON.stringify({ nome, papel, personalidade }),
      });

      if (state.iaFotoArquivoPendente) {
        const fd = new FormData();
        fd.append("file", state.iaFotoArquivoPendente);
        cfg = await apiFetch("/api/ia/config/foto", { method: "POST", body: fd });
      } else if (state.iaRemoverFotoPendente) {
        cfg = await apiFetch("/api/ia/config/foto", { method: "DELETE" });
      }

      limparFotoPendenteIA();
      aplicarConfigIANaInterface(cfg);
      state.iaHistorico = [];
      fecharModal("modal-ia-config");
      showToast(`Perfil de ${cfg.nome} atualizado!`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function restaurarConfigIAPadrao() {
    try {
      const cfg = await apiFetch("/api/ia/config/restaurar", { method: "POST" });
      limparFotoPendenteIA();
      aplicarConfigIANaInterface(cfg);
      state.iaHistorico = [];
      showToast("Personalidade padrão restaurada!", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function limparConversaIA() {
    state.iaHistorico = [];
    const log = document.getElementById("ia-chat-log");
    const nome = state.iaConfig.nome || "Bruna";
    const papel = state.iaConfig.papel || "Dona da Panificadora São Pedro";
    log.innerHTML = `
      <div class="wa-date-pill">Hoje</div>
      <div class="wa-msg wa-msg-in">
        <div class="wa-msg-text">
          <span id="ia-saudacao-texto">Oi! Eu sou a <strong>${escapeHtml(nome)}</strong>${papel ? `, ${escapeHtml(papel)}` : ""}. Me chama pra cálculos, lançamentos ou manda foto da folha!</span>
        </div>
        <span class="wa-msg-meta">${horaAtualCurta()}</span>
      </div>
    `;
    fecharModal("modal-ia-config");
    showToast("Conversa limpa.", "");
  }

  async function recarregarAbaAtual() {
    atualizarCabecalhoData();
    if (state.tab === "producao") {
      await carregarProducao();
    } else if (state.tab === "encomendas") {
      if (state.encView === "empresas") {
        await carregarEmpresas();
      } else {
        await carregarAgendaEncomendas();
      }
    } else if (state.tab === "catalogo") {
      await carregarCatalogo();
      renderCatalogo();
    } else if (state.tab === "resumo") {
      await recarregarResumoOuEstatisticas();
    } else if (state.tab === "ia") {
      await carregarStatusIA();
    }
  }

  // -------------------------------------------------------------------------
  // Navegação e Data
  // -------------------------------------------------------------------------

  function atualizarCabecalhoData() {
    const label = document.getElementById("label-data-texto");
    const input = document.getElementById("input-data");
    const btnHoje = document.getElementById("btn-hoje");
    const dateBar = document.getElementById("date-bar");

    label.textContent = formatarDataCabecalho(state.dataSelecionada);
    input.value = state.dataSelecionada;

    const ehHoje = state.dataSelecionada === hojeLocalISO();
    const esconderData = state.tab === "catalogo" || state.tab === "ia";
    btnHoje.classList.toggle("hidden", ehHoje || esconderData);
    dateBar.classList.toggle("hidden", esconderData);
  }

  async function mudarAba(novaAba) {
    state.tab = novaAba;
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === novaAba);
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${novaAba}`);
    });
    await recarregarAbaAtual();
  }

  async function mudarData(novaData) {
    if (!novaData) return;
    state.dataSelecionada = novaData;
    state.mesEstatisticas = novaData.slice(0, 7);
    await recarregarAbaAtual();
  }

  // -------------------------------------------------------------------------
  // Renderização — Aba 1: Produção
  // -------------------------------------------------------------------------

  function descreverTelasSoltos(telas, soltos, qtdFornadas) {
    const partes = [];
    if (telas > 0) {
      partes.push(`${telas} ${telas === 1 ? "tela" : "telas"}`);
    }
    if (soltos > 0) {
      partes.push(`+${soltos} ${soltos === 1 ? "solto" : "soltos"}`);
    }
    if (qtdFornadas > 1) {
      partes.push(`${qtdFornadas} fornadas`);
    }
    return partes.join(" • ");
  }

  function renderProducao() {
    const prod = state.producao;
    if (!prod) return;

    document.getElementById("kpi-unidades").textContent = prod.totais.total_unidades;
    document.getElementById("kpi-telas").textContent = prod.totais.total_telas;
    document.getElementById("kpi-itens").textContent =
      `${prod.totais.produtos_prontos ?? 0}/${prod.totais.produtos_selecionados}`;

    const listaEl = document.getElementById("lista-producao");

    if (!prod.itens.length) {
      listaEl.innerHTML = `
        <div class="empty-state">
          <h3>Lista do dia vazia</h3>
          <p>Toque em <strong>+ Lista do Dia</strong> para montar os produtos de hoje e ir marcando conforme ficarem prontos.</p>
        </div>
      `;
      return;
    }

    listaEl.innerHTML = prod.itens
      .map((item) => {
        const p = item.produto;
        const lancado = item.total_unidades > 0;
        const pronto = Boolean(item.pronto);
        const tagPadrao =
          p.modo_padrao === "tela"
            ? `<span class="tag tag-tela">${
                p.unidades_por_tela ? `Tela: ${p.unidades_por_tela} un` : "Por Tela"
              }</span>`
            : `<span class="tag">Unidade</span>`;

        const sub = lancado
          ? descreverTelasSoltos(item.total_telas, item.total_soltos, item.qtd_fornadas) ||
            `${item.qtd_fornadas} ${item.qtd_fornadas === 1 ? "fornada" : "fornadas"}`
          : pronto
          ? "Marcado como pronto"
          : "Toque para lançar";

        const btnMaisTela =
          p.modo_padrao === "tela" && p.unidades_por_tela
            ? `<button type="button" class="quick-plus-btn" data-quick-tela="${escapeHtml(p.id)}" title="Somar +1 tela (${p.unidades_por_tela} un)">+1 tela</button>`
            : "";

        const btnExcluir = ehPatroa()
          ? `<button type="button" class="quick-del-btn" data-quick-del="${escapeHtml(p.id)}" aria-label="Remover ${escapeHtml(p.nome)} do dia" title="Remover do dia">${SVG_TRASH}</button>`
          : "";

        const thumbHtml = p.foto_url
          ? `<img class="prod-thumb" src="${escapeHtml(p.foto_url)}" alt="${escapeHtml(p.nome)}" loading="lazy" />`
          : "";

        return `
          <div class="prod-row-wrap ${lancado ? "lancado" : ""} ${pronto ? "item-pronto" : ""}">
            <button type="button" class="prod-check-btn" data-toggle-pronto="${escapeHtml(p.id)}" data-pronto-atual="${pronto ? "1" : "0"}" aria-label="Marcar ${escapeHtml(p.nome)} como pronto" title="Marcar pronto">
              <span class="prod-check-circle">✓</span>
            </button>
            <button type="button" class="prod-row-main" data-open-fornada="${escapeHtml(p.id)}">
              ${thumbHtml}
              <div class="prod-info">
                <p class="prod-nome">${escapeHtml(p.nome)}</p>
                <div class="prod-meta">
                  <span class="tag">${escapeHtml(p.categoria)}</span>
                  ${tagPadrao}
                  ${pronto ? '<span class="tag tag-pronta-ok">Pronto</span>' : ""}
                </div>
              </div>
              <div class="prod-total-col">
                <span class="qty-badge ${lancado ? "positivo" : ""}">${item.total_unidades} un</span>
                <div class="qty-sub">${escapeHtml(sub)}</div>
              </div>
            </button>
            ${btnMaisTela || btnExcluir ? `<div class="prod-row-actions">${btnMaisTela}${btnExcluir}</div>` : ""}
          </div>
        `;
      })
      .join("");
  }

  async function alternarProntoProdutoDia(produtoId, novoEstado) {
    try {
      const resp = await apiFetch(
        `/api/producao/${state.dataSelecionada}/produtos/${encodeURIComponent(produtoId)}/pronto`,
        { method: "PATCH", body: JSON.stringify({ pronto: novoEstado }) }
      );
      state.producao = resp.producao;
      renderProducao();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function somarUmaTelaRapido(produtoId) {
    const item = (state.producao?.itens || []).find((i) => i.produto.id === produtoId);
    if (!item || !item.produto.unidades_por_tela) return;
    try {
      const resp = await apiFetch(`/api/producao/${state.dataSelecionada}/fornadas`, {
        method: "POST",
        body: JSON.stringify({
          produto_id: produtoId,
          modo: "tela",
          qtd_telas: 1,
          unidades_por_tela: item.produto.unidades_por_tela,
          soltos: 0,
        }),
      });
      state.producao = resp.producao;
      renderProducao();
      showToast(`+1 tela (+${item.produto.unidades_por_tela} un) em ${item.produto.nome}`, "success", resp.undo_id);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function removerProdutoDiretoDoDia(produtoId) {
    const item = (state.producao?.itens || []).find((i) => i.produto.id === produtoId);
    const nome = item ? item.produto.nome : produtoId;
    try {
      const resp = await apiFetch(
        `/api/producao/${state.dataSelecionada}/produtos/${encodeURIComponent(produtoId)}`,
        { method: "DELETE" }
      );
      state.producao = resp.producao;
      renderProducao();
      fecharModal("modal-fornada");
      showToast(`${nome} removido do dia.`, "", resp.undo_id);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Modal — Selecionar Produtos do Dia (1 toque)
  // -------------------------------------------------------------------------

  async function abrirSeletorDia() {
    if (!state.catalogo.length) {
      await carregarCatalogo();
    }
    state.buscaSeletor = "";
    state.catSeletor = "";
    document.getElementById("input-busca-seletor").value = "";
    renderChipsCategoria("chips-cat-seletor", state.catSeletor, (cat) => {
      state.catSeletor = cat;
      renderSeletor();
    });
    renderSeletor();
    abrirModal("modal-seletor");
  }

  function renderSeletor() {
    const selecionadosMap = new Map();
    (state.producao?.itens || []).forEach((item) => {
      selecionadosMap.set(item.produto.id, item);
    });

    const ativos = state.catalogo.filter((p) => p.ativo);
    const termo = normalizarTexto(state.buscaSeletor.trim());
    const filtrados = ativos.filter((p) => {
      if (state.catSeletor && p.categoria !== state.catSeletor) return false;
      if (termo) {
        const alvo = normalizarTexto(`${p.nome} ${p.categoria}`);
        if (!alvo.includes(termo)) return false;
      }
      return true;
    });

    document.getElementById("contador-selecionados").textContent =
      `${selecionadosMap.size} ${selecionadosMap.size === 1 ? "selecionado" : "selecionados"}`;

    const listaEl = document.getElementById("lista-seletor");
    if (!filtrados.length) {
      listaEl.innerHTML = `<div class="empty-state"><p>Nenhum produto encontrado com esse filtro.</p></div>`;
      return;
    }

    listaEl.innerHTML = filtrados
      .map((p) => {
        const itemDia = selecionadosMap.get(p.id);
        const selecionado = Boolean(itemDia);
        const infoExtra =
          itemDia && itemDia.total_unidades > 0
            ? `<span class="tag tag-tela">${itemDia.total_unidades} un lançadas</span>`
            : "";

        const thumbHtml = p.foto_url
          ? `<img class="prod-thumb prod-thumb-sm" src="${escapeHtml(p.foto_url)}" alt="${escapeHtml(p.nome)}" loading="lazy" />`
          : "";

        return `
          <button type="button" class="seletor-row ${selecionado ? "selecionado" : ""}" data-toggle-prod="${escapeHtml(p.id)}">
            ${thumbHtml}
            <div class="prod-info">
              <p class="prod-nome">${escapeHtml(p.nome)}</p>
              <div class="prod-meta">
                <span class="tag">${escapeHtml(p.categoria)}</span>
                ${infoExtra}
              </div>
            </div>
            <span class="check-circle" aria-hidden="true">✓</span>
          </button>
        `;
      })
      .join("");
  }

  async function alternarProdutoNoDia(produtoId) {
    try {
      const resp = await apiFetch(`/api/producao/${state.dataSelecionada}/selecao/toggle`, {
        method: "POST",
        body: JSON.stringify({ produto_id: produtoId, forcar_remocao: false }),
      });
      await carregarProducao();
      if (!resp.selecionado && resp.undo_id) {
        showToast("Produto desmarcado.", "", resp.undo_id);
      }
    } catch (err) {
      if (err.status === 409) {
        const resp = await apiFetch(`/api/producao/${state.dataSelecionada}/selecao/toggle`, {
          method: "POST",
          body: JSON.stringify({ produto_id: produtoId, forcar_remocao: true }),
        });
        await carregarProducao();
        showToast("Produto removido do dia.", "", resp.undo_id);
      } else {
        showToast(err.message, "error");
      }
    }
  }

  // -------------------------------------------------------------------------
  // Modal — Lançar / Editar Fornada
  // -------------------------------------------------------------------------

  function abrirModalFornada(produtoId) {
    const item = (state.producao?.itens || []).find((i) => i.produto.id === produtoId);
    if (!item) return;

    state.itemModalAtual = item;
    state.editandoFornadaId = null;
    state.confirmarZerarArmado = false;

    const p = item.produto;
    document.getElementById("fornada-produto-nome").textContent = p.nome;
    const fotoHeader = document.getElementById("fornada-produto-foto");
    if (p.foto_url) {
      fotoHeader.src = p.foto_url;
      fotoHeader.alt = p.nome;
      fotoHeader.classList.remove("hidden");
    } else {
      fotoHeader.removeAttribute("src");
      fotoHeader.classList.add("hidden");
    }
    atualizarCabecalhoModalFornada(item);

    definirModoFornada(p.modo_padrao || "unidade");
    document.getElementById("input-qtd-telas").value = "1";
    document.getElementById("input-un-por-tela").value = p.unidades_por_tela ?? "";
    document.getElementById("chk-salvar-padrao").checked = p.unidades_por_tela == null;
    document.getElementById("input-soltos").value = "0";
    document.getElementById("input-un-direta").value = "";

    document.getElementById("banner-edicao-fornada").classList.add("hidden");
    renderHistoricoFornadasModal(item);
    atualizarPreviewFornada();
    abrirModal("modal-fornada");
  }

  function atualizarCabecalhoModalFornada(item) {
    const detalhe = descreverTelasSoltos(item.total_telas, item.total_soltos, item.qtd_fornadas);
    document.getElementById("fornada-acumulado").textContent =
      `Acumulado hoje: ${item.total_unidades} un${detalhe ? ` (${detalhe})` : ""}`;
    document.getElementById("btn-zerar-produto").classList.toggle("hidden", item.total_unidades <= 0);
  }

  function definirModoFornada(modo) {
    state.modoFornada = modo;
    document.getElementById("seg-tela").classList.toggle("active", modo === "tela");
    document.getElementById("seg-unidade").classList.toggle("active", modo === "unidade");
    document.getElementById("pane-tela").classList.toggle("hidden", modo !== "tela");
    document.getElementById("pane-unidade").classList.toggle("hidden", modo !== "unidade");
    atualizarPreviewFornada();
  }

  function lerValoresFornada() {
    if (state.modoFornada === "tela") {
      const qtdTelas = Math.max(0, parseInt(document.getElementById("input-qtd-telas").value, 10) || 0);
      const unTelaRaw = document.getElementById("input-un-por-tela").value.trim();
      const unPorTela = unTelaRaw === "" ? null : Math.max(0, parseInt(unTelaRaw, 10) || 0);
      const soltos = Math.max(0, parseInt(document.getElementById("input-soltos").value, 10) || 0);
      const salvarPadrao = document.getElementById("chk-salvar-padrao").checked;
      const total = qtdTelas * (unPorTela || 0) + soltos;
      const valido = total > 0 && (qtdTelas === 0 || (unPorTela !== null && unPorTela > 0));
      return {
        modo: "tela",
        qtd_telas: qtdTelas,
        unidades_por_tela: unPorTela && unPorTela > 0 ? unPorTela : null,
        soltos,
        total_unidades: total,
        salvar_padrao: salvarPadrao,
        valido,
      };
    }

    const total = Math.max(0, parseInt(document.getElementById("input-un-direta").value, 10) || 0);
    return {
      modo: "unidade",
      qtd_telas: 0,
      unidades_por_tela: null,
      soltos: 0,
      total_unidades: total,
      salvar_padrao: false,
      valido: total > 0,
    };
  }

  function atualizarPreviewFornada() {
    const dados = lerValoresFornada();
    const formulaEl = document.getElementById("preview-formula");
    const totalEl = document.getElementById("preview-total");
    const subEl = document.getElementById("preview-novo-dia");
    const btnConfirmar = document.getElementById("btn-confirmar-fornada");

    if (dados.modo === "tela") {
      if (dados.qtd_telas > 0 && !dados.unidades_por_tela) {
        formulaEl.textContent = "Toque em um atalho de unidades/tela (12, 24, 30...)";
      } else {
        const parteTelas = `${dados.qtd_telas} ${dados.qtd_telas === 1 ? "tela" : "telas"} × ${dados.unidades_por_tela || 0} un`;
        formulaEl.textContent = dados.soltos > 0 ? `${parteTelas} + ${dados.soltos} soltos` : parteTelas;
      }
    } else {
      formulaEl.textContent = "Lançamento por unidade direta";
    }

    const rotuloUn = dados.total_unidades === 1 ? "unidade" : "unidades";
    totalEl.textContent = `${dados.total_unidades} ${rotuloUn}`;

    const item = state.itemModalAtual;
    if (item) {
      let base = item.total_unidades;
      if (state.editandoFornadaId !== null) {
        const editada = item.fornadas.find((f) => f.id === state.editandoFornadaId);
        if (editada) base -= editada.total_unidades;
      }
      const novoTotal = base + dados.total_unidades;
      subEl.textContent = `Total do dia após salvar: ${novoTotal} un`;
    } else {
      subEl.textContent = "";
    }

    if (state.editandoFornadaId !== null) {
      btnConfirmar.textContent = dados.valido
        ? `Salvar Alteração (${dados.total_unidades} un)`
        : "Salvar Alteração";
    } else {
      btnConfirmar.textContent = dados.valido
        ? `Somar Fornada (+${dados.total_unidades} un)`
        : "Somar Fornada";
    }
  }

  function renderHistoricoFornadasModal(item) {
    const secao = document.getElementById("secao-historico-fornadas");
    const lista = document.getElementById("lista-historico-fornadas");
    const btnZerar = document.getElementById("btn-zerar-produto");

    btnZerar.textContent = state.confirmarZerarArmado ? "Confirmar zerar?" : "Zerar hoje";

    if (!item.fornadas.length) {
      secao.classList.add("hidden");
      lista.innerHTML = "";
      return;
    }

    secao.classList.remove("hidden");
    lista.innerHTML = item.fornadas
      .map((f, idx) => {
        let desc = `${f.total_unidades} un`;
        if (f.modo === "tela") {
          const t = `${f.qtd_telas} ${f.qtd_telas === 1 ? "tela" : "telas"} × ${f.unidades_por_tela || 0}`;
          const s = f.soltos > 0 ? ` + ${f.soltos} soltos` : "";
          desc = `${t}${s} = ${f.total_unidades} un`;
        }
        return `
          <div class="fornada-item">
            <div>
              <div class="fornada-item-desc">${escapeHtml(desc)}</div>
              <div class="fornada-item-hora">Fornada #${idx + 1} • ${escapeHtml(formatarHora(f.criado_em))}</div>
            </div>
            <div class="fornada-item-acoes">
              <button type="button" class="mini-btn" data-edit-fornada="${f.id}">Editar</button>
              <button type="button" class="mini-btn mini-btn-danger" data-del-fornada="${f.id}" aria-label="Excluir fornada">${SVG_TRASH}</button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function salvarFornadaModal() {
    const item = state.itemModalAtual;
    if (!item) return;

    const dados = lerValoresFornada();
    if (!dados.valido) {
      if (dados.modo === "tela" && dados.qtd_telas > 0 && !dados.unidades_por_tela) {
        showToast("Escolha ou digite quantas unidades cabem por tela.", "error");
        document.getElementById("input-un-por-tela").focus();
      } else {
        showToast("Informe uma quantidade maior que zero.", "error");
      }
      return;
    }

    try {
      let resp;
      if (state.editandoFornadaId !== null) {
        resp = await apiFetch(`/api/fornadas/${state.editandoFornadaId}`, {
          method: "PUT",
          body: JSON.stringify({
            modo: dados.modo,
            qtd_telas: dados.qtd_telas,
            unidades_por_tela: dados.unidades_por_tela,
            soltos: dados.soltos,
            total_unidades: dados.total_unidades,
            salvar_padrao: dados.salvar_padrao,
          }),
        });
        showToast("Fornada atualizada!", "success", resp.undo_id);
      } else {
        resp = await apiFetch(`/api/producao/${state.dataSelecionada}/fornadas`, {
          method: "POST",
          body: JSON.stringify({
            produto_id: item.produto.id,
            modo: dados.modo,
            qtd_telas: dados.qtd_telas,
            unidades_por_tela: dados.unidades_por_tela,
            soltos: dados.soltos,
            total_unidades: dados.total_unidades,
            salvar_padrao: dados.salvar_padrao,
          }),
        });
        showToast(`+${dados.total_unidades} un em ${item.produto.nome}!`, "success", resp.undo_id);
      }

      state.producao = resp.producao;
      if (dados.salvar_padrao) {
        await carregarCatalogo();
      }
      renderProducao();
      fecharModal("modal-fornada");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function iniciarEdicaoFornada(fornadaId) {
    const item = state.itemModalAtual;
    if (!item) return;
    const f = item.fornadas.find((x) => x.id === fornadaId);
    if (!f) return;

    state.editandoFornadaId = fornadaId;
    definirModoFornada(f.modo);
    if (f.modo === "tela") {
      document.getElementById("input-qtd-telas").value = String(f.qtd_telas);
      document.getElementById("input-un-por-tela").value = f.unidades_por_tela ?? "";
      document.getElementById("input-soltos").value = String(f.soltos);
      document.getElementById("chk-salvar-padrao").checked = false;
    } else {
      document.getElementById("input-un-direta").value = String(f.total_unidades);
    }
    document.getElementById("banner-edicao-fornada").classList.remove("hidden");
    atualizarPreviewFornada();
  }

  function cancelarEdicaoFornada() {
    if (!state.itemModalAtual) return;
    abrirModalFornada(state.itemModalAtual.produto.id);
  }

  async function excluirFornadaIndividual(fornadaId) {
    try {
      const resp = await apiFetch(`/api/fornadas/${fornadaId}`, { method: "DELETE" });
      state.producao = resp.producao;
      renderProducao();
      const atualizado = state.producao.itens.find(
        (i) => i.produto.id === state.itemModalAtual?.produto.id
      );
      if (atualizado) {
        state.itemModalAtual = atualizado;
        state.editandoFornadaId = null;
        document.getElementById("banner-edicao-fornada").classList.add("hidden");
        atualizarCabecalhoModalFornada(atualizado);
        renderHistoricoFornadasModal(atualizado);
        atualizarPreviewFornada();
      }
      showToast("Fornada excluída.", "", resp.undo_id);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function zerarProdutoNoDia() {
    const item = state.itemModalAtual;
    if (!item) return;

    if (!state.confirmarZerarArmado) {
      state.confirmarZerarArmado = true;
      document.getElementById("btn-zerar-produto").textContent = "Confirmar zerar?";
      return;
    }

    try {
      const resp = await apiFetch(
        `/api/producao/${state.dataSelecionada}/produtos/${encodeURIComponent(item.produto.id)}/fornadas`,
        { method: "DELETE" }
      );
      state.producao = resp.producao;
      state.confirmarZerarArmado = false;
      renderProducao();
      const atualizado = state.producao.itens.find((i) => i.produto.id === item.produto.id);
      if (atualizado) {
        state.itemModalAtual = atualizado;
        atualizarCabecalhoModalFornada(atualizado);
        renderHistoricoFornadasModal(atualizado);
        atualizarPreviewFornada();
      }
      showToast(`Produção de ${item.produto.nome} zerada.`, "", resp.undo_id);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Aba 2: Catálogo
  // -------------------------------------------------------------------------

  function renderChipsCategoria(containerId, selecionada, onSelect) {
    const container = document.getElementById(containerId);
    const todas = ["", ...state.categorias];
    container.innerHTML = todas
      .map((cat) => {
        const label = cat || "Todas";
        const active = cat === selecionada ? "active" : "";
        return `<button type="button" class="chip ${active}" data-cat="${escapeHtml(cat)}">${escapeHtml(label)}</button>`;
      })
      .join("");

    container.querySelectorAll(".chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nova = btn.dataset.cat;
        container.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        btn.classList.add("active");
        onSelect(nova);
      });
    });
  }

  function atualizarDatalistCategorias() {
    const dl = document.getElementById("datalist-categorias");
    dl.innerHTML = state.categorias
      .map((cat) => `<option value="${escapeHtml(cat)}"></option>`)
      .join("");
    const dlProd = document.getElementById("datalist-produtos-nomes");
    if (dlProd) {
      dlProd.innerHTML = state.catalogo
        .filter((p) => p.ativo)
        .map((p) => `<option value="${escapeHtml(p.nome)}"></option>`)
        .join("");
    }
  }

  function renderCatalogo() {
    renderChipsCategoria("chips-cat-catalogo", state.catCatalogo, (cat) => {
      state.catCatalogo = cat;
      renderListaCatalogo();
    });
    renderListaCatalogo();
  }

  function renderListaCatalogo() {
    const termo = normalizarTexto(state.buscaCatalogo.trim());
    const filtrados = state.catalogo.filter((p) => {
      if (!state.incluirInativos && !p.ativo) return false;
      if (state.catCatalogo && p.categoria !== state.catCatalogo) return false;
      if (termo) {
        const alvo = normalizarTexto(`${p.nome} ${p.categoria}`);
        if (!alvo.includes(termo)) return false;
      }
      return true;
    });

    const listaEl = document.getElementById("lista-catalogo");
    if (!filtrados.length) {
      listaEl.innerHTML = `<div class="empty-state"><p>Nenhum produto encontrado no catálogo.</p></div>`;
      return;
    }

    listaEl.innerHTML = filtrados
      .map((p) => {
        const badgeModo =
          p.modo_padrao === "tela"
            ? `<span class="tag tag-tela">Por Tela</span>`
            : `<span class="tag">Unidade</span>`;
        const badgeUnTela = p.unidades_por_tela
          ? `<span class="qty-badge positivo">${p.unidades_por_tela} un/tela</span>`
          : `<span class="qty-badge">${p.modo_padrao === "tela" ? "Definir/tela" : "Unidade"}</span>`;

        const thumbHtml = p.foto_url
          ? `<img class="prod-thumb" src="${escapeHtml(p.foto_url)}" alt="${escapeHtml(p.nome)}" loading="lazy" />`
          : `<span class="prod-thumb-placeholder" aria-hidden="true">${SVG_IMG_EMPTY}</span>`;

        return `
          <button type="button" class="prod-card ${p.ativo ? "" : "inativo"}" data-edit-prod="${escapeHtml(p.id)}">
            ${thumbHtml}
            <div class="prod-info">
              <p class="prod-nome">${escapeHtml(p.nome)}</p>
              <div class="prod-meta">
                <span class="tag">${escapeHtml(p.categoria)}</span>
                ${badgeModo}
                ${p.ativo ? "" : '<span class="tag tag-inativo">Inativo</span>'}
              </div>
            </div>
            <div class="prod-total-col">
              ${badgeUnTela}
              <div class="qty-sub">Toque p/ editar</div>
            </div>
          </button>
        `;
      })
      .join("");
  }

  function definirModoProdutoModal(modo) {
    state.prodModoPadrao = modo;
    document.getElementById("prod-modo-tela").classList.toggle("active", modo === "tela");
    document.getElementById("prod-modo-unidade").classList.toggle("active", modo === "unidade");
  }

  function atualizarPreviewFotoProduto(url) {
    const img = document.getElementById("prod-foto-preview");
    const placeholder = document.getElementById("prod-foto-placeholder");
    const btnRemover = document.getElementById("btn-remover-foto-prod");

    if (url) {
      img.src = url;
      img.classList.remove("hidden");
      placeholder.classList.add("hidden");
      btnRemover.classList.remove("hidden");
    } else {
      img.removeAttribute("src");
      img.classList.add("hidden");
      placeholder.classList.remove("hidden");
      btnRemover.classList.add("hidden");
    }
  }

  function limparFotoPendenteModal() {
    if (state.prodFotoPreviewObjectUrl) {
      URL.revokeObjectURL(state.prodFotoPreviewObjectUrl);
      state.prodFotoPreviewObjectUrl = null;
    }
    state.prodFotoArquivoPendente = null;
    state.prodRemoverFotoPendente = false;
    document.getElementById("prod-foto-input").value = "";
  }

  function abrirModalProduto(produtoId = null) {
    const titulo = document.getElementById("titulo-modal-produto");
    const idInput = document.getElementById("prod-id");
    const nomeInput = document.getElementById("prod-nome");
    const catInput = document.getElementById("prod-categoria");
    const unTelaInput = document.getElementById("prod-un-tela");
    const ativoInput = document.getElementById("prod-ativo");
    const btnExcluir = document.getElementById("btn-excluir-produto-catalogo");

    limparFotoPendenteModal();
    state.confirmarExcluirProdArmado = false;
    btnExcluir.textContent = "Excluir Produto do Catálogo";

    if (produtoId) {
      const p = state.catalogo.find((x) => x.id === produtoId);
      if (!p) return;
      titulo.textContent = "Editar Produto";
      idInput.value = p.id;
      nomeInput.value = p.nome;
      catInput.value = p.categoria;
      unTelaInput.value = p.unidades_por_tela ?? "";
      ativoInput.checked = p.ativo;
      definirModoProdutoModal(p.modo_padrao || "unidade");
      atualizarPreviewFotoProduto(p.foto_url || null);
      btnExcluir.classList.remove("hidden");
    } else {
      titulo.textContent = "Novo Produto";
      idInput.value = "";
      nomeInput.value = "";
      catInput.value = state.catCatalogo || state.categorias[0] || "Massas Especiais";
      unTelaInput.value = "";
      ativoInput.checked = true;
      definirModoProdutoModal("unidade");
      atualizarPreviewFotoProduto(null);
      btnExcluir.classList.add("hidden");
    }

    abrirModal("modal-produto");
  }

  async function salvarProdutoModal(event) {
    event.preventDefault();
    const id = document.getElementById("prod-id").value.trim();
    const nome = document.getElementById("prod-nome").value.trim();
    const categoria = document.getElementById("prod-categoria").value.trim();
    const unTelaRaw = document.getElementById("prod-un-tela").value.trim();
    const unTela = unTelaRaw === "" ? null : parseInt(unTelaRaw, 10);
    const ativo = document.getElementById("prod-ativo").checked;

    if (!nome || !categoria) {
      showToast("Preencha nome e categoria.", "error");
      return;
    }
    if (unTela !== null && (Number.isNaN(unTela) || unTela < 1)) {
      showToast("Unidades por tela deve ser maior que zero.", "error");
      return;
    }

    try {
      let produtoSalvo;
      if (id) {
        produtoSalvo = await apiFetch(`/api/produtos/${encodeURIComponent(id)}`, {
          method: "PUT",
          body: JSON.stringify({
            nome,
            categoria,
            modo_padrao: state.prodModoPadrao,
            unidades_por_tela: unTela,
            limpar_unidades_por_tela: unTela === null,
            ativo,
          }),
        });
      } else {
        produtoSalvo = await apiFetch("/api/produtos", {
          method: "POST",
          body: JSON.stringify({
            nome,
            categoria,
            modo_padrao: state.prodModoPadrao,
            unidades_por_tela: unTela,
            ativo,
          }),
        });
      }

      const alvoId = produtoSalvo.id;
      if (state.prodFotoArquivoPendente) {
        const fd = new FormData();
        fd.append("file", state.prodFotoArquivoPendente);
        await apiFetch(`/api/produtos/${encodeURIComponent(alvoId)}/foto`, {
          method: "POST",
          body: fd,
        });
      } else if (state.prodRemoverFotoPendente && id) {
        await apiFetch(`/api/produtos/${encodeURIComponent(alvoId)}/foto`, {
          method: "DELETE",
        });
      }

      limparFotoPendenteModal();
      await Promise.all([carregarCatalogo(), carregarProducao()]);
      renderCatalogo();
      fecharModal("modal-produto");
      showToast(id ? "Produto atualizado!" : "Produto cadastrado!", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function excluirProdutoDoCatalogo() {
    const id = document.getElementById("prod-id").value.trim();
    if (!id) return;

    const btn = document.getElementById("btn-excluir-produto-catalogo");
    if (!state.confirmarExcluirProdArmado) {
      state.confirmarExcluirProdArmado = true;
      btn.textContent = "Confirmar exclusão permanente?";
      return;
    }

    try {
      const resp = await apiFetch(`/api/produtos/${encodeURIComponent(id)}`, { method: "DELETE" });
      await carregarCatalogo();
      renderCatalogo();
      fecharModal("modal-produto");
      showToast(`${resp.nome} excluído do catálogo.`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Módulo 2: Encomendas (Ordem de Importância + Empresas Fixas)
  // -------------------------------------------------------------------------

  function formatarReais(valor) {
    return Number(valor || 0).toLocaleString("pt-BR", {
      style: "currency",
      currency: "BRL",
    });
  }

  function formatarDataCurtaBR(iso) {
    if (!iso || !iso.includes("-")) return iso || "";
    const [, m, d] = iso.split("-");
    return `${d}/${m}`;
  }

  function rotuloPrioridade(prio) {
    if (prio === "alta") return "Alta";
    if (prio === "baixa") return "Baixa";
    return "Normal";
  }

  function rotuloPagamento(status) {
    if (status === "pago") return "✓ Pago";
    if (status === "entrada_paga") return "Entrada paga";
    return "Pagar na retirada";
  }

  function atualizarBadgeEncomendasNav() {
    const badge = document.getElementById("badge-encomendas-nav");
    if (!badge) return;
    const pendentes =
      state.agendaEncomendas?.contadores?.pendentes_hoje ??
      state.encomendasDia?.pendentes ??
      0;
    badge.textContent = String(pendentes);
    badge.classList.toggle("hidden", pendentes <= 0);
  }

  function renderBannerEncomendasDia() {
    const box = document.getElementById("banner-encomendas-dia");
    const lista = document.getElementById("banner-enc-lista");
    const titulo = document.getElementById("banner-enc-titulo");
    const dados = state.encomendasDia;

    if (!dados || !dados.encomendas.length) {
      box.classList.add("hidden");
      return;
    }

    box.classList.remove("hidden");
    titulo.textContent = `Encomendas do Dia (${dados.pendentes} pendente${dados.pendentes === 1 ? "" : "s"} • ${dados.total_unidades} un)`;

    lista.innerHTML = dados.encomendas
      .slice(0, 4)
      .map((enc) => {
        const resumoItens = enc.itens
          .map((it) => `${it.quantidade}× ${it.nome}`)
          .join(", ");
        const hora = enc.horario ? `${enc.horario} • ` : "";
        const selo = enc.concluida
          ? `<span class="tag tag-pago">Entregue</span>`
          : enc.pronta
          ? `<span class="tag tag-pronta-ok">Pronta</span>`
          : enc.atrasada
          ? `<span class="tag tag-atrasada">Atrasada</span>`
          : `<span class="tag tag-prio-normal">${escapeHtml(enc.horario || "Hoje")}</span>`;
        return `
          <div class="banner-enc-row">
            <div class="prod-info">
              <strong>${escapeHtml(hora + enc.nome)}</strong>
              <div class="qty-sub">${escapeHtml(resumoItens)}</div>
            </div>
            ${selo}
          </div>
        `;
      })
      .join("");
  }

  async function mudarSubtabEncomendas(view) {
    state.encView = view;
    document.getElementById("subtab-enc-agenda").classList.toggle("active", view === "agenda");
    document.getElementById("subtab-enc-empresas").classList.toggle("active", view === "empresas");
    document.getElementById("view-enc-agenda").classList.toggle("hidden", view !== "agenda");
    document.getElementById("view-enc-empresas").classList.toggle("hidden", view !== "empresas");
    if (view === "empresas") {
      await carregarEmpresas();
    } else {
      await carregarAgendaEncomendas();
    }
  }

  function renderAgendaEncomendas() {
    const agenda = state.agendaEncomendas;
    const listaEl = document.getElementById("lista-encomendas");
    if (!agenda) return;

    const c = agenda.contadores;
    document.querySelectorAll("[data-enc-filtro]").forEach((btn) => {
      const f = btn.dataset.encFiltro;
      btn.classList.toggle("active", f === state.encFiltro);
      if (f === "ativas") btn.textContent = `Ativas (${c.total_ativas})`;
      if (f === "hoje") btn.textContent = `Só Hoje (${c.pendentes_hoje})`;
      if (f === "urgentes") btn.textContent = `Urgentes (${c.urgentes ?? c.atrasadas})`;
      if (f === "concluidas") btn.textContent = `Entregues (${c.concluidas})`;
    });

    if (!agenda.encomendas.length) {
      listaEl.innerHTML = `
        <div class="empty-state">
          <h3>Nenhuma encomenda neste filtro</h3>
          <p>${ehPatroa() ? "Toque em <strong>+ Novo Talão</strong>, <strong>Ler Talão</strong> ou cadastre uma empresa fixa." : "Nenhuma entrega pendente neste filtro."}</p>
        </div>
      `;
      return;
    }

    listaEl.innerHTML = agenda.encomendas
      .map((enc) => {
        const prioClass = enc.concluida
          ? "enc-concluida"
          : enc.atrasada || enc.urgencia === "proxima"
          ? "prio-alta"
          : enc.eh_hoje
          ? "prio-normal"
          : "";

        let tagUrg = `<span class="tag">${formatarDataCurtaBR(enc.data)} ${escapeHtml(enc.horario || "")}</span>`;
        if (enc.concluida) {
          tagUrg = `<span class="tag tag-pago">Entregue • ${formatarDataCurtaBR(enc.data)}</span>`;
        } else if (enc.atrasada) {
          tagUrg = `<span class="tag tag-atrasada">ATRASADA • ${formatarDataCurtaBR(enc.data)} ${escapeHtml(enc.horario || "")}</span>`;
        } else if (enc.urgencia === "proxima") {
          const minTxt = enc.minutos_restantes !== null ? `em ${Math.max(0, enc.minutos_restantes)} min` : "em breve";
          tagUrg = `<span class="tag tag-prio-alta">PRÓXIMA (${minTxt}) • ${escapeHtml(enc.horario || "")}</span>`;
        } else if (enc.eh_hoje) {
          tagUrg = `<span class="tag tag-prio-normal">HOJE • ${escapeHtml(enc.horario || "Sem horário")}</span>`;
        } else if (enc.urgencia === "amanha") {
          tagUrg = `<span class="tag tag-tela">AMANHÃ • ${escapeHtml(enc.horario || "")}</span>`;
        }

        const tagPronta =
          enc.pronta && !enc.concluida ? `<span class="tag tag-pronta-ok">✓ Pronta</span>` : "";
        const tagTipo = enc.tipo === "recorrente" ? `<span class="tag tag-tela">Empresa Fixa</span>` : "";

        let tagPag = "";
        if (enc.tipo === "avulsa" && ehPatroa()) {
          const clsPag =
            enc.status_pagamento === "pago"
              ? "tag-pago"
              : enc.status_pagamento === "entrada_paga"
              ? "tag-entrada"
              : "";
          const valTxt = enc.valor_total > 0 ? ` • ${formatarReais(enc.valor_total)}` : "";
          tagPag = `<span class="tag ${clsPag}">${rotuloPagamento(enc.status_pagamento)}${valTxt}</span>`;
        }

        const contato = ehPatroa() ? [enc.telefone, enc.endereco].filter(Boolean).join(" • ") : "";
        const itensHtml = enc.itens
          .map((it) => `<div>• ${it.quantidade} × ${escapeHtml(it.nome)}</div>`)
          .join("");
        const obsHtml = enc.observacoes
          ? `<div class="enc-contato">Obs.: ${escapeHtml(enc.observacoes)}</div>`
          : "";

        let acoesHtml = "";
        if (enc.tipo === "avulsa") {
          const btnPronta = !enc.concluida
            ? `<button type="button" class="mini-btn ${enc.pronta ? "mini-btn-success" : ""}" data-enc-toggle-pronta="${enc.id}" data-pronta="${enc.pronta ? "0" : "1"}">${enc.pronta ? "✓ Pronta" : "Marcar Pronta"}</button>`
            : "";
          const btnEntregue = enc.concluida
            ? `<button type="button" class="mini-btn" data-enc-toggle-conc="${enc.id}" data-conc="0">↩ Reabrir</button>`
            : `<button type="button" class="mini-btn mini-btn-success" data-enc-toggle-conc="${enc.id}" data-conc="1">✓ Entregue</button>`;
          const btnPago =
            ehPatroa() && enc.status_pagamento !== "pago"
              ? `<button type="button" class="mini-btn" data-enc-marcar-pago="${enc.id}">✓ Pago</button>`
              : "";
          const botoesPatroa = ehPatroa()
            ? `<button type="button" class="mini-btn" data-enc-editar="${enc.id}">Editar</button>
               <button type="button" class="mini-btn mini-btn-danger" data-enc-excluir="${enc.id}" aria-label="Excluir encomenda">${SVG_TRASH}</button>`
            : "";
          acoesHtml = `${btnPronta}${btnEntregue}${btnPago}${botoesPatroa}`;
        } else {
          const btnPronta = !enc.concluida
            ? `<button type="button" class="mini-btn ${enc.pronta ? "mini-btn-success" : ""}" data-rec-pronta="${enc.empresa_id}" data-rec-data="${enc.data}" data-pronta="${enc.pronta ? "0" : "1"}">${enc.pronta ? "✓ Pronta" : "Marcar Pronta"}</button>`
            : "";
          const btnEntregue = enc.concluida
            ? `<button type="button" class="mini-btn" data-rec-conc="${enc.empresa_id}" data-rec-data="${enc.data}" data-conc="0">↩ Reabrir</button>`
            : `<button type="button" class="mini-btn mini-btn-success" data-rec-conc="${enc.empresa_id}" data-rec-data="${enc.data}" data-conc="1">✓ Entregue</button>`;
          const btnGrade = ehPatroa()
            ? `<button type="button" class="mini-btn" data-rec-abrir-grade="${enc.empresa_id}">Grade</button>`
            : "";
          acoesHtml = `${btnPronta}${btnEntregue}${btnGrade}`;
        }

        return `
          <div class="enc-card ${prioClass}">
            <div class="enc-card-top">
              <div class="enc-badges">
                ${tagUrg}
                ${tagPronta}
                ${tagTipo}
              </div>
              ${tagPag}
            </div>
            <div>
              <p class="enc-cliente">${escapeHtml(enc.nome)}</p>
              ${contato ? `<div class="enc-contato">${escapeHtml(contato)}</div>` : ""}
            </div>
            <div class="enc-itens-lista">${itensHtml}</div>
            ${obsHtml}
            <div class="enc-acoes-row">${acoesHtml}</div>
          </div>
        `;
      })
      .join("");
  }

  function definirPrioEncModal(prio) {
    state.encPrioridade = prio;
    document.querySelectorAll("[data-enc-prio]").forEach((b) => {
      b.classList.toggle("active", b.dataset.encPrio === prio);
    });
  }

  function definirPagEncModal(pag) {
    state.encStatusPagamento = pag;
    document.querySelectorAll("[data-enc-pag]").forEach((b) => {
      b.classList.toggle("active", b.dataset.encPag === pag);
    });
  }

  function adicionarLinhaItemEncomenda(nome = "", quantidade = "") {
    const container = document.getElementById("enc-itens-container");
    const row = document.createElement("div");
    row.className = "enc-item-editor";
    row.innerHTML = `
      <input type="number" inputmode="numeric" min="1" class="text-input enc-item-qtd auto-select" placeholder="Qtd" value="${escapeHtml(quantidade)}" required />
      <input type="text" list="datalist-produtos-nomes" class="text-input enc-item-nome" placeholder="Produto (ex.: Pão Hot Dog)" value="${escapeHtml(nome)}" required />
      <button type="button" class="mini-btn mini-btn-danger enc-item-rem" aria-label="Remover item">✕</button>
    `;
    container.appendChild(row);
  }

  function abrirModalEncomenda(encExistente = null, prefill = null) {
    const titulo = document.getElementById("titulo-modal-enc");
    const btnEx = document.getElementById("btn-excluir-enc");
    const container = document.getElementById("enc-itens-container");
    container.innerHTML = "";
    state.confirmarExcluirEncArmado = false;
    btnEx.textContent = "Excluir Encomenda";

    const dados = encExistente || prefill;
    if (encExistente) {
      titulo.textContent = "Editar Talão de Encomenda";
      document.getElementById("enc-id").value = String(encExistente.id);
      btnEx.classList.remove("hidden");
    } else {
      titulo.textContent = prefill ? "Revisar Talão Lido pela Foto" : "Novo Talão de Encomenda";
      document.getElementById("enc-id").value = "";
      btnEx.classList.add("hidden");
    }

    document.getElementById("enc-nome").value = dados?.nome || "";
    document.getElementById("enc-data").value = dados?.data || state.dataSelecionada;
    document.getElementById("enc-horario").value = dados?.horario || "";
    document.getElementById("enc-telefone").value = dados?.telefone || "";
    document.getElementById("enc-endereco").value = dados?.endereco || "";
    document.getElementById("enc-valor").value = dados?.valor_total ? String(dados.valor_total) : "";
    document.getElementById("enc-entrada").value = dados?.valor_entrada ? String(dados.valor_entrada) : "";
    document.getElementById("enc-obs").value = dados?.observacoes || "";

    definirPrioEncModal(dados?.prioridade || "normal");
    definirPagEncModal(dados?.status_pagamento || "pagar_na_retirada");

    const itens = dados?.itens?.length ? dados.itens : [{ nome: "", quantidade: "" }];
    itens.forEach((it) => adicionarLinhaItemEncomenda(it.nome || "", it.quantidade || ""));

    abrirModal("modal-encomenda");
  }

  async function salvarEncomendaModal(event) {
    event.preventDefault();
    const id = document.getElementById("enc-id").value.trim();
    const rows = Array.from(document.querySelectorAll("#enc-itens-container .enc-item-editor"));
    const itens = rows
      .map((r) => ({
        nome: r.querySelector(".enc-item-nome").value.trim(),
        quantidade: parseInt(r.querySelector(".enc-item-qtd").value, 10) || 0,
      }))
      .filter((i) => i.nome && i.quantidade > 0);

    if (!itens.length) {
      showToast("Informe pelo menos 1 produto e quantidade.", "error");
      return;
    }

    const payload = {
      nome: document.getElementById("enc-nome").value.trim(),
      data: document.getElementById("enc-data").value,
      horario: document.getElementById("enc-horario").value.trim(),
      telefone: document.getElementById("enc-telefone").value.trim(),
      endereco: document.getElementById("enc-endereco").value.trim(),
      itens,
      valor_total: parseFloat(document.getElementById("enc-valor").value) || 0,
      valor_entrada: parseFloat(document.getElementById("enc-entrada").value) || 0,
      status_pagamento: state.encStatusPagamento,
      prioridade: state.encPrioridade,
      observacoes: document.getElementById("enc-obs").value.trim(),
      concluida: false,
    };

    try {
      if (id) {
        await apiFetch(`/api/encomendas/avulsas/${id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        showToast("Encomenda atualizada!", "success");
      } else {
        await apiFetch("/api/encomendas/avulsas", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showToast("Encomenda registrada!", "success");
      }
      fecharModal("modal-encomenda");
      await Promise.all([carregarAgendaEncomendas(), carregarProducao()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function excluirEncomendaPorId(id) {
    try {
      await apiFetch(`/api/encomendas/avulsas/${id}`, { method: "DELETE" });
      fecharModal("modal-encomenda");
      await Promise.all([carregarAgendaEncomendas(), carregarProducao()]);
      showToast("Encomenda excluída.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function lerFotoTalaoSelecionado(arquivo) {
    if (!arquivo) return;
    showToast("Bruna está lendo o talão...", "");
    const fd = new FormData();
    fd.append("file", arquivo);
    fd.append("data", state.dataSelecionada);
    try {
      const dados = await apiFetch("/api/ia/ler-talao", { method: "POST", body: fd });
      abrirModalEncomenda(null, dados);
      showToast("Talão lido! Confira os dados e salve.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // Empresas Fixas (Cronograma Recorrente)
  function renderListaEmpresas() {
    const listaEl = document.getElementById("lista-empresas");
    if (!state.empresas.length) {
      listaEl.innerHTML = `
        <div class="empty-state">
          <h3>Nenhuma empresa fixa cadastrada</h3>
          <p>Cadastre clientes recorrentes (como a <strong>Tindolelé</strong>) para controlar a grade mensal com quantidade ou <strong>NÃO</strong>.</p>
        </div>
      `;
      return;
    }

    listaEl.innerHTML = state.empresas
      .map((emp) => {
        const ativa = emp.id === state.empresaSelecionadaId;
        return `
          <button type="button" class="prod-card ${ativa ? "lancado" : ""}" data-select-empresa="${emp.id}">
            <div class="prod-info">
              <p class="prod-nome">${escapeHtml(emp.nome)}</p>
              <div class="prod-meta">
                <span class="tag">${escapeHtml(emp.produto_nome)}</span>
                ${emp.horario_padrao ? `<span class="tag tag-tela">${escapeHtml(emp.horario_padrao)}</span>` : ""}
                <span class="tag ${emp.prioridade === "alta" ? "tag-prio-alta" : ""}">${rotuloPrioridade(emp.prioridade)}</span>
              </div>
            </div>
            <div class="prod-total-col">
              <span class="qty-badge ${ativa ? "positivo" : ""}">Grade ›</span>
            </div>
          </button>
        `;
      })
      .join("");
  }

  function renderGradeEmpresa() {
    const g = state.gradeEmpresaAtual;
    const painel = document.getElementById("painel-grade-empresa");
    if (!g) {
      painel.classList.add("hidden");
      return;
    }

    painel.classList.remove("hidden");
    document.getElementById("grade-empresa-nome").textContent = g.empresa.nome;
    document.getElementById("grade-empresa-sub").textContent =
      `${g.empresa.produto_nome}${g.empresa.horario_padrao ? ` • ${g.empresa.horario_padrao}` : ""}`;
    document.getElementById("label-grade-mes").textContent = g.mes_label;

    document.getElementById("grid-grade-empresa").innerHTML = g.dias
      .map((d) => {
        const cls = d.sem_entrega ? "sem-entrega" : d.quantidade ? "com-qtd" : "";
        const val = d.sem_entrega ? "NÃO" : d.quantidade ? `${d.quantidade}` : "—";
        return `
          <button type="button" class="grade-cell ${cls}" data-grade-dia="${d.data}" data-grade-label="${d.dia} (${d.dia_semana})">
            <span class="grade-dia">${d.dia} ${d.dia_semana}</span>
            <span class="grade-val">${val}</span>
          </button>
        `;
      })
      .join("");
  }

  function definirPrioEmpModal(prio) {
    state.empPrioridade = prio;
    document.querySelectorAll("[data-emp-prio]").forEach((b) => {
      b.classList.toggle("active", b.dataset.empPrio === prio);
    });
  }

  function abrirModalEmpresa(emp = null) {
    const titulo = document.getElementById("titulo-modal-empresa");
    const btnEx = document.getElementById("btn-excluir-empresa");
    state.confirmarExcluirEmpArmado = false;
    btnEx.textContent = "Excluir Empresa";

    if (emp) {
      titulo.textContent = "Editar Empresa Fixa";
      document.getElementById("emp-id").value = String(emp.id);
      document.getElementById("emp-nome").value = emp.nome;
      document.getElementById("emp-produto").value = emp.produto_nome;
      document.getElementById("emp-horario").value = emp.horario_padrao || "";
      document.getElementById("emp-obs").value = emp.observacoes || "";
      definirPrioEmpModal(emp.prioridade || "alta");
      btnEx.classList.remove("hidden");
    } else {
      titulo.textContent = "Nova Empresa Fixa";
      document.getElementById("emp-id").value = "";
      document.getElementById("emp-nome").value = "";
      document.getElementById("emp-produto").value = "";
      document.getElementById("emp-horario").value = "07:00";
      document.getElementById("emp-obs").value = "";
      definirPrioEmpModal("alta");
      btnEx.classList.add("hidden");
    }
    abrirModal("modal-empresa");
  }

  async function salvarEmpresaModal(event) {
    event.preventDefault();
    const id = document.getElementById("emp-id").value.trim();
    const payload = {
      nome: document.getElementById("emp-nome").value.trim(),
      produto_nome: document.getElementById("emp-produto").value.trim(),
      horario_padrao: document.getElementById("emp-horario").value.trim(),
      prioridade: state.empPrioridade,
      observacoes: document.getElementById("emp-obs").value.trim(),
      ativo: true,
    };

    try {
      let salva;
      if (id) {
        salva = await apiFetch(`/api/empresas/${id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        showToast("Empresa atualizada!", "success");
      } else {
        salva = await apiFetch("/api/empresas", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showToast("Empresa cadastrada!", "success");
      }
      fecharModal("modal-empresa");
      state.empresaSelecionadaId = salva.id;
      await carregarEmpresas();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function abrirModalDiaGrade(dataISO, label) {
    const dia = state.gradeEmpresaAtual?.dias.find((d) => d.data === dataISO);
    state.diaGradeEditando = dataISO;
    document.getElementById("titulo-dia-grade").textContent =
      `${state.gradeEmpresaAtual.empresa.nome} • Dia ${label}`;
    document.getElementById("subtitulo-dia-grade").textContent =
      state.gradeEmpresaAtual.empresa.produto_nome;
    document.getElementById("input-dia-grade-qtd").value = dia?.quantidade ? String(dia.quantidade) : "";
    abrirModal("modal-dia-grade");
  }

  async function salvarDiaGrade(opts) {
    if (!state.empresaSelecionadaId || !state.diaGradeEditando) return;
    try {
      await apiFetch(
        `/api/empresas/${state.empresaSelecionadaId}/grade/${state.diaGradeEditando}`,
        { method: "PUT", body: JSON.stringify(opts) }
      );
      fecharModal("modal-dia-grade");
      await Promise.all([carregarGradeEmpresa(state.empresaSelecionadaId), carregarProducao()]);
      showToast("Grade atualizada!", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function lerFotoCronogramaSelecionado(arquivo) {
    if (!arquivo || !state.empresaSelecionadaId) return;
    showToast("Bruna está lendo o bilhete mensal...", "");
    const fd = new FormData();
    fd.append("file", arquivo);
    try {
      const resp = await apiFetch("/api/ia/ler-cronograma", { method: "POST", body: fd });
      if (!resp.dias?.length) {
        showToast("Nenhum dia reconhecido na foto.", "error");
        return;
      }
      const lote = await apiFetch(
        `/api/empresas/${state.empresaSelecionadaId}/grade/lote`,
        {
          method: "POST",
          body: JSON.stringify({ mes: state.mesGradeEmpresa, dias: resp.dias }),
        }
      );
      await Promise.all([carregarGradeEmpresa(state.empresaSelecionadaId), carregarProducao()]);
      showToast(`${lote.aplicados} dias preenchidos pela foto!`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Aba 3: Resumo + Estatísticas
  // -------------------------------------------------------------------------

  async function mudarSubtabResumo(view) {
    state.resumoView = view;
    document.getElementById("subtab-resumo-dia").classList.toggle("active", view === "dia");
    document.getElementById("subtab-estatisticas").classList.toggle("active", view === "estatisticas");
    document.getElementById("view-resumo-dia").classList.toggle("hidden", view !== "dia");
    document.getElementById("view-estatisticas").classList.toggle("hidden", view !== "estatisticas");
    await recarregarResumoOuEstatisticas();
  }

  function renderResumo() {
    const r = state.resumo;
    if (!r) return;

    document.getElementById("resumo-data-titulo").textContent = r.data_formatada;
    document.getElementById("resumo-dia-semana").textContent = r.dia_semana;
    document.getElementById("resumo-total-unidades").textContent = r.totais.total_unidades;
    document.getElementById("resumo-total-telas").textContent = r.totais.total_telas;
    document.getElementById("resumo-total-itens").textContent = r.totais.produtos_lancados;
    document.getElementById("resumo-texto-preview").textContent = r.texto;

    const listaEl = document.getElementById("lista-resumo");
    if (!r.itens.length) {
      listaEl.innerHTML = `
        <div class="empty-state">
          <h3>Sem produção registrada nesta data</h3>
          <p>Lance os produtos na aba <strong>Produção</strong> para gerar o resumo consolidado do dia.</p>
        </div>
      `;
      return;
    }

    listaEl.innerHTML = r.itens
      .map((item) => {
        const sub = descreverTelasSoltos(item.total_telas, item.total_soltos, item.qtd_fornadas);
        const thumbHtml = item.produto.foto_url
          ? `<img class="prod-thumb prod-thumb-sm" src="${escapeHtml(item.produto.foto_url)}" alt="${escapeHtml(item.produto.nome)}" loading="lazy" />`
          : "";
        return `
          <div class="resumo-row">
            ${thumbHtml}
            <div class="prod-info">
              <p class="prod-nome">${escapeHtml(item.produto.nome)}</p>
              <div class="prod-meta">
                <span class="tag">${escapeHtml(item.produto.categoria)}</span>
              </div>
            </div>
            <div class="prod-total-col">
              <span class="qty-badge positivo">${item.total_unidades} un</span>
              ${sub ? `<div class="qty-sub">${escapeHtml(sub)}</div>` : ""}
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderEstatisticas() {
    const est = state.estatisticas;
    if (!est) return;

    document.getElementById("label-mes-estat").textContent = est.mes_label;
    document.getElementById("est-mes-unidades").textContent = est.resumo_mes.total_unidades;
    document.getElementById("est-mes-dias").textContent = est.resumo_mes.dias_com_producao;
    document.getElementById("est-mes-media").textContent = est.resumo_mes.media_por_dia_ativo;

    // 1. Mapa de calor
    const hmEl = document.getElementById("heatmap-grid");
    const blanks = Array.from({ length: est.primeiro_weekday }, () => `<div class="hm-cell hm-blank"></div>`).join("");
    const cells = est.mapa_calor
      .map(
        (d) => `
          <button type="button" class="hm-cell hm-${d.nivel}" data-jump-date="${d.data}" title="${d.data}: ${d.total_unidades} un">
            <span>${d.dia}</span>
            ${d.total_unidades > 0 ? `<span class="hm-cell-sub">${d.total_unidades}</span>` : ""}
          </button>
        `
      )
      .join("");
    hmEl.innerHTML = blanks + cells;

    // 2. Média histórica do dia da semana atual
    const wd = est.media_dia_semana_atual;
    document.getElementById("est-wd-atual-titulo").textContent = `Média de ${wd.dia_semana}`;
    document.getElementById("est-wd-atual-badge").textContent =
      `${wd.media_total_unidades} un (${wd.dias_base} ${wd.dias_base === 1 ? "dia" : "dias"})`;
    const wdListEl = document.getElementById("est-wd-atual-lista");
    if (!wd.por_produto.length) {
      wdListEl.innerHTML = `<p class="stat-card-hint">Ainda não há histórico registrado para ${escapeHtml(wd.dia_semana)}.</p>`;
    } else {
      wdListEl.innerHTML = wd.por_produto
        .map(
          (p) => `
            <div class="stat-item">
              <strong>${escapeHtml(p.nome)}</strong>
              <span class="tag tag-tela">~${p.media_unidades} un</span>
            </div>
          `
        )
        .join("");
    }

    // 3. Volume por dia da semana
    const maxWd = Math.max(...est.volume_por_dia_semana.map((x) => x.total_unidades), 1);
    document.getElementById("est-bars-weekday").innerHTML = est.volume_por_dia_semana
      .map((d) => {
        const pct = d.total_unidades > 0 ? Math.max(8, Math.round((d.total_unidades / maxWd) * 100)) : 0;
        const ehAtual = d.dia_semana_idx === wd.dia_semana_idx;
        return `
          <div class="bar-col">
            <span class="bar-val">${d.total_unidades}</span>
            <div class="bar-track">
              <div class="bar-fill ${ehAtual ? "hoje-wd" : ""}" style="height: ${pct}%"></div>
            </div>
            <span class="bar-lbl">${d.label}</span>
          </div>
        `;
      })
      .join("");

    // 4. Balcão vs Encomenda
    const be = est.balcao_vs_encomenda;
    document.getElementById("split-bar-balcao").style.width = `${be.balcao_pct || (be.encomenda_pct ? 0 : 100)}%`;
    document.getElementById("split-bar-encomenda").style.width = `${be.encomenda_pct}%`;
    document.getElementById("lbl-balcao-stat").textContent = `Balcão: ${be.balcao_unidades} un (${be.balcao_pct}%)`;
    document.getElementById("lbl-encomenda-stat").textContent = `Encomenda: ${be.encomenda_unidades} un (${be.encomenda_pct}%)`;

    // 5. Ranking + Frequência + Tendência
    const rankEl = document.getElementById("est-ranking-lista");
    if (!est.ranking_produtos.length) {
      rankEl.innerHTML = `<p class="stat-card-hint">Sem produção registrada em ${escapeHtml(est.mes_label)}.</p>`;
    } else {
      rankEl.innerHTML = est.ranking_produtos
        .map((r, i) => {
          let tendBadge = `<span class="tag">→ Estável</span>`;
          if (r.tendencia === "subindo") {
            tendBadge = `<span class="tag tag-up">↑ Subindo (+${r.variacao_pct}%)</span>`;
          } else if (r.tendencia === "caindo") {
            tendBadge = `<span class="tag tag-down">↓ Caindo (${r.variacao_pct}%)</span>`;
          }
          const telasTxt = r.total_telas > 0 ? ` • ${r.total_telas} telas` : "";
          return `
            <div class="stat-item">
              <div class="prod-info">
                <strong>#${i + 1} ${escapeHtml(r.nome)}</strong>
                <div class="prod-meta">
                  <span class="tag">${r.frequencia_dias_mes} ${r.frequencia_dias_mes === 1 ? "dia" : "dias"} no mês</span>
                  ${tendBadge}
                </div>
              </div>
              <div class="prod-total-col">
                <span class="qty-badge positivo">${r.total_unidades} un</span>
                ${telasTxt ? `<div class="qty-sub">${escapeHtml(telasTxt.trim())}</div>` : ""}
              </div>
            </div>
          `;
        })
        .join("");
    }
  }

  async function copiarResumoTexto() {
    const texto = state.resumo?.texto;
    if (!texto) return;

    let copiado = false;
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(texto);
        copiado = true;
      } catch (_) {
        copiado = false;
      }
    }

    if (!copiado) {
      const ta = document.createElement("textarea");
      ta.value = texto;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      try {
        copiado = document.execCommand("copy");
      } catch (_) {
        copiado = false;
      }
      document.body.removeChild(ta);
    }

    if (copiado) {
      const btn = document.getElementById("btn-copiar-resumo");
      btn.classList.remove("btn-primary");
      btn.classList.add("btn-success");
      btn.textContent = "Resumo Copiado!";
      showToast("Resumo copiado!", "success");
      setTimeout(() => {
        btn.classList.remove("btn-success");
        btn.classList.add("btn-primary");
        btn.textContent = "Copiar Resumo";
      }, 1800);
    } else {
      showToast("Copie manualmente pela prévia abaixo.", "error");
    }
  }

  // -------------------------------------------------------------------------
  // Aba 4: IA (Chat + Comandos com Desfazer + Leitura de Foto)
  // -------------------------------------------------------------------------

  function horaAtualCurta() {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }

  function adicionarBolhaChat(role, texto, acoes = [], undoId = null, digitando = false) {
    const log = document.getElementById("ia-chat-log");
    const div = document.createElement("div");
    div.className = `wa-msg ${role === "user" ? "wa-msg-out" : "wa-msg-in"}`;

    if (digitando) {
      div.innerHTML = `<div class="wa-typing-dots"><i></i><i></i><i></i></div>`;
    } else {
      let acoesHtml = "";
      if (acoes && acoes.length) {
        const itensHtml = acoes
          .map((a) => `<span class="chat-acao-tag">✓ ${escapeHtml(a)}</span>`)
          .join("");
        const undoHtml = undoId
          ? `<button type="button" class="mini-btn mini-btn-danger" data-chat-undo="${escapeHtml(undoId)}">↩ Desfazer</button>`
          : "";
        acoesHtml = `<div class="chat-acoes-box">${itensHtml}${undoHtml}</div>`;
      }
      const ticks = role === "user" ? `<span class="wa-ticks">✓✓</span>` : "";
      div.innerHTML = `
        <div class="wa-msg-text">${escapeHtml(texto).replace(/\n/g, "<br>")}</div>
        ${acoesHtml}
        <span class="wa-msg-meta">${horaAtualCurta()} ${ticks}</span>
      `;
    }

    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
    return div;
  }

  async function enviarMensagemIA(mensagem) {
    const texto = mensagem.trim();
    if (!texto || state.iaEnviando) return;

    state.iaEnviando = true;
    const input = document.getElementById("input-ia-msg");
    const btn = document.getElementById("btn-ia-enviar");
    const subStatus = document.getElementById("ia-status-sub");
    input.value = "";
    btn.disabled = true;
    subStatus.textContent = "digitando...";
    subStatus.classList.add("typing");

    adicionarBolhaChat("user", texto);
    const pensando = adicionarBolhaChat("ai", "", [], null, true);

    try {
      const resp = await apiFetch("/api/ia/chat", {
        method: "POST",
        body: JSON.stringify({
          mensagem: texto,
          data: state.dataSelecionada,
          historico: state.iaHistorico,
        }),
      });

      pensando.remove();
      adicionarBolhaChat("ai", resp.resposta, resp.acoes_executadas, resp.undo_id);

      state.iaHistorico.push({ role: "user", text: texto });
      state.iaHistorico.push({ role: "assistant", text: resp.resposta });
      if (state.iaHistorico.length > 12) {
        state.iaHistorico = state.iaHistorico.slice(-12);
      }

      if (resp.acoes_executadas && resp.acoes_executadas.length) {
        state.producao = resp.producao;
        renderProducao();
        await carregarCatalogo();
        showToast("Comando executado!", "success", resp.undo_id);
      }
    } catch (err) {
      pensando.remove();
      adicionarBolhaChat("ai", `Desculpa, tive um probleminha: ${err.message}`);
      showToast(err.message, "error");
    } finally {
      state.iaEnviando = false;
      btn.disabled = false;
      subStatus.textContent = "online";
      subStatus.classList.remove("typing");
    }
  }

  async function processarFotoFolha(arquivo) {
    if (!arquivo) return;
    showToast("Lendo foto com o Gemini...", "");

    const fd = new FormData();
    fd.append("file", arquivo);
    fd.append("data", state.dataSelecionada);

    try {
      const resp = await apiFetch("/api/ia/ler-foto", {
        method: "POST",
        body: fd,
      });

      state.itensFotoLidos = (resp.itens || []).map((it) => ({
        ...it,
        selecionado: true,
      }));

      document.getElementById("subtitulo-foto-ia").textContent =
        resp.resumo || "Confira e corrija em 1 toque";
      renderListaFotoIA();
      abrirModal("modal-foto-ia");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function renderListaFotoIA() {
    const listaEl = document.getElementById("lista-foto-ia");
    const ativos = state.itensFotoLidos.filter((i) => i.selecionado);
    document.getElementById("contador-foto-ia").textContent =
      `${ativos.length} ${ativos.length === 1 ? "item" : "itens"}`;

    if (!state.itensFotoLidos.length) {
      listaEl.innerHTML = `<div class="empty-state"><p>Nenhum item marcado foi identificado na foto. Tente uma foto mais nítida e de frente para a folha.</p></div>`;
      return;
    }

    listaEl.innerHTML = state.itensFotoLidos
      .map(
        (it, idx) => `
          <div class="foto-item-row">
            <label class="foto-item-check">
              <input type="checkbox" data-foto-toggle="${idx}" ${it.selecionado ? "checked" : ""} />
              <div class="prod-info">
                <p class="prod-nome">${escapeHtml(it.nome)}</p>
                <div class="prod-meta">
                  <span class="tag">${escapeHtml(it.categoria)}</span>
                  ${it.observacao ? `<span class="tag tag-tela">${escapeHtml(it.observacao)}</span>` : ""}
                </div>
              </div>
            </label>
            <input
              type="number"
              inputmode="numeric"
              min="1"
              class="foto-qty-input"
              placeholder="só marcar"
              data-foto-qty="${idx}"
              value="${it.quantidade ?? ""}"
            />
          </div>
        `
      )
      .join("");
  }

  async function aplicarFotoConfirmada() {
    const selecionados = state.itensFotoLidos
      .filter((i) => i.selecionado)
      .map((i) => ({
        produto_id: i.produto_id,
        quantidade: i.quantidade && i.quantidade > 0 ? i.quantidade : null,
      }));

    if (!selecionados.length) {
      showToast("Marque pelo menos 1 item para aplicar.", "error");
      return;
    }

    try {
      const resp = await apiFetch("/api/ia/aplicar-foto", {
        method: "POST",
        body: JSON.stringify({
          data: state.dataSelecionada,
          itens: selecionados,
        }),
      });
      state.producao = resp.producao;
      fecharModal("modal-foto-ia");
      await mudarAba("producao");
      showToast(`${resp.aplicados} itens aplicados da foto!`, "success", resp.undo_id);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Controle de Modais
  // -------------------------------------------------------------------------

  function abrirModal(id) {
    document.getElementById(id).classList.remove("hidden");
    document.body.style.overflow = "hidden";
  }

  function fecharModal(id) {
    document.getElementById(id).classList.add("hidden");
    const algumAberto = document.querySelector(".modal-backdrop:not(.hidden)");
    if (!algumAberto) {
      document.body.style.overflow = "";
    }
  }

  // -------------------------------------------------------------------------
  // Listeners e Inicialização
  // -------------------------------------------------------------------------

  function registrarEventos() {
    // Auto-selecionar inputs numéricos ao focar (evita digitar "024")
    document.addEventListener("focusin", (e) => {
      if (e.target.classList && e.target.classList.contains("auto-select")) {
        e.target.select();
      }
    });

    // Toast Undo
    document.getElementById("toast-undo-btn").addEventListener("click", async () => {
      const uid = toastUndoId;
      document.getElementById("toast").classList.add("hidden");
      await executarUndo(uid);
    });

    // Abas inferiores
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => mudarAba(btn.dataset.tab));
    });

    // Controles de data
    document.getElementById("btn-prev-day").addEventListener("click", () => {
      mudarData(somarDiasISO(state.dataSelecionada, -1));
    });
    document.getElementById("btn-next-day").addEventListener("click", () => {
      mudarData(somarDiasISO(state.dataSelecionada, 1));
    });
    document.getElementById("input-data").addEventListener("change", (e) => {
      mudarData(e.target.value);
    });
    document.getElementById("btn-hoje").addEventListener("click", () => {
      mudarData(hojeLocalISO());
    });

    // Foto da folha (botão na Produção e botão na IA)
    const inputFoto = document.getElementById("input-foto-folha");
    document.getElementById("btn-foto-rapida").addEventListener("click", () => inputFoto.click());
    document.getElementById("btn-ia-foto").addEventListener("click", () => inputFoto.click());
    inputFoto.addEventListener("change", (e) => {
      const arq = e.target.files?.[0];
      e.target.value = "";
      if (arq) processarFotoFolha(arq);
    });

    // Modal Revisão Foto IA
    document.getElementById("lista-foto-ia").addEventListener("change", (e) => {
      const chk = e.target.closest("[data-foto-toggle]");
      if (chk) {
        const idx = parseInt(chk.dataset.fotoToggle, 10);
        if (state.itensFotoLidos[idx]) {
          state.itensFotoLidos[idx].selecionado = chk.checked;
          const ativos = state.itensFotoLidos.filter((i) => i.selecionado);
          document.getElementById("contador-foto-ia").textContent =
            `${ativos.length} ${ativos.length === 1 ? "item" : "itens"}`;
        }
      }
    });
    document.getElementById("lista-foto-ia").addEventListener("input", (e) => {
      const inp = e.target.closest("[data-foto-qty]");
      if (inp) {
        const idx = parseInt(inp.dataset.fotoQty, 10);
        const val = parseInt(inp.value, 10);
        if (state.itensFotoLidos[idx]) {
          state.itensFotoLidos[idx].quantidade = val > 0 ? val : null;
        }
      }
    });
    document.getElementById("btn-aplicar-foto-ia").addEventListener("click", aplicarFotoConfirmada);

    // Produção
    document.getElementById("btn-abrir-seletor").addEventListener("click", abrirSeletorDia);

    document.getElementById("lista-producao").addEventListener("click", (e) => {
      const checkBtn = e.target.closest("[data-toggle-pronto]");
      if (checkBtn) {
        const novoEstado = checkBtn.dataset.prontoAtual !== "1";
        alternarProntoProdutoDia(checkBtn.dataset.togglePronto, novoEstado);
        return;
      }
      const delBtn = e.target.closest("[data-quick-del]");
      if (delBtn) {
        removerProdutoDiretoDoDia(delBtn.dataset.quickDel);
        return;
      }
      const plusBtn = e.target.closest("[data-quick-tela]");
      if (plusBtn) {
        somarUmaTelaRapido(plusBtn.dataset.quickTela);
        return;
      }
      const card = e.target.closest("[data-open-fornada]");
      if (card) abrirModalFornada(card.dataset.openFornada);
    });

    // Perfis de Acesso (Produção / Patroa com PIN)
    document.getElementById("btn-perfil-atual").addEventListener("click", abrirModalPerfil);
    document.getElementById("btn-escolher-perfil-producao").addEventListener("click", () => {
      definirPerfil("producao");
      fecharModal("modal-perfil");
      showToast("Modo Produção ativado.", "success");
    });
    document.getElementById("btn-escolher-perfil-patroa").addEventListener("click", () => {
      if (ehPatroa()) {
        fecharModal("modal-perfil");
        return;
      }
      document.getElementById("form-pin-patroa").classList.remove("hidden");
      document.getElementById("input-pin-patroa").focus();
    });
    document.getElementById("form-pin-patroa").addEventListener("submit", async (e) => {
      e.preventDefault();
      const pin = document.getElementById("input-pin-patroa").value.trim();
      try {
        await apiFetch("/api/perfil/validar-patroa", {
          method: "POST",
          body: JSON.stringify({ pin }),
        });
        definirPerfil("patroa");
        fecharModal("modal-perfil");
        showToast("Perfil Patroa liberado!", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
    document.getElementById("form-alterar-pin").addEventListener("submit", async (e) => {
      e.preventDefault();
      const pin_atual = document.getElementById("input-pin-atual").value.trim();
      const pin_novo = document.getElementById("input-pin-novo").value.trim();
      try {
        await apiFetch("/api/perfil/alterar-pin", {
          method: "PUT",
          body: JSON.stringify({ pin_atual, pin_novo }),
        });
        await carregarConfigSistema();
        fecharModal("modal-perfil");
        showToast("Novo PIN da Patroa salvo!", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // Alarme e Conferência
    document.getElementById("btn-abrir-conferencia").addEventListener("click", () => abrirModalConferencia(""));
    document.getElementById("btn-alerta-marcar-pronta").addEventListener("click", () => abrirModalConferencia("Entrega Próxima"));
    document.getElementById("btn-config-alarme").addEventListener("click", abrirModalConfigAlarme);
    document.getElementById("btn-add-horario-alarme").addEventListener("click", () => {
      const h = document.getElementById("input-novo-horario-alarme").value.trim();
      if (!h) return;
      if (!state.horariosEditando.includes(h)) {
        state.horariosEditando.push(h);
        state.horariosEditando.sort();
        renderHorariosAlarmeModal();
      }
    });
    document.getElementById("lista-horarios-alarme").addEventListener("click", (e) => {
      const rem = e.target.closest("[data-rem-horario]");
      if (!rem) return;
      state.horariosEditando = state.horariosEditando.filter((x) => x !== rem.dataset.remHorario);
      renderHorariosAlarmeModal();
    });
    document.getElementById("form-config-alarme").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        state.sistemaConfig = await apiFetch("/api/sistema/config", {
          method: "PUT",
          body: JSON.stringify({
            horarios_alarme: state.horariosEditando,
            alarme_ativo: document.getElementById("cfg-alarme-ativo").checked,
            alarme_som: document.getElementById("cfg-alarme-som").checked,
            aviso_antecedencia_min: parseInt(document.getElementById("cfg-alarme-antecedencia").value, 10) || 30,
          }),
        });
        atualizarBarraAlarme();
        atualizarAlertaPreventivoEntregas();
        fecharModal("modal-config-alarme");
        showToast("Alarme de conferência salvo!", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
    document.getElementById("btn-testar-alarme").addEventListener("click", () => {
      fecharModal("modal-config-alarme");
      tocarSomAlarme();
      abrirModalConferencia("Teste");
    });
    document.getElementById("btn-adiar-conferencia").addEventListener("click", () => {
      state.sonecaAlarmeAte = Date.now() + 10 * 60 * 1000;
      fecharModal("modal-conferencia");
      showToast("Conferência adiada por 10 minutos.", "");
    });
    document.getElementById("conferencia-body").addEventListener("click", async (e) => {
      const encAv = e.target.closest("[data-conf-enc-avulsa]");
      if (encAv) {
        const id = encAv.dataset.confEncAvulsa;
        const pronta = encAv.dataset.pronta === "1";
        await apiFetch(`/api/encomendas/avulsas/${id}/rapido`, {
          method: "PATCH",
          body: JSON.stringify({ pronta }),
        });
        state.conferenciaDados = await apiFetch(`/api/conferencia/${state.dataSelecionada}`);
        renderModalConferencia();
        await carregarProducao();
        return;
      }
      const encRec = e.target.closest("[data-conf-enc-rec]");
      if (encRec) {
        const empId = encRec.dataset.confEncRec;
        const dt = encRec.dataset.recData;
        const pronta = encRec.dataset.pronta === "1";
        await apiFetch(`/api/empresas/${empId}/grade/${dt}`, {
          method: "PUT",
          body: JSON.stringify({ pronta }),
        });
        state.conferenciaDados = await apiFetch(`/api/conferencia/${state.dataSelecionada}`);
        renderModalConferencia();
        await carregarProducao();
        return;
      }
      const prodRow = e.target.closest("[data-conf-prod]");
      if (prodRow) {
        const pid = prodRow.dataset.confProd;
        const pronto = prodRow.dataset.pronto === "1";
        await alternarProntoProdutoDia(pid, pronto);
        state.conferenciaDados = await apiFetch(`/api/conferencia/${state.dataSelecionada}`);
        renderModalConferencia();
      }
    });

    // Seletor do dia
    document.getElementById("input-busca-seletor").addEventListener("input", (e) => {
      state.buscaSeletor = e.target.value;
      renderSeletor();
    });
    document.getElementById("lista-seletor").addEventListener("click", (e) => {
      const row = e.target.closest("[data-toggle-prod]");
      if (row) alternarProdutoNoDia(row.dataset.toggleProd);
    });

    // Modal Fornada
    document.getElementById("seg-tela").addEventListener("click", () => definirModoFornada("tela"));
    document.getElementById("seg-unidade").addEventListener("click", () => definirModoFornada("unidade"));

    ["input-qtd-telas", "input-un-por-tela", "input-soltos", "input-un-direta"].forEach((id) => {
      document.getElementById(id).addEventListener("input", atualizarPreviewFornada);
    });

    document.getElementById("input-un-por-tela").addEventListener("input", () => {
      const atual = state.itemModalAtual?.produto.unidades_por_tela;
      const digitado = parseInt(document.getElementById("input-un-por-tela").value, 10);
      if (digitado > 0 && digitado !== atual) {
        document.getElementById("chk-salvar-padrao").checked = true;
      }
    });

    document.getElementById("modal-fornada").addEventListener("click", (e) => {
      const stepBtn = e.target.closest("[data-step-target]");
      if (stepBtn) {
        const input = document.getElementById(stepBtn.dataset.stepTarget);
        const delta = parseInt(stepBtn.dataset.step, 10);
        const atual = parseInt(input.value, 10) || 0;
        input.value = String(Math.max(0, atual + delta));
        atualizarPreviewFornada();
        return;
      }

      const setChip = e.target.closest("[data-set-target]");
      if (setChip) {
        const input = document.getElementById(setChip.dataset.setTarget);
        input.value = setChip.dataset.value;
        atualizarPreviewFornada();
        return;
      }

      const unTelaChip = e.target.closest("[data-set-un-tela]");
      if (unTelaChip) {
        const input = document.getElementById("input-un-por-tela");
        input.value = unTelaChip.dataset.setUnTela;
        const atual = state.itemModalAtual?.produto.unidades_por_tela;
        if (parseInt(input.value, 10) !== atual) {
          document.getElementById("chk-salvar-padrao").checked = true;
        }
        atualizarPreviewFornada();
        return;
      }

      const addChip = e.target.closest("[data-add-target]");
      if (addChip) {
        const input = document.getElementById(addChip.dataset.addTarget);
        const atual = parseInt(input.value, 10) || 0;
        input.value = String(atual + parseInt(addChip.dataset.add, 10));
        atualizarPreviewFornada();
        return;
      }

      const editBtn = e.target.closest("[data-edit-fornada]");
      if (editBtn) {
        iniciarEdicaoFornada(parseInt(editBtn.dataset.editFornada, 10));
        return;
      }

      const delBtn = e.target.closest("[data-del-fornada]");
      if (delBtn) {
        excluirFornadaIndividual(parseInt(delBtn.dataset.delFornada, 10));
      }
    });

    document.getElementById("btn-confirmar-fornada").addEventListener("click", salvarFornadaModal);
    document.getElementById("btn-cancelar-edicao-fornada").addEventListener("click", cancelarEdicaoFornada);
    document.getElementById("btn-zerar-produto").addEventListener("click", zerarProdutoNoDia);
    document.getElementById("btn-remover-do-dia").addEventListener("click", () => {
      if (state.itemModalAtual) {
        removerProdutoDiretoDoDia(state.itemModalAtual.produto.id);
      }
    });

    // Catálogo
    document.getElementById("input-busca-catalogo").addEventListener("input", (e) => {
      state.buscaCatalogo = e.target.value;
      renderListaCatalogo();
    });
    document.getElementById("chk-inativos").addEventListener("change", (e) => {
      state.incluirInativos = e.target.checked;
      renderListaCatalogo();
    });
    document.getElementById("btn-novo-produto").addEventListener("click", () => abrirModalProduto(null));
    document.getElementById("lista-catalogo").addEventListener("click", (e) => {
      const card = e.target.closest("[data-edit-prod]");
      if (card) abrirModalProduto(card.dataset.editProd);
    });
    document.getElementById("prod-modo-tela").addEventListener("click", () => definirModoProdutoModal("tela"));
    document.getElementById("prod-modo-unidade").addEventListener("click", () => definirModoProdutoModal("unidade"));
    document.getElementById("form-produto").addEventListener("submit", salvarProdutoModal);
    document.getElementById("btn-excluir-produto-catalogo").addEventListener("click", excluirProdutoDoCatalogo);

    // Foto do produto (upload e remoção no modal do Catálogo)
    const prodFotoInput = document.getElementById("prod-foto-input");
    document.getElementById("btn-escolher-foto-prod").addEventListener("click", () => prodFotoInput.click());
    prodFotoInput.addEventListener("change", (e) => {
      const arq = e.target.files?.[0];
      if (!arq) return;
      if (state.prodFotoPreviewObjectUrl) {
        URL.revokeObjectURL(state.prodFotoPreviewObjectUrl);
      }
      state.prodFotoArquivoPendente = arq;
      state.prodRemoverFotoPendente = false;
      state.prodFotoPreviewObjectUrl = URL.createObjectURL(arq);
      atualizarPreviewFotoProduto(state.prodFotoPreviewObjectUrl);
    });
    document.getElementById("btn-remover-foto-prod").addEventListener("click", () => {
      if (state.prodFotoPreviewObjectUrl) {
        URL.revokeObjectURL(state.prodFotoPreviewObjectUrl);
        state.prodFotoPreviewObjectUrl = null;
      }
      state.prodFotoArquivoPendente = null;
      state.prodRemoverFotoPendente = true;
      prodFotoInput.value = "";
      atualizarPreviewFotoProduto(null);
    });

    // Encomendas: banner na Produção + sub-abas + filtros + ações rápidas + Empresas Fixas
    document.getElementById("btn-ir-encomendas").addEventListener("click", () => mudarAba("encomendas"));

    document.querySelectorAll("[data-enc-view]").forEach((btn) => {
      btn.addEventListener("click", () => mudarSubtabEncomendas(btn.dataset.encView));
    });
    document.querySelectorAll("[data-enc-filtro]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        state.encFiltro = btn.dataset.encFiltro;
        await carregarAgendaEncomendas();
      });
    });

    document.getElementById("btn-nova-encomenda").addEventListener("click", () => abrirModalEncomenda(null));
    const inputFotoTalao = document.getElementById("input-foto-talao");
    document.getElementById("btn-foto-talao").addEventListener("click", () => inputFotoTalao.click());
    inputFotoTalao.addEventListener("change", (e) => {
      const arq = e.target.files?.[0];
      e.target.value = "";
      if (arq) lerFotoTalaoSelecionado(arq);
    });

    document.querySelectorAll("[data-enc-prio]").forEach((b) => {
      b.addEventListener("click", () => definirPrioEncModal(b.dataset.encPrio));
    });
    document.querySelectorAll("[data-enc-pag]").forEach((b) => {
      b.addEventListener("click", () => definirPagEncModal(b.dataset.encPag));
    });
    document.getElementById("btn-add-item-enc").addEventListener("click", () => adicionarLinhaItemEncomenda());
    document.getElementById("enc-itens-container").addEventListener("click", (e) => {
      const btn = e.target.closest(".enc-item-rem");
      if (!btn) return;
      const rows = document.querySelectorAll("#enc-itens-container .enc-item-editor");
      if (rows.length > 1) btn.closest(".enc-item-editor").remove();
    });
    document.getElementById("form-encomenda").addEventListener("submit", salvarEncomendaModal);
    document.getElementById("btn-excluir-enc").addEventListener("click", () => {
      const id = document.getElementById("enc-id").value.trim();
      if (!id) return;
      const btn = document.getElementById("btn-excluir-enc");
      if (!state.confirmarExcluirEncArmado) {
        state.confirmarExcluirEncArmado = true;
        btn.textContent = "Confirmar exclusão?";
        return;
      }
      excluirEncomendaPorId(id);
    });

    document.getElementById("lista-encomendas").addEventListener("click", async (e) => {
      const togglePronta = e.target.closest("[data-enc-toggle-pronta]");
      if (togglePronta) {
        const id = togglePronta.dataset.encTogglePronta;
        const pronta = togglePronta.dataset.pronta === "1";
        await apiFetch(`/api/encomendas/avulsas/${id}/rapido`, {
          method: "PATCH",
          body: JSON.stringify({ pronta }),
        });
        await Promise.all([carregarAgendaEncomendas(), carregarProducao()]);
        showToast(pronta ? "Encomenda marcada como Pronta!" : "Marcada como pendente.", "success");
        return;
      }

      const toggleConc = e.target.closest("[data-enc-toggle-conc]");
      if (toggleConc) {
        const id = toggleConc.dataset.encToggleConc;
        const conc = toggleConc.dataset.conc === "1";
        await apiFetch(`/api/encomendas/avulsas/${id}/rapido`, {
          method: "PATCH",
          body: JSON.stringify({ concluida: conc }),
        });
        await Promise.all([carregarAgendaEncomendas(), carregarProducao()]);
        showToast(conc ? "Encomenda marcada como entregue!" : "Encomenda reaberta.", "success");
        return;
      }

      const pagoBtn = e.target.closest("[data-enc-marcar-pago]");
      if (pagoBtn) {
        const id = pagoBtn.dataset.encMarcarPago;
        await apiFetch(`/api/encomendas/avulsas/${id}/rapido`, {
          method: "PATCH",
          body: JSON.stringify({ status_pagamento: "pago" }),
        });
        await carregarAgendaEncomendas();
        showToast("Pagamento marcado como Pago!", "success");
        return;
      }

      const editBtn = e.target.closest("[data-enc-editar]");
      if (editBtn) {
        const id = parseInt(editBtn.dataset.encEditar, 10);
        const enc = state.agendaEncomendas?.encomendas.find((x) => x.tipo === "avulsa" && x.id === id);
        if (enc) abrirModalEncomenda(enc);
        return;
      }

      const delBtn = e.target.closest("[data-enc-excluir]");
      if (delBtn) {
        const id = delBtn.dataset.encExcluir;
        await excluirEncomendaPorId(id);
        return;
      }

      const recPronta = e.target.closest("[data-rec-pronta]");
      if (recPronta) {
        const empId = recPronta.dataset.recPronta;
        const dt = recPronta.dataset.recData;
        const pronta = recPronta.dataset.pronta === "1";
        await apiFetch(`/api/empresas/${empId}/grade/${dt}`, {
          method: "PUT",
          body: JSON.stringify({ pronta }),
        });
        await Promise.all([carregarAgendaEncomendas(), carregarProducao()]);
        showToast(pronta ? "Entrega da empresa marcada como Pronta!" : "Marcada como pendente.", "success");
        return;
      }

      const recConc = e.target.closest("[data-rec-conc]");
      if (recConc) {
        const empId = recConc.dataset.recConc;
        const dt = recConc.dataset.recData;
        const conc = recConc.dataset.conc === "1";
        await apiFetch(`/api/empresas/${empId}/grade/${dt}`, {
          method: "PUT",
          body: JSON.stringify({ concluida: conc }),
        });
        await Promise.all([carregarAgendaEncomendas(), carregarProducao()]);
        showToast(conc ? "Entrega da empresa concluída!" : "Entrega reaberta.", "success");
        return;
      }

      const recGrade = e.target.closest("[data-rec-abrir-grade]");
      if (recGrade) {
        state.empresaSelecionadaId = parseInt(recGrade.dataset.recAbrirGrade, 10);
        await mudarSubtabEncomendas("empresas");
      }
    });

    // Empresas Fixas + Grade Mensal
    document.getElementById("btn-nova-empresa").addEventListener("click", () => abrirModalEmpresa(null));
    document.querySelectorAll("[data-emp-prio]").forEach((b) => {
      b.addEventListener("click", () => definirPrioEmpModal(b.dataset.empPrio));
    });
    document.getElementById("form-empresa").addEventListener("submit", salvarEmpresaModal);
    document.getElementById("btn-excluir-empresa").addEventListener("click", async () => {
      const id = document.getElementById("emp-id").value.trim();
      if (!id) return;
      const btn = document.getElementById("btn-excluir-empresa");
      if (!state.confirmarExcluirEmpArmado) {
        state.confirmarExcluirEmpArmado = true;
        btn.textContent = "Confirmar exclusão?";
        return;
      }
      await apiFetch(`/api/empresas/${id}`, { method: "DELETE" });
      fecharModal("modal-empresa");
      await Promise.all([carregarEmpresas(), carregarProducao()]);
      showToast("Empresa excluída.", "success");
    });

    document.getElementById("lista-empresas").addEventListener("click", async (e) => {
      const card = e.target.closest("[data-select-empresa]");
      if (card) {
        const id = parseInt(card.dataset.selectEmpresa, 10);
        await carregarGradeEmpresa(id);
        renderListaEmpresas();
      }
    });

    document.getElementById("btn-editar-empresa-atual").addEventListener("click", () => {
      if (state.gradeEmpresaAtual?.empresa) {
        abrirModalEmpresa(state.gradeEmpresaAtual.empresa);
      }
    });
    document.getElementById("btn-grade-prev-mes").addEventListener("click", async () => {
      state.mesGradeEmpresa = somarMesesISO(state.mesGradeEmpresa, -1);
      if (state.empresaSelecionadaId) await carregarGradeEmpresa(state.empresaSelecionadaId);
    });
    document.getElementById("btn-grade-next-mes").addEventListener("click", async () => {
      state.mesGradeEmpresa = somarMesesISO(state.mesGradeEmpresa, 1);
      if (state.empresaSelecionadaId) await carregarGradeEmpresa(state.empresaSelecionadaId);
    });

    const inputFotoCron = document.getElementById("input-foto-cronograma");
    document.getElementById("btn-foto-cronograma").addEventListener("click", () => inputFotoCron.click());
    inputFotoCron.addEventListener("change", (e) => {
      const arq = e.target.files?.[0];
      e.target.value = "";
      if (arq) lerFotoCronogramaSelecionado(arq);
    });

    document.getElementById("grid-grade-empresa").addEventListener("click", (e) => {
      const cell = e.target.closest("[data-grade-dia]");
      if (cell) abrirModalDiaGrade(cell.dataset.gradeDia, cell.dataset.gradeLabel);
    });
    document.querySelectorAll("[data-grade-qtd]").forEach((b) => {
      b.addEventListener("click", () => {
        document.getElementById("input-dia-grade-qtd").value = b.dataset.gradeQtd;
      });
    });
    document.getElementById("btn-salvar-dia-grade").addEventListener("click", () => {
      const qtd = parseInt(document.getElementById("input-dia-grade-qtd").value, 10);
      if (!qtd || qtd <= 0) {
        showToast("Informe uma quantidade maior que zero.", "error");
        return;
      }
      salvarDiaGrade({ quantidade: qtd, sem_entrega: false });
    });
    document.getElementById("btn-marcar-nao-grade").addEventListener("click", () => {
      salvarDiaGrade({ sem_entrega: true });
    });
    document.getElementById("btn-limpar-dia-grade").addEventListener("click", () => {
      salvarDiaGrade({ limpar: true });
    });

    // Resumo & Estatísticas
    document.querySelectorAll("[data-resumo-view]").forEach((btn) => {
      btn.addEventListener("click", () => mudarSubtabResumo(btn.dataset.resumoView));
    });
    document.getElementById("btn-copiar-resumo").addEventListener("click", copiarResumoTexto);
    document.getElementById("btn-prev-mes").addEventListener("click", async () => {
      state.mesEstatisticas = somarMesesISO(state.mesEstatisticas, -1);
      await carregarEstatisticas();
    });
    document.getElementById("btn-next-mes").addEventListener("click", async () => {
      state.mesEstatisticas = somarMesesISO(state.mesEstatisticas, 1);
      await carregarEstatisticas();
    });
    document.getElementById("heatmap-grid").addEventListener("click", async (e) => {
      const cell = e.target.closest("[data-jump-date]");
      if (!cell) return;
      state.dataSelecionada = cell.dataset.jumpDate;
      await mudarSubtabResumo("dia");
      atualizarCabecalhoData();
    });

    // Aba Bruna (estilo WhatsApp + modal discreto de personalização + foto de perfil)
    document.getElementById("btn-ia-config-discreto").addEventListener("click", abrirModalConfigIA);
    document.getElementById("btn-wa-perfil").addEventListener("click", abrirModalConfigIA);
    document.getElementById("form-ia-config").addEventListener("submit", salvarConfigIA);
    document.getElementById("btn-restaurar-ia-config").addEventListener("click", restaurarConfigIAPadrao);
    document.getElementById("btn-limpar-chat-ia").addEventListener("click", limparConversaIA);

    const iaFotoInput = document.getElementById("ia-foto-perfil-input");
    document.getElementById("btn-escolher-foto-ia").addEventListener("click", () => iaFotoInput.click());
    iaFotoInput.addEventListener("change", (e) => {
      const arq = e.target.files?.[0];
      if (!arq) return;
      if (state.iaFotoPreviewObjectUrl) {
        URL.revokeObjectURL(state.iaFotoPreviewObjectUrl);
      }
      state.iaFotoArquivoPendente = arq;
      state.iaRemoverFotoPendente = false;
      state.iaFotoPreviewObjectUrl = URL.createObjectURL(arq);
      atualizarPreviewFotoIA(state.iaFotoPreviewObjectUrl, document.getElementById("ia-cfg-nome").value);
    });
    document.getElementById("btn-remover-foto-ia").addEventListener("click", () => {
      if (state.iaFotoPreviewObjectUrl) {
        URL.revokeObjectURL(state.iaFotoPreviewObjectUrl);
        state.iaFotoPreviewObjectUrl = null;
      }
      state.iaFotoArquivoPendente = null;
      state.iaRemoverFotoPendente = true;
      iaFotoInput.value = "";
      atualizarPreviewFotoIA(null, document.getElementById("ia-cfg-nome").value);
    });

    const horaInicial = document.getElementById("ia-saudacao-hora");
    if (horaInicial) horaInicial.textContent = horaAtualCurta();

    document.querySelectorAll("[data-ia-prompt]").forEach((btn) => {
      btn.addEventListener("click", () => enviarMensagemIA(btn.dataset.iaPrompt));
    });
    document.getElementById("form-ia-chat").addEventListener("submit", (e) => {
      e.preventDefault();
      enviarMensagemIA(document.getElementById("input-ia-msg").value);
    });
    document.getElementById("ia-chat-log").addEventListener("click", async (e) => {
      const undoBtn = e.target.closest("[data-chat-undo]");
      if (!undoBtn) return;
      const ok = await executarUndo(undoBtn.dataset.chatUndo);
      if (ok) {
        undoBtn.textContent = "✓ Ação desfeita";
        undoBtn.disabled = true;
      }
    });

    // Fechar modais
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => fecharModal(btn.dataset.closeModal));
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) fecharModal(backdrop.id);
      });
    });
  }

  async function init() {
    registrarEventos();
    aplicarPerfilNaInterface();
    atualizarCabecalhoData();
    try {
      await Promise.all([
        carregarConfigSistema(),
        carregarCatalogo(),
        carregarProducao(),
        carregarConfigIA(),
      ]);
    } catch (err) {
      showToast(err.message || "Falha ao carregar dados iniciais.", "error");
    }
    setInterval(verificarAlarmeRelogio, 15000);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
