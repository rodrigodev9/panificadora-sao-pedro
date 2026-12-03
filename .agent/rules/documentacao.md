---
trigger: always_on
description: Regra permanente obrigatória de leitura e atualização do documento vivo DOCUMENTACAO.md em toda tarefa no projeto Panificadora São Pedro.
---

# Regra Permanente — Documento Vivo (`DOCUMENTACAO.md`)

Esta regra é **obrigatória** em todas as interações e tarefas executadas neste workspace (`/home/rodrigo/Documentos/Projeto Padaria`).

## 1. ANTES de escrever ou alterar qualquer código
- **Leia obrigatoriamente `DOCUMENTACAO.md`** antes de criar arquivos, editar código, propor telas ou modificar estruturas de dados.
- Respeite rigorosamente tudo o que está definido em `DOCUMENTACAO.md`, incluindo:
  - **Identidade Visual e Paleta de Cores** da Panificadora São Pedro (`#F6E8D5`, `#F0D3A5`, `#C58F43`, `#1E1610`, `#68794A`).
  - **Regras de Negócio de Produção**: contagem exclusivamente em **unidades** e **telas** (**zero uso de kg**), soma automática de fornadas no mesmo dia, seleção rápida via foto ou toque manual.
  - **Regras de Encomendas**: suporte a **Talão Avulso** e **Cronograma Recorrente de Empresa** (ex.: Tindolelé), com cruzamento na tela inicial do dia.
  - **Arquitetura**: Web App / PWA mobile-first (botões grandes, toque rápido com uma mão), backend em Python 3 (FastAPI) + SQLite local (`dados/padaria.db`) com backups rotativos em `backups/`.
  - **Camada de IA (Gemini API)**: leitura de fotos com correção em 1 toque, execução de comandos com botão Desfazer e cálculos rápidos sob demanda.

## 2. DEPOIS de concluir qualquer alteração, nova tela ou correção
- **Atualize obrigatoriamente `DOCUMENTACAO.md`** antes de finalizar a resposta ao usuário, registrando:
  - O que foi criado, alterado ou corrigido;
  - Quais arquivos foram adicionados ou modificados no **Mapa de Arquivos**;
  - O progresso atualizado no **Checklist de Implementação** e uma nova entrada no **Histórico de Alterações (Changelog)** com data e resumo objetivo.
- **Nunca encerre uma tarefa sem atualizar `DOCUMENTACAO.md`.** Se uma solicitação envolver qualquer criação, edição ou correção no projeto, atualizar `DOCUMENTACAO.md` faz parte da definição de pronto (DoD).
