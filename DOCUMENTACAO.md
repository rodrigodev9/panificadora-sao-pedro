# Documentação Viva — Sistema Panificadora São Pedro

> **Regra Obrigatória (`.agent/rules/documentacao.md`):** Leia este documento antes de qualquer alteração de código e atualize-o ao concluir qualquer implementação, tela ou correção.

---

## 1. Identidade Visual Oficial — Panificadora São Pedro

A interface aplica estritamente a paleta artesanal da Panificadora São Pedro, com alto contraste e conforto visual durante o turno:

| Função | Nome | Hex | Uso na Interface |
| :--- | :--- | :--- | :--- |
| Fundo principal da tela | **Creme Baunilha** | `#F6E8D5` | Background geral das telas e áreas de leitura |
| Superfícies / Cards / Destaques suaves | **Dourado Trigo** | `#F0D3A5` | Cards, modais, cabeçalhos suaves e chips selecionáveis |
| Botões principais / Ações | **Caramelo Assado** | `#C58F43` | Botões de ação primária, aba ativa e controles principais |
| Textos / Cabeçalhos / Bordas de contraste | **Café Torrado** | `#1E1610` | Tipografia principal, ícones, títulos e bordas nítidas |
| Confirmações / Status "Pago" | **Verde Oliva** | `#68794A` | Badges "Pago", confirmações de salvamento e itens concluídos |

---

## 2. Arquitetura e Uso

- **Experiência:** Web App / PWA **mobile-first** com botões grandes e ergonômicos para uso rápido com uma mão no celular durante o turno na padaria.
- **Backend:** Python 3 com **FastAPI** + **Uvicorn** (`0.0.0.0:8000`) em `src/app.py`, servindo API REST JSON e os arquivos estáticos da interface (`src/static/`).
- **Banco de Dados:** **SQLite local** em `dados/padaria.db` (modo WAL, chaves estrangeiras ativas), inicializado automaticamente com os **59 produtos** de `dados/catalogo_base.json`.
- **Backups Rotativos:** Cópias diárias automáticas e seguras (via API `sqlite3.Connection.backup`) em `backups/padaria_AAAA-MM-DD.db`, com retenção rotativa dos últimos **30 dias**.
- **Segredos e Credenciais:** Chave `GEMINI_API_KEY` armazenada exclusivamente no arquivo `.env` local (bloqueado pelo `.gitignore`), nunca versionada no repositório.

### Como Executar o Servidor Local
```bash
.venv/bin/python src/app.py
```
- **Acesso local:** `http://localhost:8000`
- **Acesso no celular (mesma rede Wi-Fi):** `http://192.168.1.68:8000` (ou o IP local atual da máquina)

---

## 3. Escopo Funcional por Módulo

### Módulo 1 — Produção Diária (Sem Kg) *(Implementado na Etapa 1)*
- **Contagem exclusivamente em unidades e telas (zero uso de kg, ignorando insumos como trigo).**
- **Seleção rápida dos produtos do dia:** toque manual direto no catálogo (**59 itens** mapeados da folha impressa) ou usando a câmera com IA (Etapa 4) como atalho para marcar automaticamente os itens riscados na folha.
- **Lançamento ao clicar em um produto do dia:**
  - **Por Telas:** `qtd_telas × unidades_por_tela` (puxando o padrão salvo no cadastro ou definindo na hora, com opção de **salvar como novo padrão** + campo opcional para **`+ soltos`** e preview em tempo real).
  - **Unidade Direta:** lançamento rápido direto em unidades com botões de incremento.
- **Soma automática de fornadas:** novas fornadas lançadas no mesmo dia somam automaticamente ao total já registrado do item, mantendo opção de **editar**, **excluir** ou **zerar** em caso de erro.
- **Catálogo e Resumo:** busca, filtro por categoria, edição rápida de `modo_padrao`, `unidades_por_tela` fixas, cadastro de novos produtos e aba **Resumo** consolidada (unidades e telas por produto) com botão **"Copiar Resumo"**.

### Módulo 2 — Encomendas (Cruzando Avulsas + Empresas) *(Etapa 2)*
- **Talão Avulso:** cadastro manual ou por foto do talão padrão da padaria com:
  - `Nome`, `Endereço`, `Telefone`, `Data`, `Horário`, `Produtos / Quantidades`, `Valor total`, `Valor de entrada` e `Status de pagamento` (`Pago`, `Entrada paga` ou `Pagar na retirada`).
- **Cronograma Recorrente de Empresa (ex.: Tindolelé):**
  - Cadastro único do cliente fixo com **produto padrão** e **horário padrão**;
  - Preenchimento apenas da **grade dos dias do mês** (quantidade inteira ou `NÃO`) via foto do bilhete ou toque direto.
