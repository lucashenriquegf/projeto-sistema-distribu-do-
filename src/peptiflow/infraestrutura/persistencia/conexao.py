"""Pool de conexões com o PostgreSQL."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path

from peptiflow.configuracao import ConfiguracaoDoBanco
from peptiflow.infraestrutura.reconexao import insistir

registrador = logging.getLogger("peptiflow.banco")

RAIZ_DO_PROJETO = Path(__file__).resolve().parents[4]
ARQUIVO_DE_ESQUEMA = RAIZ_DO_PROJETO / "migracoes" / "001_esquema.sql"


class FabricaDeConexoes:
    """Entrega conexões do pool e abre transações explícitas."""

    def __init__(self, configuracao: ConfiguracaoDoBanco) -> None:
        self._url = self._normalizar(configuracao.url)
        self._pool = insistir(
            self._criar_pool,
            tentativas=configuracao.tentativas_de_conexao,
            descricao="Conexão com o PostgreSQL",
        )

    @contextmanager
    def transacao(self):
        with self._pool.connection() as conexao:
            with conexao.transaction():
                yield conexao

    def aplicar_esquema(self, caminho: Path | None = None) -> None:
        """API e coordenador sobem juntos; criação concorrente não é erro aqui."""
        arquivo = caminho or ARQUIVO_DE_ESQUEMA
        comandos = arquivo.read_text(encoding="utf-8")
        try:
            with self.transacao() as conexao:
                conexao.execute(comandos)
        except Exception as erro:
            if not self._esquema_ja_existe():
                raise
            registrador.info("Esquema já estava aplicado por outro serviço: %s", erro)

    def _esquema_ja_existe(self) -> bool:
        with self.transacao() as conexao:
            registro = conexao.execute("SELECT to_regclass('public.tarefa')").fetchone()
        return registro is not None and registro[0] is not None

    def fechar(self) -> None:
        self._pool.close()

    def _criar_pool(self):
        try:
            from psycopg_pool import ConnectionPool
        except ImportError as erro:
            raise RuntimeError(
                "psycopg[pool] não está instalado; instale as dependências do serviço."
            ) from erro
        return ConnectionPool(self._url, min_size=1, max_size=10, open=True)

    def _normalizar(self, url: str) -> str:
        return url.replace("postgresql+psycopg://", "postgresql://")
