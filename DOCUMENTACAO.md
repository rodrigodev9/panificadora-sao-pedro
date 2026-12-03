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

- **Experiência:** Web App / PWA **mobile-first** com botões grandes e ergonômicos para uso rápido com uma mão no celular durante o turno na padaria, com **Perfis de Acesso** (**Produção** sem senha com 3 abas operacionais e **Patroa** protegido por PIN com todas as **5 abas**: **Produção**, **Encomendas**, **Catálogo**, **Resumo** e **Bruna**).
- **Backend:** Python 3 com **FastAPI** + **Uvicorn** (`0.0.0.0:${PORT:-8000}`) em `src/app.py`, camada de persistência em `src/db.py`, armazenamento de fotos em `src/storage.py` e módulo de IA em `src/ia.py`, servindo API REST JSON e os arquivos estáticos da interface (`src/static/`).
- **Banco de Dados (Nuvem Gratuita + Alternativa Firestore + Fallback Local):**
  - **Supabase — PostgreSQL via PostgREST HTTPS** (`SupabaseStore` em `src/db.py`, **opção principal 100% gratuita sem cartão de crédito**): ativado automaticamente quando `SUPABASE_URL` e `SUPABASE_SECRET_KEY` (ou a variável legada `SUPABASE_SERVICE_KEY`) estiverem configurados; compatível tanto com as novas chaves `sb_secret_...` (enviadas somente no header `apikey`) quanto com chaves JWT legadas `service_role`; schema completo em `supabase_schema.sql` (com RLS ativado para proteger contra acesso público `anon`).
  - **Firebase Cloud Firestore** (`FirestoreStore` em `src/db.py`, alternativa opcional): ativado quando não houver Supabase e houver credenciais do Firebase (`GOOGLE_APPLICATION_CREDENTIALS`, `FIREBASE_CREDENTIALS_JSON` ou ADC no Cloud Run).
  - **Fallback SQLite local** (`SQLiteStore` em `dados/padaria.db`, modo WAL + backups diários rotativos em `backups/`): usado automaticamente no computador local quando nenhum banco em nuvem estiver configurado.
  - Em todos os bancos, o catálogo inicial de **59 produtos** de `dados/catalogo_base.json` é populado automaticamente caso a tabela/coleção `produtos` esteja vazia, sempre com contagem estrita em **unidades e telas (zero uso de kg)** e armazenando apenas `foto_url` leve (sem binários pesados no banco).
- **Armazenamento de Fotos (`src/storage.py`):**
  - **Supabase Storage** (bucket privado `fotos-produtos` via REST HTTPS) quando `SUPABASE_URL` e `SUPABASE_SERVICE_KEY` estão configurados — servido pelo proxy `/fotos-produtos/{arquivo}` com cache longo;
  - **Firebase Storage** quando `FIREBASE_STORAGE_BUCKET` está configurado;
  - **Fallback local** em `dados/fotos_produtos/` quando rodando sem bucket na nuvem.
- **Deploy em Nuvem Gratuito sem Cartão (Render + Supabase):** pronto para publicação via `render.yaml` + `Dockerfile` (Python 3.12-slim, usuário não-root, fuso `America/Sao_Paulo`, porta dinâmica `$PORT`, health check `/api/health`). Também mantém suporte ao Google Cloud Run via `./deploy_cloudrun.sh`.
- **Segredos e Variáveis de Ambiente (`.env`, bloqueado no `.gitignore`):**
  - `GEMINI_API_KEY` — chave da API do Google Gemini (usada pela Bruna);
  - `SUPABASE_URL` — Project URL do projeto no Supabase (ex.: `https://xxxx.supabase.co`);
  - `SUPABASE_SECRET_KEY` — chave secreta (`sb_secret_...` no novo painel do Supabase; também aceita `SUPABASE_SERVICE_KEY` para a chave legada `service_role`, uso exclusivo no servidor);
  - `SUPABASE_STORAGE_BUCKET` — nome do bucket privado de fotos no Supabase Storage (padrão: `fotos-produtos`);
  - *(Alternativa opcional Firebase)* `FIREBASE_PROJECT_ID`, `FIREBASE_STORAGE_BUCKET`, `GOOGLE_APPLICATION_CREDENTIALS`, `FIREBASE_CREDENTIALS_JSON`, `USE_FIRESTORE`.
  - Arquivos JSON de credenciais (`*firebase-adminsdk*.json`, `serviceAccount*.json`, `credenciais/`, etc.) também estão bloqueados no `.gitignore` e `.dockerignore`.