- **Visão unificada do dia:** cruzamento automático das encomendas avulsas e da cota diária das empresas recorrentes diretamente na tela inicial do dia.

### Módulo 3 — Estatísticas e Raio-X de Saída *(Etapa 3)*
- **Mapa de calor da produção:** calendário mensal de intensidade produtiva;
- **Volume acumulado por dia da semana** (Segunda a Domingo);
- **Ranking de saída por produto** e **tendência** (*subindo*, *estável* ou *caindo*);
- **Frequência no mês** (quantos dias cada produto foi produzido);
- **Divisão Balcão vs. Encomenda**;
- **Média histórica para o dia da semana atual** (apoio ao planejamento da produção do dia).

### Camada de IA — Gemini API *(Etapa 4)*
- **Stack prevista:** SDK oficial `google-genai`, `python-dotenv` (carregando `GEMINI_API_KEY` do `.env`) e `Pillow` (`PIL.Image`), utilizando o modelo **`gemini-2.5-flash`**.
- **Leitura de fotos:** folha de produção (`LISTA DE PROD-PADARIA`), talão avulso e grade mensal recorrente, extraindo itens/quantidades em JSON estruturado com revisão e **correção em 1 toque**.
- **Execução de comandos no sistema:** comandos por texto/voz (ex.: lançar fornada, marcar encomenda como paga) sempre acompanhados de botão **Desfazer**.
- **Cálculos rápidos sob demanda:** contas pontuais fora do cadastro fixo (ex.: converter unidades em peso total a partir do peso unitário informado na pergunta, como *"Quanto pesa 1.000 pães de 80g no total?"*, sem nunca misturar kg no registro de produção).

---

## 4. Estrutura Técnica Atual (Etapa 1)

### Tabelas SQLite (`dados/padaria.db`)
- **`produtos`**: `id` (PK), `nome`, `categoria`, `modo_padrao` (`'tela' | 'unidade'`), `unidades_por_tela` (nullable), `ativo`, `ordem`, `criado_em`, `atualizado_em` — populada automaticamente com os 59 itens de `dados/catalogo_base.json`.
- **`producao_diaria`**: `id` (PK), `data` (`AAAA-MM-DD`), `produto_id` (FK), `qtd_telas`, `un_por_tela`, `qtd_soltos`, `total_unidades`, `updated_at` — com **índice único `uq_producao_diaria_data_produto (data, produto_id)`** para consolidar e somar automaticamente as fornadas do mesmo dia.
- **`fornadas`**: `id` (PK), `data`, `produto_id` (FK), `modo`, `qtd_telas`, `unidades_por_tela`, `soltos`, `total_unidades`, `origem` (`'balcao' | 'encomenda'`), `criado_em` — histórico detalhado de cada fornada sincronizado automaticamente com `producao_diaria`.

### Endpoints REST (`src/app.py`)
- `GET /` — Interface Web App / PWA (`src/static/index.html`)
- `GET /manifest.json` — Manifesto PWA
- `GET /api/health` — Status do servidor
- `GET /api/produtos` | `POST /api/produtos` | `PUT /api/produtos/{produto_id}` — Gestão do catálogo
- `GET /api/producao/{data}` — Produtos selecionados, totais e histórico de fornadas do dia
- `POST /api/producao/{data}/selecao/toggle` — Marcar/desmarcar produto do dia em 1 toque
- `POST /api/producao/{data}/fornadas` — Lançar e somar nova fornada (com opção de salvar padrão de tela)
- `PUT /api/fornadas/{fornada_id}` | `DELETE /api/fornadas/{fornada_id}` — Editar ou remover fornada específica
- `DELETE /api/producao/{data}/produtos/{produto_id}/fornadas` — Zerar fornadas de um produto no dia
- `GET /api/resumo/{data}` — Consolidado diário e texto pronto para cópia
- `GET /api/backups` — Lista de backups diários em `backups/`

---

## 5. Checklist de Implementação

- [x] **Etapa 1 — Motor de Produção + Banco SQLite + Interface Mobile-First (Produção, Catálogo e Resumo):**
  - [x] Backend Python 3 (`src/app.py`) com FastAPI/Uvicorn rodando em `0.0.0.0:8000`
  - [x] SQLite local (`dados/padaria.db`) com importação automática dos 59 produtos de `dados/catalogo_base.json`
  - [x] Backups diários rotativos automáticos em `backups/` (retenção de 30 dias)
  - [x] Interface mobile-first (`src/static/index.html`, `styles.css`, `app.js`, `manifest.json`) com 3 abas fixas: **Produção**, **Catálogo** e **Resumo**
- [ ] **Etapa 2 — Encomendas (Talão Avulso + Cronograma Recorrente de Empresas):**
  - [ ] Cadastro e gestão de Talões Avulsos (`Pago`, `Entrada paga`, `Pagar na retirada`)
  - [ ] Cadastro único e grade mensal de Cronogramas Recorrentes (ex.: Tindolelé)
  - [ ] Visão unificada cruzando avulsas + empresas na tela inicial do dia
