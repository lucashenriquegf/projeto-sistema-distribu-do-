"""Armazenamento dos arquivos de saída em volume compartilhado."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Sequence


class ArmazenamentoLocal:
    def __init__(self, diretorio_base: str) -> None:
        self._base = Path(diretorio_base)
        self._base.mkdir(parents=True, exist_ok=True)
        self._conferir_escrita()

    def gravar_csv(
        self,
        caminho_relativo: str,
        linhas: Sequence[Sequence[object]],
        cabecalho: Sequence[str],
    ) -> str:
        destino = self._resolver(caminho_relativo)
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = destino.with_suffix(destino.suffix + ".parcial")
        with temporario.open("w", encoding="utf-8", newline="") as arquivo:
            escritor = csv.writer(arquivo)
            escritor.writerow(cabecalho)
            escritor.writerows(linhas)
        temporario.replace(destino)
        return str(destino)

    def ler_bytes(self, caminho_relativo: str) -> bytes:
        return self._resolver(caminho_relativo).read_bytes()

    def _conferir_escrita(self) -> None:
        """Falha na subida, e não ao encerrar a primeira execução."""
        teste = self._base / ".escrita_permitida"
        try:
            teste.write_bytes(b"")
            teste.unlink()
        except OSError as erro:
            raise RuntimeError(
                f"Sem permissão de escrita em {self._base}. Ajuste o dono do volume "
                f"(fsGroup no K3s) antes de subir o serviço: {erro}"
            ) from erro

    def _resolver(self, caminho_relativo: str) -> Path:
        destino = (self._base / caminho_relativo).resolve()
        if not destino.is_relative_to(self._base.resolve()):
            raise ValueError(f"Caminho fora do diretório de saída: {caminho_relativo}")
        return destino


class ArmazenamentoEmMemoria:
    """Usado nos testes, sem tocar o disco."""

    def __init__(self) -> None:
        self._arquivos: dict[str, bytes] = {}

    def gravar_csv(
        self,
        caminho_relativo: str,
        linhas: Sequence[Sequence[object]],
        cabecalho: Sequence[str],
    ) -> str:
        conteudo = [",".join(str(valor) for valor in cabecalho)]
        conteudo.extend(",".join(str(valor) for valor in linha) for linha in linhas)
        self._arquivos[caminho_relativo] = ("\n".join(conteudo) + "\n").encode("utf-8")
        return f"memoria://{caminho_relativo}"

    def ler_bytes(self, caminho_relativo: str) -> bytes:
        return self._arquivos[caminho_relativo]

