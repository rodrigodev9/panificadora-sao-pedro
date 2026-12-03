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

  // Estado Global
  const state = {
    tab: "producao",
    resumoView: "dia", // "dia" | "estatisticas"
    iaView: "chat",    // "chat" | "config"
    dataSelecionada: hojeLocalISO(),
    mesEstatisticas: hojeLocalISO().slice(0, 7),
    catalogo: [],
    categorias: [],
    producao: null,
    resumo: null,
    estatisticas: null,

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

    // IA
    iaHistorico: [],
    iaEnviando: false,
    iaConfig: {
      nome: "Bruna",
      papel: "Dona da Panificadora São Pedro",
      personalidade: "",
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
  // Carregamento de Dados
  // -------------------------------------------------------------------------

  async function carregarCatalogo() {
    const data = await apiFetch("/api/produtos?incluir_inativos=true");
    state.catalogo = data.produtos || [];
    state.categorias = data.categorias || [];
    atualizarDatalistCategorias();
  }

  async function carregarProducao() {
    state.producao = await apiFetch(`/api/producao/${state.dataSelecionada}`);
    renderProducao();
    if (!document.getElementById("modal-seletor").classList.contains("hidden")) {
      renderSeletor();
    }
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

  function aplicarConfigIANaInterface(cfg, modeloTexto = "") {
    if (!cfg) return;
    state.iaConfig = cfg;
    const nome = cfg.nome || "Bruna";
    const papel = cfg.papel || "Dona da Panificadora São Pedro";

    document.getElementById("nav-ia-label").textContent = nome;
    document.getElementById("input-ia-msg").placeholder = `Fale com ${nome} (ex.: lança 10 sonho G)...`;

    const saudacao = document.getElementById("ia-saudacao-texto");
    if (saudacao) {
      saudacao.innerHTML = papel
        ? `Oi! Eu sou <strong>${escapeHtml(nome)}</strong>, ${escapeHtml(papel)}.`
        : `Oi! Eu sou <strong>${escapeHtml(nome)}</strong>.`;
    }

    document.getElementById("ia-cfg-nome").value = nome;
    document.getElementById("ia-cfg-papel").value = papel;
    document.getElementById("ia-cfg-personalidade").value = cfg.personalidade || "";

    if (modeloTexto) {
      const sub = document.getElementById("ia-status-sub");
      sub.textContent = papel ? `${papel} • ${modeloTexto}` : modeloTexto;
    }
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
    const titulo = document.getElementById("ia-status-titulo");
    const sub = document.getElementById("ia-status-sub");
    try {
      const st = await apiFetch("/api/ia/status");
      if (st.config) {
        aplicarConfigIANaInterface(st.config);
      }
      const nome = state.iaConfig.nome || "Bruna";
      const papel = state.iaConfig.papel || "";
      dot.className = "status-dot " + (st.conectado ? "online" : "offline");
      if (st.conectado) {
        titulo.textContent = `${nome} • Conectada`;
        sub.textContent = papel ? `${papel} • ${st.modelo}` : `Pronta • ${st.modelo}`;
      } else {
        titulo.textContent = `${nome} • Gemini não configurado`;
        sub.textContent = "Verifique GEMINI_API_KEY no arquivo .env";
      }
    } catch (_) {
      dot.className = "status-dot offline";
      titulo.textContent = "Sem conexão com o servidor";
      sub.textContent = "Verifique se o backend está rodando";
    }
  }

  async function mudarSubtabIA(view) {
    state.iaView = view;
    document.getElementById("subtab-ia-chat").classList.toggle("active", view === "chat");
    document.getElementById("subtab-ia-config").classList.toggle("active", view === "config");
    document.getElementById("view-ia-chat").classList.toggle("hidden", view !== "chat");
    document.getElementById("view-ia-config").classList.toggle("hidden", view !== "config");
    if (view === "config") {
      await carregarConfigIA();
    } else {
      await carregarStatusIA();
    }
  }

  async function salvarConfigIA(event) {
    event.preventDefault();
    const nome = document.getElementById("ia-cfg-nome").value.trim();
    const papel = document.getElementById("ia-cfg-papel").value.trim();
    const personalidade = document.getElementById("ia-cfg-personalidade").value.trim();

    if (!nome) {
      showToast("Informe o nome da IA.", "error");
      return;
    }

    try {
      const cfg = await apiFetch("/api/ia/config", {
        method: "PUT",
        body: JSON.stringify({ nome, papel, personalidade }),
      });
      aplicarConfigIANaInterface(cfg);
      state.iaHistorico = [];
      showToast(`Personalidade de ${cfg.nome} salva!`, "success");
      await mudarSubtabIA("chat");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function restaurarConfigIAPadrao() {
    try {
      const cfg = await apiFetch("/api/ia/config/restaurar", { method: "POST" });
      aplicarConfigIANaInterface(cfg);
      state.iaHistorico = [];
      showToast("Personalidade padrão da Bruna restaurada!", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function recarregarAbaAtual() {
    atualizarCabecalhoData();
    if (state.tab === "producao") {
      await carregarProducao();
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
    btnHoje.classList.toggle("hidden", ehHoje || state.tab === "catalogo");
    dateBar.classList.toggle("hidden", state.tab === "catalogo");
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
      `${prod.totais.produtos_lancados}/${prod.totais.produtos_selecionados}`;

    const listaEl = document.getElementById("lista-producao");

    if (!prod.itens.length) {
      listaEl.innerHTML = `
        <div class="empty-state">
          <h3>Nenhum produto selecionado para este dia</h3>
          <p>Toque em <strong>+ Produtos do Dia</strong> ou use <strong>📷 Foto</strong> para marcar os itens da produção.</p>
        </div>
      `;
      return;
    }

    listaEl.innerHTML = prod.itens
      .map((item) => {
        const p = item.produto;
        const lancado = item.total_unidades > 0;
        const tagPadrao =
          p.modo_padrao === "tela"
            ? `<span class="tag tag-tela">${
                p.unidades_por_tela ? `Tela: ${p.unidades_por_tela} un` : "Por Tela"
              }</span>`
            : `<span class="tag">Unidade</span>`;

        const sub = lancado
          ? descreverTelasSoltos(item.total_telas, item.total_soltos, item.qtd_fornadas) ||
            `${item.qtd_fornadas} ${item.qtd_fornadas === 1 ? "fornada" : "fornadas"}`
          : "Toque para lançar";

        const btnMaisTela =
          p.modo_padrao === "tela" && p.unidades_por_tela
            ? `<button type="button" class="quick-plus-btn" data-quick-tela="${escapeHtml(p.id)}" title="Somar +1 tela (${p.unidades_por_tela} un)">+1 tela</button>`
            : "";

        const thumbHtml = p.foto_url
          ? `<img class="prod-thumb" src="${escapeHtml(p.foto_url)}" alt="${escapeHtml(p.nome)}" loading="lazy" />`
          : "";

        return `
          <div class="prod-row-wrap ${lancado ? "lancado" : ""}">
            <button type="button" class="prod-row-main" data-open-fornada="${escapeHtml(p.id)}">
              ${thumbHtml}
              <div class="prod-info">
                <p class="prod-nome">${escapeHtml(p.nome)}</p>
                <div class="prod-meta">
                  <span class="tag">${escapeHtml(p.categoria)}</span>
                  ${tagPadrao}
                </div>
              </div>
              <div class="prod-total-col">
                <span class="qty-badge ${lancado ? "positivo" : ""}">${item.total_unidades} un</span>
                <div class="qty-sub">${escapeHtml(sub)}</div>
              </div>
            </button>
            <div class="prod-row-actions">
              ${btnMaisTela}
              <button type="button" class="quick-del-btn" data-quick-del="${escapeHtml(p.id)}" aria-label="Remover ${escapeHtml(p.nome)} do dia" title="Remover do dia">🗑</button>
            </div>
          </div>
        `;
      })
      .join("");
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
              <button type="button" class="mini-btn mini-btn-danger" data-del-fornada="${f.id}">🗑</button>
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
          : `<span class="prod-thumb-placeholder" aria-hidden="true">📷</span>`;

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
    btnExcluir.textContent = "🗑 Excluir Produto do Catálogo";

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

  function adicionarBolhaChat(role, texto, acoes = [], undoId = null) {
    const log = document.getElementById("ia-chat-log");
    const div = document.createElement("div");
    div.className = `chat-bubble ${role === "user" ? "chat-user" : "chat-ai"}`;

    let html = `<p>${escapeHtml(texto).replace(/\n/g, "<br>")}</p>`;
    if (acoes && acoes.length) {
      const itensHtml = acoes
        .map((a) => `<span class="chat-acao-tag">✓ ${escapeHtml(a)}</span>`)
        .join("");
      const undoHtml = undoId
        ? `<button type="button" class="mini-btn mini-btn-danger" data-chat-undo="${escapeHtml(undoId)}">↩ Desfazer ação</button>`
        : "";
      html += `<div class="chat-acoes-box">${itensHtml}${undoHtml}</div>`;
    }

    div.innerHTML = html;
    log.appendChild(div);
    div.scrollIntoView({ behavior: "smooth", block: "end" });
    return div;
  }

  async function enviarMensagemIA(mensagem) {
    const texto = mensagem.trim();
    if (!texto || state.iaEnviando) return;

    state.iaEnviando = true;
    const input = document.getElementById("input-ia-msg");
    const btn = document.getElementById("btn-ia-enviar");
    input.value = "";
    btn.disabled = true;
    btn.textContent = "...";

    adicionarBolhaChat("user", texto);
    const pensando = adicionarBolhaChat("ai", "Pensando...");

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
        showToast("Comando executado pela IA!", "success", resp.undo_id);
      }
    } catch (err) {
      pensando.remove();
      adicionarBolhaChat("ai", `Erro: ${err.message}`);
      showToast(err.message, "error");
    } finally {
      state.iaEnviando = false;
      btn.disabled = false;
      btn.textContent = "Enviar";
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

    // Aba IA (sub-abas Conversa / Personalizar + Chat)
    document.querySelectorAll("[data-ia-view]").forEach((btn) => {
      btn.addEventListener("click", () => mudarSubtabIA(btn.dataset.iaView));
    });
    document.getElementById("form-ia-config").addEventListener("submit", salvarConfigIA);
    document.getElementById("btn-restaurar-ia-config").addEventListener("click", restaurarConfigIAPadrao);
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
    atualizarCabecalhoData();
    try {
      await Promise.all([carregarCatalogo(), carregarProducao(), carregarConfigIA()]);
    } catch (err) {
      showToast(err.message || "Falha ao carregar dados iniciais.", "error");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