- [ ] **Etapa 3 — Estatísticas e Mapa de Calor:**
  - [ ] Mapa de calor mensal, volume por dia da semana, ranking e tendência (*subindo*, *estável*, *caindo*), frequência mensal, Balcão vs. Encomenda e média histórica do dia da semana
- [ ] **Etapa 4 — Integração Gemini API (leitura de fotos, comandos e cálculos sob demanda):**
  - [ ] Configuração do cliente `google-genai` (`gemini-2.5-flash`) lendo `GEMINI_API_KEY` do `.env`
  - [ ] Leitura de fotos (folha de produção, talão avulso e grade mensal) com correção em 1 toque
  - [ ] Execução de comandos por texto/voz com botão Desfazer
  - [ ] Cálculos rápidos sob demanda

---

## 6. Mapa de Arquivos

```text
Projeto Padaria/
├── .agent/
│   └── rules/
│       └── documentacao.md          # Regra permanente obrigatória (always_on)
├── .env                             # Chave local GEMINI_API_KEY (ignorado no Git)
├── .env.example                     # Modelo seguro de variáveis de ambiente
├── .gitignore                       # Bloqueia referencias/, .env, padaria.db, backups/, .venv/ e temporários
├── .venv/                           # Ambiente virtual Python (ignorado no Git)
├── DOCUMENTACAO.md                  # Documento vivo do projeto
├── requirements.txt                 # Dependências Python (fastapi, uvicorn, python-multipart)
├── backups/                         # Backups diários rotativos do SQLite (ignorado no Git)
│   └── padaria_2026-12-03.db
├── dados/
│   ├── catalogo_base.json           # Catálogo base com os 59 produtos
│   └── padaria.db                   # Banco SQLite local (ignorado no Git)
├── referencias/
│   ├── formularios/                 # Fotos reais dos formulários (ignorado no Git)
│   └── identidade/                  # Referências de identidade visual (ignorado no Git)
└── src/
    ├── app.py                       # Backend FastAPI + SQLite + backups automáticos (0.0.0.0:8000)
    └── static/
        ├── index.html               # Estrutura mobile-first com 3 abas e modais rápidos
        ├── styles.css               # Estilos com a paleta oficial Panificadora São Pedro
        ├── app.js                   # Lógica de Produção, Catálogo, Resumo e cópia de texto
        └── manifest.json            # Manifesto PWA
```

---

## 7. Histórico de Alterações (Changelog)

### 2026-12-03 — Versionamento Git + Etapa 1 Consolidada (`producao_diaria`)
- Repositório Git inicializado na branch `main` com `.gitignore` auditado e primeiro commit base (`chore: estrutura inicial, catalogo base e documentacao viva`).
- Adicionado `python-multipart` em `requirements.txt` e instalado no `.venv`.
- Banco SQLite (`dados/padaria.db`) alinhado com a tabela `producao_diaria` (`id`, `data`, `produto_id`, `qtd_telas`, `un_por_tela`, `qtd_soltos`, `total_unidades`, `updated_at`) e índice único `(data, produto_id)`, sincronizada automaticamente com o histórico de `fornadas`.
- Validados ponta a ponta todos os fluxos da Etapa 1 (API REST, banco SQLite, backups diários rotativos em `backups/` e interface mobile-first com 3 abas).
- Commit da Etapa 1: `feat(etapa-1): motor de producao diaria, banco sqlite e interface mobile-first`.

### 2026-12-03 — Consolidação Final do Escopo + Configuração do `.env` (Gemini API)
- Consolidado em `DOCUMENTACAO.md` o escopo completo de todos os módulos:
  - Status de pagamento do Talão Avulso (*Pago*, *Entrada paga*, *Pagar na retirada*);
  - Indicadores de tendência (*subindo*, *estável*, *caindo*) e Raio-X de Saída;
  - Especificação técnica da Camada de IA com `google-genai` (`gemini-2.5-flash`), `python-dotenv` e `Pillow`.
- Criados `.env` (protegido no `.gitignore`, contendo `GEMINI_API_KEY`) e `.env.example`.
- Confirmada limpeza total de rascunhos visuais e manutenção ativa de `.agent/rules/documentacao.md`.

### 2026-12-03 — Reset Funcional e Conclusão da Etapa 1
- Limpeza completa do workspace preservando `referencias/` e `dados/catalogo_base.json`; atualização de `.gitignore`, `.agent/rules/documentacao.md` e reescrita limpa de `DOCUMENTACAO.md`.
- Implementação completa da **Etapa 1** (`src/app.py`, `dados/padaria.db`, `backups/` e interface mobile-first em `src/static/`).
