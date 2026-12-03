-- ============================================================================
-- Panificadora São Pedro — Schema Supabase (PostgreSQL + Storage)
-- Cole este arquivo inteiro em: Supabase > SQL Editor > New Query > Run
-- ============================================================================

CREATE TABLE IF NOT EXISTS public.produtos (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    categoria TEXT NOT NULL,
    modo_padrao TEXT NOT NULL DEFAULT 'unidade' CHECK (modo_padrao IN ('tela', 'unidade')),
    unidades_por_tela INTEGER CHECK (unidades_por_tela IS NULL OR unidades_por_tela > 0),
    foto_url TEXT,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    ordem INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.producao_diaria (
    id BIGSERIAL PRIMARY KEY,
    data TEXT NOT NULL,
    produto_id TEXT NOT NULL REFERENCES public.produtos(id) ON DELETE CASCADE,
    qtd_telas INTEGER NOT NULL DEFAULT 0 CHECK (qtd_telas >= 0),
    un_por_tela INTEGER CHECK (un_por_tela IS NULL OR un_por_tela > 0),
    qtd_soltos INTEGER NOT NULL DEFAULT 0 CHECK (qtd_soltos >= 0),
    total_unidades INTEGER NOT NULL DEFAULT 0 CHECK (total_unidades >= 0),
    pronto BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TEXT NOT NULL,
    UNIQUE (data, produto_id)
);

CREATE INDEX IF NOT EXISTS idx_producao_diaria_data ON public.producao_diaria(data);

CREATE TABLE IF NOT EXISTS public.fornadas (
    id BIGSERIAL PRIMARY KEY,
    data TEXT NOT NULL,
    produto_id TEXT NOT NULL REFERENCES public.produtos(id) ON DELETE CASCADE,
    modo TEXT NOT NULL CHECK (modo IN ('tela', 'unidade')),
    qtd_telas INTEGER NOT NULL DEFAULT 0 CHECK (qtd_telas >= 0),
    unidades_por_tela INTEGER CHECK (unidades_por_tela IS NULL OR unidades_por_tela > 0),
    soltos INTEGER NOT NULL DEFAULT 0 CHECK (soltos >= 0),
    total_unidades INTEGER NOT NULL CHECK (total_unidades > 0),
    origem TEXT NOT NULL DEFAULT 'balcao' CHECK (origem IN ('balcao', 'encomenda')),
    criado_em TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_fornadas_data_produto ON public.fornadas(data, produto_id);

CREATE TABLE IF NOT EXISTS public.encomendas_avulsas (
    id BIGSERIAL PRIMARY KEY,
    nome TEXT NOT NULL,
    endereco TEXT NOT NULL DEFAULT '',
    telefone TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL,
    horario TEXT NOT NULL DEFAULT '',
    itens_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    valor_total DOUBLE PRECISION NOT NULL DEFAULT 0,
    valor_entrada DOUBLE PRECISION NOT NULL DEFAULT 0,
    status_pagamento TEXT NOT NULL DEFAULT 'pagar_na_retirada'
        CHECK (status_pagamento IN ('pago', 'entrada_paga', 'pagar_na_retirada')),
    prioridade TEXT NOT NULL DEFAULT 'normal'
        CHECK (prioridade IN ('alta', 'normal', 'baixa')),
    observacoes TEXT NOT NULL DEFAULT '',
    pronta BOOLEAN NOT NULL DEFAULT FALSE,
    concluida BOOLEAN NOT NULL DEFAULT FALSE,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_encomendas_avulsas_data ON public.encomendas_avulsas(data);

CREATE TABLE IF NOT EXISTS public.empresas_recorrentes (
    id BIGSERIAL PRIMARY KEY,
    nome TEXT NOT NULL,
    produto_id TEXT REFERENCES public.produtos(id) ON DELETE SET NULL,
    produto_nome TEXT NOT NULL,
    horario_padrao TEXT NOT NULL DEFAULT '',
    prioridade TEXT NOT NULL DEFAULT 'alta'
        CHECK (prioridade IN ('alta', 'normal', 'baixa')),
    observacoes TEXT NOT NULL DEFAULT '',
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.cronogramas_diarios (
    id BIGSERIAL PRIMARY KEY,
    empresa_id BIGINT NOT NULL REFERENCES public.empresas_recorrentes(id) ON DELETE CASCADE,
    data TEXT NOT NULL,
    quantidade INTEGER,
    sem_entrega BOOLEAN NOT NULL DEFAULT FALSE,
    pronta BOOLEAN NOT NULL DEFAULT FALSE,
    concluida BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TEXT NOT NULL,
    UNIQUE (empresa_id, data)
);

CREATE INDEX IF NOT EXISTS idx_cronogramas_data ON public.cronogramas_diarios(data);

CREATE TABLE IF NOT EXISTS public.config_ia (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    nome TEXT NOT NULL,
    papel TEXT NOT NULL,
    personalidade TEXT NOT NULL,
    foto_url TEXT,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.config_sistema (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    pin_patroa TEXT NOT NULL DEFAULT '1234',
    horarios_alarme_json JSONB NOT NULL DEFAULT '["09:00"]'::jsonb,
    alarme_ativo BOOLEAN NOT NULL DEFAULT TRUE,
    alarme_som BOOLEAN NOT NULL DEFAULT TRUE,
    aviso_antecedencia_min INTEGER NOT NULL DEFAULT 30,
    atualizado_em TEXT NOT NULL
);

-- Proteção RLS: bloqueia acesso público (anon); o backend usa service_role
ALTER TABLE public.produtos ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.producao_diaria ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fornadas ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.encomendas_avulsas ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.empresas_recorrentes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cronogramas_diarios ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.config_ia ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.config_sistema ENABLE ROW LEVEL SECURITY;

-- Bucket privado no Supabase Storage para as fotos dos produtos e da Bruna
INSERT INTO storage.buckets (id, name, public)
VALUES ('fotos-produtos', 'fotos-produtos', FALSE)
ON CONFLICT (id) DO NOTHING;
