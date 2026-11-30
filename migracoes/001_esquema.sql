-- PeptiFlow: esquema central mantido pelo coordenador.
-- O worker nunca escreve aqui; ele responde pelo barramento e o coordenador grava.

CREATE TABLE IF NOT EXISTS solicitante (
    identificador        TEXT PRIMARY KEY,
    nome                 TEXT NOT NULL,
    criado_em            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS worker (
    identificador                    TEXT PRIMARY KEY,
    nome_da_fila                     TEXT NOT NULL UNIQUE,
    memoria_gpu_mb                   INTEGER NOT NULL CHECK (memoria_gpu_mb > 0),
    tamanho_maximo_do_lote           INTEGER NOT NULL CHECK (tamanho_maximo_do_lote > 0),
    comprimento_maximo_da_sequencia  INTEGER NOT NULL CHECK (comprimento_maximo_da_sequencia > 0),
    versoes_do_modelo                TEXT[] NOT NULL,
    situacao                         TEXT NOT NULL DEFAULT 'disponivel',
    tarefas_pendentes                INTEGER NOT NULL DEFAULT 0 CHECK (tarefas_pendentes >= 0),
    ultimo_sinal_de_atividade        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS execucao (
    identificador              TEXT PRIMARY KEY,
    identificador_solicitante  TEXT NOT NULL REFERENCES solicitante (identificador),
    nome_do_arquivo            TEXT NOT NULL,
    total_de_sequencias        INTEGER NOT NULL CHECK (total_de_sequencias > 0),
    versao_do_modelo           TEXT NOT NULL,
    situacao                   TEXT NOT NULL DEFAULT 'recebida',
    total_de_tarefas           INTEGER NOT NULL DEFAULT 0,
    tarefas_concluidas         INTEGER NOT NULL DEFAULT 0,
    tarefas_com_falha          INTEGER NOT NULL DEFAULT 0,
    criada_em                  TIMESTAMPTZ NOT NULL DEFAULT now(),
    concluida_em               TIMESTAMPTZ,
    caminho_do_resultado       TEXT
);

CREATE INDEX IF NOT EXISTS indice_execucao_por_solicitante
    ON execucao (identificador_solicitante, criada_em DESC);

CREATE TABLE IF NOT EXISTS sequencia (
    identificador           BIGSERIAL PRIMARY KEY,
    identificador_execucao  TEXT NOT NULL REFERENCES execucao (identificador) ON DELETE CASCADE,
    identificador_externo   TEXT NOT NULL,
    residuos                TEXT NOT NULL,
    comprimento             INTEGER NOT NULL CHECK (comprimento > 0),
    UNIQUE (identificador_execucao, identificador_externo)
);

CREATE TABLE IF NOT EXISTS tarefa (
    identificador                      TEXT PRIMARY KEY,
    identificador_execucao             TEXT NOT NULL REFERENCES execucao (identificador) ON DELETE CASCADE,
    indice                             INTEGER NOT NULL,
    versao_do_modelo                   TEXT NOT NULL,
    situacao                           TEXT NOT NULL DEFAULT 'pendente',
    tentativas_realizadas              INTEGER NOT NULL DEFAULT 0,
    identificador_tentativa_valida     TEXT,
    identificador_worker               TEXT REFERENCES worker (identificador),
    criada_em                          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (identificador_execucao, indice)
);

CREATE INDEX IF NOT EXISTS indice_tarefa_pendente
    ON tarefa (situacao, criada_em)
    WHERE situacao = 'pendente';

CREATE TABLE IF NOT EXISTS tarefa_sequencia (
    identificador_tarefa    TEXT NOT NULL REFERENCES tarefa (identificador) ON DELETE CASCADE,
    identificador_sequencia BIGINT NOT NULL REFERENCES sequencia (identificador) ON DELETE CASCADE,
    PRIMARY KEY (identificador_tarefa, identificador_sequencia)
);

CREATE TABLE IF NOT EXISTS tentativa (
    identificador           TEXT PRIMARY KEY,
    identificador_tarefa    TEXT NOT NULL REFERENCES tarefa (identificador) ON DELETE CASCADE,
    numero                  INTEGER NOT NULL CHECK (numero > 0),
    identificador_worker    TEXT NOT NULL REFERENCES worker (identificador),
    situacao                TEXT NOT NULL DEFAULT 'em_voo',
    despachada_em           TIMESTAMPTZ NOT NULL DEFAULT now(),
    encerrada_em            TIMESTAMPTZ,
    detalhe_do_erro         TEXT,
    UNIQUE (identificador_tarefa, numero)
);

CREATE INDEX IF NOT EXISTS indice_tentativa_aberta
    ON tentativa (situacao, despachada_em)
    WHERE situacao = 'em_voo';

CREATE TABLE IF NOT EXISTS embedding (
    identificador            BIGSERIAL PRIMARY KEY,
    identificador_execucao   TEXT NOT NULL REFERENCES execucao (identificador) ON DELETE CASCADE,
    identificador_sequencia  BIGINT NOT NULL REFERENCES sequencia (identificador) ON DELETE CASCADE,
    identificador_tarefa     TEXT NOT NULL REFERENCES tarefa (identificador) ON DELETE CASCADE,
    identificador_tentativa  TEXT NOT NULL REFERENCES tentativa (identificador) ON DELETE CASCADE,
    dimensao                 INTEGER NOT NULL CHECK (dimensao > 0),
    vetor                    DOUBLE PRECISION[] NOT NULL,
    criado_em                TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (identificador_execucao, identificador_sequencia)
);

CREATE TABLE IF NOT EXISTS evento_de_auditoria (
    identificador           BIGSERIAL PRIMARY KEY,
    nome_do_evento          TEXT NOT NULL,
    identificador_execucao  TEXT,
    identificador_tarefa    TEXT,
    identificador_worker    TEXT,
    conteudo                JSONB NOT NULL DEFAULT '{}'::jsonb,
    ocorrido_em             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS indice_auditoria_por_execucao
    ON evento_de_auditoria (identificador_execucao, ocorrido_em);
