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
    dataSelecionada: hojeLocalISO(),
    catalogo: [],
    categorias: [],
    producao: null,
    resumo: null,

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
  };

  let toastTimer = null;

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
    const config = {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    const resp = await fetch(url, config);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.detail || "Erro ao comunicar com o servidor.");
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function showToast(msg, tipo = "") {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.className = "toast" + (tipo ? ` toast-${tipo}` : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.classList.add("hidden");
    }, 2600);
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

  async function recarregarAbaAtual() {
    atualizarCabecalhoData();
    if (state.tab === "producao") {
      await carregarProducao();
    } else if (state.tab === "catalogo") {
      await carregarCatalogo();
      renderCatalogo();
    } else if (state.tab === "resumo") {
      await carregarResumo();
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
          <p>Toque em <strong>+ Selecionar Produtos do Dia</strong> para marcar os itens que vão sair na produção.</p>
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

        return `
          <button type="button" class="prod-card ${lancado ? "lancado" : ""}" data-open-fornada="${escapeHtml(p.id)}">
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
        `;
      })
      .join("");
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

        return `
          <button type="button" class="seletor-row ${selecionado ? "selecionado" : ""}" data-toggle-prod="${escapeHtml(p.id)}">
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
      await apiFetch(`/api/producao/${state.dataSelecionada}/selecao/toggle`, {
        method: "POST",
        body: JSON.stringify({ produto_id: produtoId, forcar_remocao: false }),
      });
      await carregarProducao();
    } catch (err) {
      if (err.status === 409) {
        const confirmar = window.confirm(
          "Este produto já tem fornadas lançadas hoje. Deseja removê-lo da lista e zerar as fornadas de hoje?"
        );
        if (!confirmar) return;
        await apiFetch(`/api/producao/${state.dataSelecionada}/selecao/toggle`, {
          method: "POST",
          body: JSON.stringify({ produto_id: produtoId, forcar_remocao: true }),
        });
        await carregarProducao();
        showToast("Produto removido do dia.", "success");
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
    atualizarCabecalhoModalFornada(item);

    // Reseta campos para nova fornada usando modo_padrao do produto
    definirModoFornada(p.modo_padrao || "unidade");
    document.getElementById("input-qtd-telas").value = "1";
    document.getElementById("input-un-por-tela").value = p.unidades_por_tela ?? "";
    document.getElementById("chk-salvar-padrao").checked = p.unidades_por_tela == null;
    document.getElementById("input-soltos").value = "0";
    document.getElementById("input-un-direta").value = "0";

    document.getElementById("banner-edicao-fornada").classList.add("hidden");
    renderHistoricoFornadasModal(item);
    atualizarPreviewFornada();
    abrirModal("modal-fornada");
  }

  function atualizarCabecalhoModalFornada(item) {
    const detalhe = descreverTelasSoltos(item.total_telas, item.total_soltos, item.qtd_fornadas);
    document.getElementById("fornada-acumulado").textContent =
      `Acumulado hoje: ${item.total_unidades} un${detalhe ? ` (${detalhe})` : ""}`;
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
        formulaEl.textContent = "Informe quantas unidades cabem por tela";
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

    btnZerar.textContent = state.confirmarZerarArmado ? "Confirmar zerar?" : "Zerar dia";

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
              <button type="button" class="mini-btn mini-btn-danger" data-del-fornada="${f.id}">✕</button>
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
        showToast("Informe quantas unidades cabem por tela.", "error");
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
        showToast("Fornada atualizada!", "success");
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
        showToast(`+${dados.total_unidades} un somadas em ${item.produto.nome}!`, "success");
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
      showToast("Fornada removida.", "success");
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
      showToast(`Produção de ${item.produto.nome} zerada.`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Renderização e Ações — Aba 2: Catálogo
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

        return `
          <button type="button" class="prod-card ${p.ativo ? "" : "inativo"}" data-edit-prod="${escapeHtml(p.id)}">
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

  function abrirModalProduto(produtoId = null) {
    const titulo = document.getElementById("titulo-modal-produto");
    const idInput = document.getElementById("prod-id");
    const nomeInput = document.getElementById("prod-nome");
    const catInput = document.getElementById("prod-categoria");
    const unTelaInput = document.getElementById("prod-un-tela");
    const ativoInput = document.getElementById("prod-ativo");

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
    } else {
      titulo.textContent = "Novo Produto";
      idInput.value = "";
      nomeInput.value = "";
      catInput.value = state.catCatalogo || state.categorias[0] || "Massas Especiais";
      unTelaInput.value = "";
      ativoInput.checked = true;
      definirModoProdutoModal("unidade");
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
      if (id) {
        await apiFetch(`/api/produtos/${encodeURIComponent(id)}`, {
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
        showToast("Produto atualizado!", "success");
      } else {
        await apiFetch("/api/produtos", {
          method: "POST",
          body: JSON.stringify({
            nome,
            categoria,
            modo_padrao: state.prodModoPadrao,
            unidades_por_tela: unTela,
            ativo,
          }),
        });
        showToast("Produto cadastrado no catálogo!", "success");
      }

      await carregarCatalogo();
      renderCatalogo();
      fecharModal("modal-produto");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Renderização e Ações — Aba 3: Resumo
  // -------------------------------------------------------------------------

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
        return `
          <div class="resumo-row">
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
      showToast("Resumo copiado para a área de transferência!", "success");
      setTimeout(() => {
        btn.classList.remove("btn-success");
        btn.classList.add("btn-primary");
        btn.textContent = "Copiar Resumo";
      }, 1800);
    } else {
      showToast("Não foi possível copiar automaticamente. Copie da prévia abaixo.", "error");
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

    // Produção
    document.getElementById("btn-abrir-seletor").addEventListener("click", abrirSeletorDia);

    document.getElementById("lista-producao").addEventListener("click", (e) => {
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

    // Resumo
    document.getElementById("btn-copiar-resumo").addEventListener("click", copiarResumoTexto);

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
      await Promise.all([carregarCatalogo(), carregarProducao()]);
    } catch (err) {
      showToast(err.message || "Falha ao carregar dados iniciais.", "error");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