### Como Executar o Servidor Local
```bash
.venv/bin/python src/app.py
```
- **Acesso local:** `http://localhost:8000`
- **Segurança e Proteção contra Vazamentos:**
  - `.gitignore` e `.dockerignore` reforçados bloqueando `.env`, `*.db`/`*.sqlite*`, `*.pem`/`*.key`/`*.p12`, credenciais JSON, `referencias/`, `backups/`, `dados/fotos_produtos/` e `Logo.png`;
  - Auditoria automática em `scripts/verificar_seguranca.py` conectada ao hook `.git/hooks/pre-commit` para impedir commits com segredos, chaves (`AIza...`, `sb_secret_...`, JWTs, PEM), IPs locais ou arquivos proibidos;
  - Backend blindado em `src/app.py` e `src/db.py`: headers HTTP (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy` e `Cache-Control: no-store` em `/api/*`), comparação segura de PIN (`hmac.compare_digest`) com bloqueio contra força bruta (`HTTP 429` após 5 erros em 5 min), limite de 15 MB em blocos em todos os uploads, sanitização de erros da IA/banco e de `/api/health`, e Swagger/OpenAPI desabilitado automaticamente em produção.
- **Acesso no celular (mesma rede Wi-Fi):** `http://<SEU-IP-LOCAL>:8000` (use o IP local atual da máquina)

---

## 3. Escopo Funcional por Módulo

### Módulo 1 — Produção Diária (Sem Kg) *(Implementado)*
- **Contagem exclusivamente em unidades e telas (zero uso de kg, ignorando insumos como trigo).**
- **Seleção rápida dos produtos do dia:** toque manual direto no catálogo (**59 itens** mapeados da folha impressa) ou botão **📷 Foto** com leitura via IA para marcar automaticamente os itens riscados/anotados na folha.
- **Lançamento simplificado e rápido:**
  - Atalho direto **`+1 tela`** no card do produto quando `unidades_por_tela` já estiver salvo;
  - Modal rápido com auto-seleção numérica, alternador **Por Telas** (`qtd_telas × unidades_por_tela` com chips de atalho `12, 15, 20, 24, 30, 36`, checkbox *"Salvar como padrão deste produto"* e campo `+ Soltos` com preview em tempo real) vs. **Unidade Direta** (`+1, +5, +10, +20, +50`).
- **Exclusão fácil com Desfazer:**
  - Botão **`🗑`** direto em cada card do dia (remove em 1 toque com toast **`Desfazer`** instantâneo);
  - Opções de editar/excluir fornada individual, **Zerar hoje** e **Remover da lista de hoje** dentro do modal;
  - Exclusão de produto disponível também no modal do **Catálogo**.
- **Lista de Conferência e Alarme:** cada item da lista do dia tem checkbox de 1 toque para marcar **Pronto** (`producao_diaria.pronto`). O sistema possui **Alarme de Conferência** configurável (padrão `09:00`, suportando múltiplos horários e som via Web Audio API) que abre o checklist unificado (**Encomendas por horário** no topo + **Lista de Produção do Dia**) com opção **Adiar 10 min**, além de alerta preventivo antes da retirada das encomendas.
- **Perfis de Acesso (`Produção` vs. `Patroa`):** troca rápida no cabeçalho — **Produção** (bancada, sem senha: lista do dia, lançar fornadas, conferência do alarme, ver encomendas por horário e marcar *Pronta / Entregue*, e resumo do dia) e **Patroa** (exclusivo protegido por PIN editável, padrão inicial `1234`: acesso total incluindo Catálogo, Fotos, valores financeiros, Estatísticas/Mapa de Calor, Bruna/IA e configurações).
- **Fotos dos produtos:** cada produto do catálogo pode receber uma foto (tirada na hora pela câmera ou da galeria), otimizada automaticamente para `480×480` JPEG em `dados/fotos_produtos/` e exibida nos cards da **Produção**, **+ Produtos do Dia**, **Catálogo**, **Modal de Fornada** e **Resumo**.

### Módulo 2 — Encomendas (Prioridade Automática por Data e Horário + Empresas Fixas) *(Implementado na aba Encomendas)*
- **Agenda por Data e Horário (`Por Data e Horário`):** prioridade calculada **automaticamente pela data e pelo horário que o cliente combinou pegar** — **atrasadas primeiro**, seguidas de **hoje (horário mais cedo primeiro)**, **amanhã** e **próximos dias**, garantindo que nenhum cliente fique na mão. Suporta dois marcos de 1 toque: **`Pronta`** (produzida e separada na conferência) e **`Entregue`**, além de alerta preventivo no topo do app quando uma entrega está chegando no horário.
- **Talão Avulso (`+ Novo Talão` ou `Ler Talão`):** cadastro manual ou por leitura de foto via Bruna (Gemini) com `Nome`, `Endereço`, `Telefone`, `Data de Retirada`, `Horário de Retirada`, múltiplos `Produtos / Quantidades`, `Valor total`, `Valor de entrada`, `Status de pagamento` (`Pago`, `Entrada paga` ou `Pagar na retirada`) e `Observações`.
- **Cronograma Recorrente de Empresa (`Empresas Fixas` — modelo Tindolelé):** cadastro único do cliente fixo com produto padrão e horário padrão + grade mensal dos dias (`1..31`) aceitando quantidade inteira ou **`NÃO`** (via toque direto ou **`Ler Foto do Bilhete Mensal`**).
- **Visão unificada do dia:** banner automático **"Encomendas do Dia"** no topo da aba **Produção**, cruzando talões avulsos e cotas diárias das empresas recorrentes na data selecionada.

### Módulo 3 — Estatísticas e Raio-X de Saída *(Implementado na aba Resumo)*
Integrado à aba **Resumo** via alternador **Resumo do Dia | Estatísticas**:
- **Resumo do Dia:** consolidado por produto (unidades e telas) + prévia + botão **"Copiar Resumo"**.
- **Mapa de calor da produção:** calendário mensal de intensidade produtiva (tocar em qualquer dia abre aquele dia);
- **Volume acumulado por dia da semana** (gráfico Segunda a Domingo);
- **Média histórica para o dia da semana atual** (total médio + principais produtos esperados);
- **Ranking de saída por produto, frequência no mês e tendência** (*Subindo*, *Estável* ou *Caindo*);
- **Divisão Balcão vs. Encomenda** no mês.

### Camada de IA — Bruna / Gemini API *(Implementado na aba Bruna)*
- **Chat estilo WhatsApp + Personalização discreta (`⚙`):** interface conversacional simulando WhatsApp na paleta oficial da Panificadora São Pedro — cabeçalho com **foto de perfil circular da Bruna**, status dinâmico (*online* / *digitando...*), balões de mensagem com horário e marcação `✓✓`, papel de parede suave e barra inferior arredondada com câmera integrada (`📷`). As opções de personalização (**Foto de Perfil**, **Nome**, **Cargo/Papel**, **Texto de Personalização**, **Restaurar padrão** e **Limpar conversa**) ficam discretas no modal aberto pelo ícone `⚙` ou tocando no perfil da Bruna.
- **Stack:** SDK oficial `google-genai`, `python-dotenv` (`GEMINI_API_KEY` no `.env`) e `Pillow` (`PIL.Image` com correção EXIF), utilizando **`gemini-3.5-flash-lite`** (com fallback automático para `gemini-3.5-flash` / `gemini-2.5-flash-lite`, configurável via `GEMINI_MODEL` no `.env`).
- **Chat conversacional:** status de conexão em tempo real, atalhos rápidos, perguntas sobre a produção do dia e **cálculos rápidos sob demanda** (ex.: converter unidades em peso total a partir do peso unitário informado, sem registrar kg no banco).
- **Comandos operacionais com Desfazer:** lançar/somar fornadas, selecionar, remover ou zerar itens de hoje por linguagem natural, sempre com botão **`Desfazer`** na resposta e no toast.
- **Leitura de fotos (`📷 Foto`):** lê fotos da folha `LISTA DE PROD-PADARIA`, mapeia para os 59 produtos do catálogo e abre checklist de revisão/correção em 1 toque antes de aplicar no dia.

---

## 4. Estrutura Técnica Atual

### Persistência Unificada: Supabase, Cloud Firestore e SQLite (`src/db.py`)
O endpoint `GET /api/health` informa o banco ativo no campo `banco.backend` (`"supabase"`, `"firestore"` ou `"sqlite"`) e o armazenamento de fotos em `storage.modo` (`"supabase-storage"`, `"firebase-storage"` ou `"local"`).

#### Tabelas no Supabase (`supabase_schema.sql`) / Coleções no Firestore / SQLite
- **`produtos/{produto_id}`**: `id`, `nome`, `categoria`, `modo_padrao` (`'tela' | 'unidade'`), `unidades_por_tela` (nullable), `foto_url` (URL/caminho leve opcional), `ativo`, `ordem`, `criado_em`, `atualizado_em`.
- **`producao_diaria/{data}__{produto_id}`**: `id`, `data` (`AAAA-MM-DD`), `produto_id`, `qtd_telas`, `un_por_tela`, `qtd_soltos`, `total_unidades`, `pronto`, `updated_at` — consolida e soma automaticamente as fornadas do mesmo dia em unidades e telas.
- **`fornadas/{fornada_id}`**: `id`, `data`, `produto_id`, `modo`, `qtd_telas`, `unidades_por_tela`, `soltos`, `total_unidades`, `origem` (`'balcao' | 'encomenda'`), `criado_em`.
- **`encomendas_avulsas/{id}`**: `id`, `nome`, `endereco`, `telefone`, `data`, `horario`, `itens` (lista de produtos/quantidades), `valor_total`, `valor_entrada`, `status_pagamento`, `prioridade`, `observacoes`, `pronta`, `concluida`, `criado_em`, `atualizado_em`.
- **`empresas_recorrentes/{id}`**: `id`, `nome`, `produto_id`, `produto_nome`, `horario_padrao`, `prioridade`, `observacoes`, `ativo`, `criado_em`, `atualizado_em`.
- **`cronogramas_diarios/{empresa_id}__{data}`**: `id`, `empresa_id`, `data`, `quantidade`, `sem_entrega` (`true` = `"NÃO"`), `pronta`, `concluida`, `updated_at`.
- **`config/ia`**: `nome`, `papel`, `personalidade`, `foto_url`, `atualizado_em`.
- **`config/sistema`**: `pin_patroa`, `horarios_alarme`, `alarme_ativo`, `alarme_som`, `aviso_antecedencia_min`, `atualizado_em`.

### Endpoints REST (`src/app.py`)
- `GET /` | `GET /manifest.json` | `GET /api/health`
- **Catálogo:** `GET /api/produtos` | `POST /api/produtos` | `PUT /api/produtos/{produto_id}` | `DELETE /api/produtos/{produto_id}` | `POST /api/produtos/{produto_id}/foto` | `DELETE /api/produtos/{produto_id}/foto` | `GET /fotos-produtos/{arquivo}`
- **Produção e Desfazer:**
  - `GET /api/producao/{data}`
  - `POST /api/producao/{data}/selecao/toggle`
  - `DELETE /api/producao/{data}/produtos/{produto_id}` (remoção direta com `undo_id`)
  - `POST /api/producao/{data}/fornadas` | `PUT /api/fornadas/{fornada_id}` | `DELETE /api/fornadas/{fornada_id}`
  - `DELETE /api/producao/{data}/produtos/{produto_id}/fornadas` (zerar item)
  - `PATCH /api/producao/{data}/produtos/{produto_id}/pronto` (marcar/desmarcar pronto na lista)
  - `POST /api/undo/{undo_id}` (desfazer universal em 1 toque)
- **Perfis, Alarme e Conferência:**
  - `GET /api/sistema/config` | `PUT /api/sistema/config`
  - `POST /api/perfil/validar-patroa` | `PUT /api/perfil/alterar-pin`
  - `GET /api/conferencia/{data}` (checklist unificado de encomendas + lista do dia)
- **Resumo, Estatísticas e Backups:**
  - `GET /api/resumo/{data}`
  - `GET /api/estatisticas?mes=AAAA-MM&data_ref=AAAA-MM-DD`
  - `GET /api/backups`
- **Encomendas (Talões + Empresas Fixas):**
  - `GET /api/encomendas/agenda?data_ref=AAAA-MM-DD&filtro=ativas|hoje|urgentes|concluidas` (unificado em ordem de importância)
  - `GET /api/encomendas/dia/{data}` (cruzamento do dia na aba Produção)
  - `POST /api/encomendas/avulsas` | `PUT /api/encomendas/avulsas/{id}` | `PATCH /api/encomendas/avulsas/{id}/rapido` | `DELETE /api/encomendas/avulsas/{id}`
  - `GET /api/empresas` | `POST /api/empresas` | `PUT /api/empresas/{id}` | `DELETE /api/empresas/{id}`
  - `GET /api/empresas/{id}/grade?mes=AAAA-MM` | `PUT /api/empresas/{id}/grade/{data}` | `POST /api/empresas/{id}/grade/lote`
- **IA (Bruna / Gemini):**
  - `GET /api/ia/status`
  - `GET /api/ia/config` | `PUT /api/ia/config` | `POST /api/ia/config/restaurar` | `POST /api/ia/config/foto` | `DELETE /api/ia/config/foto`
  - `POST /api/ia/chat`
  - `POST /api/ia/ler-foto` | `POST /api/ia/aplicar-foto`
  - `POST /api/ia/ler-talao` | `POST /api/ia/ler-cronograma`

---

## 5. Checklist de Implementação

- [x] **Etapa 1 — Motor de Produção + Banco SQLite + Interface Mobile-First (Produção, Catálogo e Resumo):**
  - [x] Backend Python 3 (`src/app.py`) com FastAPI/Uvicorn rodando em `0.0.0.0:8000`
  - [x] SQLite local (`dados/padaria.db`) com importação automática dos 59 produtos de `dados/catalogo_base.json`
  - [x] Backups diários rotativos automáticos em `backups/` (retenção de 30 dias)
  - [x] Interface mobile-first com lançamento rápido (`+1 tela`, atalhos de un/tela), exclusão fácil com Desfazer, Catálogo e Resumo copiável
- [x] **Etapa 2 — Encomendas (Talão Avulso + Cronograma Recorrente de Empresas):**
  - [x] Aba **Encomendas** com ordenação automática por **Ordem de Importância** (pendentes > atrasadas > hoje > prioridade Alta/Normal/Baixa > horário) e filtros rápidos
  - [x] Cadastro e gestão de Talões Avulsos (`Pago`, `Entrada paga`, `Pagar na retirada`) + leitura por foto via Bruna (`POST /api/ia/ler-talao`)
  - [x] Cadastro único e grade mensal de Empresas Fixas (modelo Tindolelé, quantidade ou `NÃO`) + leitura por foto do bilhete (`POST /api/ia/ler-cronograma`)
  - [x] Visão unificada cruzando avulsas + empresas no banner da aba **Produção** e badge de pendentes na barra inferior
- [x] **Etapa 3 — Estatísticas e Mapa de Calor:**
  - [x] Mapa de calor mensal clicável, volume por dia da semana, média histórica do dia da semana atual, ranking + frequência mensal + tendência (*Subindo*, *Estável*, *Caindo*) e divisão Balcão vs. Encomenda
- [x] **Etapa 4 — Integração Gemini API (leitura de fotos, comandos e cálculos sob demanda):**
  - [x] Cliente `google-genai` (`gemini-3.5-flash-lite` + fallback) lendo `GEMINI_API_KEY` do `.env`
  - [x] Aba **IA** para conversa, cálculos rápidos e comandos no sistema com botão **Desfazer**
  - [x] Leitura de fotos (folha de produção, talão avulso e grade mensal recorrente) com revisão e correção em 1 toque

---

## 6. Mapa de Arquivos

```text
Projeto Padaria/
├── .agent/
│   └── rules/
│       └── documentacao.md          # Regra permanente obrigatória (always_on)
├── .dockerignore                    # Bloqueia segredos, fotos privadas, banco local e .venv na imagem Docker
├── .env                             # Chave local GEMINI_API_KEY e config Firebase (ignorado no Git)
├── .env.example                     # Modelo seguro de variáveis de ambiente
├── .gitignore                       # Bloqueia referencias/, .env, JSONs de credenciais Firebase, padaria.db, backups/, .venv/
├── .venv/                           # Ambiente virtual Python (ignorado no Git)
├── DOCUMENTACAO.md                  # Documento vivo do projeto
├── Dockerfile                       # Imagem leve Python 3.12-slim pronta para Render / Cloud Run (TZ São Paulo)
├── render.yaml                      # Blueprint de deploy 100% gratuito no Render (Docker + /api/health)
├── supabase_schema.sql              # Esquema PostgreSQL + RLS + bucket fotos-produtos no Supabase
├── deploy_cloudrun.sh               # Script opcional de deploy para Google Cloud Run (São Paulo)
├── requirements.txt                 # Dependências Python (fastapi, uvicorn, httpx, python-multipart, google-genai, python-dotenv, pillow, firebase-admin)
├── backups/                         # Backups diários rotativos do SQLite (ignorado no Git)
├── dados/
│   ├── catalogo_base.json           # Catálogo base com os 59 produtos
│   ├── fotos_produtos/              # Fotos otimizadas dos produtos — fallback local (ignorado no Git)
│   └── padaria.db                   # Banco SQLite local de fallback (ignorado no Git)
├── referencias/
│   ├── formularios/                 # Fotos reais dos formulários (ignorado no Git)
│   └── identidade/                  # Referências de identidade visual (ignorado no Git)
├── scripts/
│   └── verificar_seguranca.py       # Auditor de segredos e arquivos proibidos (usado pelo hook pre-commit)
└── src/
    ├── app.py                       # Backend FastAPI (rotas REST, proxy de fotos, porta dinâmica PORT)
    ├── db.py                        # Camada de persistência: Supabase (PostgREST HTTPS) -> Firestore -> fallback SQLite
    ├── storage.py                   # Armazenamento de fotos: Supabase Storage -> Firebase Storage -> fallback pasta local
    ├── ia.py                        # Integração Gemini API (chat, comandos JSON e leitura de fotos)
    └── static/
        ├── index.html               # Interface mobile-first com 5 abas e logo oficial
        ├── styles.css               # Estilos com a paleta oficial Panificadora São Pedro
        ├── app.js                   # Lógica de Produção, Encomendas, Catálogo, Resumo/Estatísticas e Bruna
        ├── logo.png                 # Logo oficial Panificadora São Pedro otimizada (Café Torrado, fundo transparente)
        ├── icon-192.png             # Ícone PWA 192×192 na paleta oficial
        ├── icon-512.png             # Ícone PWA 512×512 na paleta oficial
        └── manifest.json            # Manifesto PWA com ícones oficiais
```

---

## 7. Histórico de Alterações (Changelog)

### 2026-12-03 — Blindagem de Segurança e Proteção contra Vazamentos no Git
- Auditado todo o histórico Git e removido IP de rede local de `DOCUMENTACAO.md`, além de ajustado placeholder em `.env.example` para evitar falsos positivos no GitHub Secret Scanning.
- Reforçados `.gitignore` e `.dockerignore` bloqueando certificados (`*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`), qualquer banco SQLite (`*.db`, `*.sqlite*`), `Logo.png` e pastas temporárias.
- Criado auditor `scripts/verificar_seguranca.py` e instalado hook automático `.git/hooks/pre-commit` que bloqueia commits contendo arquivos sensíveis ou padrões de chaves/segredos (`AIza...`, `sb_secret_...`, JWTs, chaves PEM, tokens GitHub e IPs locais).
- Blindado o backend (`src/app.py` e `src/db.py`) com headers HTTP de segurança + `Cache-Control: no-store` nas rotas `/api/*`, comparação segura de PIN (`hmac.compare_digest`) + proteção contra força bruta (`429` após 5 erros), leitura em blocos limitada a 15 MB (`413`) em todos os uploads, sanitização de `/api/health` e erros da IA/Supabase, e desativação automática de `/docs`/`/openapi.json` em produção.

### 2026-12-03 — Suporte Completo ao Supabase (Banco + Storage) e Deploy Gratuito no Render (Sem Cartão)
- Criado `supabase_schema.sql` com as 8 tabelas PostgreSQL equivalentes (`produtos`, `producao_diaria`, `fornadas`, `encomendas_avulsas`, `empresas_recorrentes`, `cronogramas_diarios`, `config_ia`, `config_sistema`), Row Level Security (RLS) ativado contra acesso público `anon` e criação automática do bucket privado `fotos-produtos`.
- Implementado `SupabaseStore` em `src/db.py` via PostgREST HTTPS (`httpx`), priorizando automaticamente **Supabase -> Cloud Firestore -> SQLite local**, com suporte tanto às novas chaves **`SUPABASE_SECRET_KEY` (`sb_secret_...`, header `apikey`)** quanto às legadas `SUPABASE_SERVICE_KEY` (`service_role` JWT), carga inicial dos 59 produtos, soma de fornadas em unidades e telas (zero kg), Desfazer, encomendas/empresas, estatísticas e configurações de IA/Alarme/PIN.
- Adicionado suporte ao **Supabase Storage** em `src/storage.py` (upload/leitura/remoção HTTPS no bucket privado `fotos-produtos`, compatível com `sb_secret_...` e `service_role`), mantendo fallback para Firebase Storage e pasta local.
- Criado `render.yaml` para deploy 100% gratuito no Render (`runtime: docker`, `plan: free`, `healthCheckPath: /api/health`), adicionado `httpx` explícito em `requirements.txt` e atualizado `.env.example`.

### 2026-12-03 — Deploy Google Cloud Run + Firebase Storage para Fotos
- Criados `Dockerfile` (Python 3.12-slim, fuso `America/Sao_Paulo`, porta dinâmica `$PORT`, usuário não-root), `.dockerignore` e `deploy_cloudrun.sh` (deploy em `southamerica-east1` — São Paulo).
- Adicionado suporte a **Application Default Credentials (ADC)** em `src/db.py` para autenticação automática no Firestore ao rodar no Google Cloud Run sem precisar de arquivo JSON.
- Criado `src/storage.py` integrando fotos dos produtos e da Bruna ao **Firebase Storage** (`FIREBASE_STORAGE_BUCKET`) com entrega cacheável em `/fotos-produtos/{arquivo}` (mantendo o bucket privado) e fallback local automático em `dados/fotos_produtos/`.

### 2026-12-03 — Persistência no Firebase Cloud Firestore com Fallback Automático para SQLite
- Adicionado `firebase-admin` em `requirements.txt` e instalado no `.venv`.
- Reforçado `.gitignore` bloqueando credenciais JSON do Firebase (`*firebase-adminsdk*.json`, `serviceAccount*.json`, `credenciais/`, etc.) e documentadas todas as variáveis em `.env.example` (`GEMINI_API_KEY`, `FIREBASE_PROJECT_ID`, `GOOGLE_APPLICATION_CREDENTIALS`, `FIREBASE_CREDENTIALS_JSON`).
- Criada camada de persistência unificada em `src/db.py` (`FirestoreStore` + fallback automático `SQLiteStore`), cobrindo catálogo (com carga inicial automática de `dados/catalogo_base.json` e `foto_url` leve), produção diária somando fornadas em unidades e telas (zero kg), desfazer, encomendas/empresas/grade mensal, estatísticas e configurações de IA/alarme/PIN.
- Refatorado `src/app.py` para operar de forma transparente sobre `src/db.py`, expondo o banco ativo em `GET /api/health`.

### 2026-12-03 — Perfis de Acesso (Produção / Patroa), Lista com Alarme de Conferência e Entregas por Horário
- Adicionados **Perfis de Acesso** com troca rápida no cabeçalho: **Produção** (bancada, 3 abas operacionais, sem valores financeiros ou exclusões) e **Patroa** (exclusivo protegido por PIN editável em `config_sistema`, padrão inicial `1234`, acesso completo).
- Transformada a aba **Produção** em **Lista de Conferência do Dia** com checkbox de 1 toque (`producao_diaria.pronto`) e barra de **Alarme de Conferência** configurável (horários múltiplos, padrão `09:00`, som via Web Audio API, soneca de 10 min e modal unificado priorizando Encomendas no topo).
- Atualizada a prioridade das **Encomendas** para ser definida **automaticamente pela Data e Horário de retirada** (atrasadas primeiro, depois cronologicamente), adicionando status **Pronta** vs **Entregue** (`pronta` em `encomendas_avulsas` e `cronogramas_diarios`) e banner de alerta preventivo antes do horário do cliente.

### 2026-12-03 — Logo Oficial Panificadora São Pedro + Polimento Visual com Ícones SVG
- Aplicada a logo oficial (`Logo.png`, arquivada também em `referencias/identidade/Logo.png`):
  - Gerada versão otimizada transparente em Café Torrado (`src/static/logo.png`) aplicada no cabeçalho fixo do app.
  - Gerados ícones PWA e favicon oficiais (`src/static/icon-192.png` e `src/static/icon-512.png`) integrados em `index.html` e `manifest.json`.
- Substituídos todos os emojis brutos de câmera, lixeira, pagamento e prioridades por ícones vetoriais SVG limpos e consistentes (botões **Ler Folha**, **Ler Talão**, **Ler Foto do Bilhete Mensal**, câmera no chat da Bruna, botões de upload/exclusão e placeholders de foto no Catálogo).

### 2026-12-03 — Chat Estilo WhatsApp, Foto de Perfil da Bruna e Personalização Discreta
- Adicionada coluna `foto_url` em `config_ia` (migração automática) e endpoints `POST /api/ia/config/foto` e `DELETE /api/ia/config/foto` com otimização automática em `dados/fotos_produtos/`.
- Redesenhada a aba **Bruna** no formato de conversa estilo WhatsApp (foto circular + status *online/digitando...*, balões com horário e `✓✓`, papel de parede suave na paleta oficial e barra de mensagem arredondada com câmera).
- Movidas todas as opções de personalização (foto de perfil, nome, cargo, texto de personalidade, restaurar padrão e limpar conversa) para um modal discreto aberto pelo ícone `⚙` no canto do chat ou tocando no perfil da Bruna.

### 2026-12-03 — Conclusão da Etapa 2: Aba Encomendas (Ordem de Importância + Empresas Fixas)
- Adicionadas tabelas `encomendas_avulsas`, `empresas_recorrentes` e `cronogramas_diarios` no SQLite (`src/app.py`).
- Implementada a aba **Encomendas** (5ª aba fixa com badge de pendentes de hoje) com sub-abas **Por Importância** e **Empresas Fixas** (modelo Tindolelé), ações de 1 toque (**✓ Entregue**, **💰 Pago**, **🔴 Alta**, **Editar**, **🗑**) e cruzamento automático no banner **"Encomendas do Dia"** dentro da aba **Produção**.
- Adicionada leitura de fotos via Gemini (`src/ia.py`) para **Talão Avulso** (`/api/ia/ler-talao`) e **Bilhete Mensal de Empresa** (`/api/ia/ler-cronograma`), validada nas imagens reais em `referencias/formularios/`.

### 2026-12-03 — Personalidade da IA "Bruna" + Sub-aba Personalizar
- Adicionada tabela `config_ia` no SQLite iniciando com **Bruna — Dona da Panificadora São Pedro** e personalidade padrão acolhedora e prática.
- Criados endpoints `GET /api/ia/config`, `PUT /api/ia/config` e `POST /api/ia/config/restaurar`, injetando o texto personalizado diretamente no prompt do Gemini em `src/ia.py`.
- Adicionado alternador **Conversa | Personalizar** na aba **Bruna** (`index.html`, `styles.css`, `app.js`) permitindo editar livremente nome, cargo/papel e texto de personalização com aplicação imediata no chat.

### 2026-12-03 — Cadastro e Exibição de Fotos nos Produtos
- Adicionada coluna `foto_url` (com migração automática segura no SQLite) na tabela `produtos`.
- Criados endpoints `POST /api/produtos/{produto_id}/foto` e `DELETE /api/produtos/{produto_id}/foto` com otimização automática via Pillow (correção de rotação EXIF + recorte quadrado `480×480` JPEG leve salvo em `dados/fotos_produtos/`, protegido no `.gitignore`).
- Adicionados pré-visualização, botão **📷 Tirar / Escolher Foto** e **Remover foto** no modal de edição/criação de produto do **Catálogo**, além de miniaturas nos cards de **Produção**, **+ Produtos do Dia**, **Modal de Fornada**, **Catálogo** e **Resumo**.

### 2026-12-03 — Lançamento Simplificado, Exclusão Fácil com Desfazer, Estatísticas (Etapa 3) e IA Gemini (Etapa 4)
- **Usabilidade de Produção e Exclusão Fácil:**
  - Adicionados atalhos de `Unidades por Tela` (`12..36`), auto-seleção ao focar inputs numéricos e botão `+1 tela` direto no card quando há padrão salvo.
  - Adicionado botão `🗑` direto em cada card do dia, botão "Remover da lista de hoje" no modal, exclusão de produto no Catálogo e sistema universal de **Desfazer** (`POST /api/undo/{undo_id}`) integrado ao toast.
- **Estatísticas na aba Resumo (`GET /api/estatisticas`):**
  - Implementado alternador **Resumo do Dia | Estatísticas** com mapa de calor mensal clicável, volume por dia da semana, média histórica do dia da semana atual, divisão Balcão vs. Encomenda e ranking de produtos com frequência mensal e tendência.
- **Conexão e Chat com IA Gemini (`src/ia.py` + Aba IA):**
  - Instalados `google-genai`, `python-dotenv` e `pillow` no `.venv`.
  - Atualizado modelo padrão para `gemini-3.5-flash-lite` (com fallback automático) após validação ao vivo com a chave `.env`.
  - Implementados chat para cálculos rápidos, execução de comandos no sistema com botão **Desfazer** e leitura de foto da folha de produção com revisão em 1 toque.

### 2026-12-03 — Versionamento Git + Etapa 1 Consolidada (`producao_diaria`)
- Repositório Git inicializado na branch `main` com `.gitignore` auditado e commits da estrutura inicial e da Etapa 1.
