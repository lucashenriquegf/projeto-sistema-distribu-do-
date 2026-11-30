"""Validação do CSV enviado pelo solicitante.

Cadeia de responsabilidade: cada regra olha apenas o seu critério e repassa o
restante adiante, o que permite acrescentar ou remover regras sem reescrever a
leitura do arquivo.
"""

from __future__ import annotations

import csv
import io
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from peptiflow.dominio.modelos import AMINOACIDOS_VALIDOS, Sequencia

COLUNA_IDENTIFICADOR = "identificador"
COLUNA_SEQUENCIA = "sequencia"


class ArquivoInvalido(Exception):
    pass


@dataclass
class Rejeicao:
    linha: int
    identificador_externo: str
    motivo: str


@dataclass
class ResultadoDaValidacao:
    sequencias: list[Sequencia] = field(default_factory=list)
    rejeicoes: list[Rejeicao] = field(default_factory=list)

    @property
    def tem_sequencias_validas(self) -> bool:
        return bool(self.sequencias)


class RegraDeValidacao(ABC):
    def __init__(self) -> None:
        self._proxima: RegraDeValidacao | None = None

    def encadear(self, proxima: "RegraDeValidacao") -> "RegraDeValidacao":
        self._proxima = proxima
        return proxima

    def validar(self, identificador_externo: str, residuos: str) -> str | None:
        motivo = self._verificar(identificador_externo, residuos)
        if motivo is not None:
            return motivo
        if self._proxima is None:
            return None
        return self._proxima.validar(identificador_externo, residuos)

    @abstractmethod
    def _verificar(self, identificador_externo: str, residuos: str) -> str | None: ...


class IdentificadorPresente(RegraDeValidacao):
    def _verificar(self, identificador_externo: str, residuos: str) -> str | None:
        if not identificador_externo:
            return "identificador ausente"
        return None


class SequenciaNaoVazia(RegraDeValidacao):
    def _verificar(self, identificador_externo: str, residuos: str) -> str | None:
        if not residuos:
            return "sequência vazia"
        return None


class ApenasAminoacidosConhecidos(RegraDeValidacao):
    def _verificar(self, identificador_externo: str, residuos: str) -> str | None:
        invalidos = sorted({letra for letra in residuos if letra not in AMINOACIDOS_VALIDOS})
        if invalidos:
            return f"caracteres não reconhecidos: {''.join(invalidos)}"
        return None


class ComprimentoDentroDoLimite(RegraDeValidacao):
    def __init__(self, comprimento_maximo: int, comprimento_minimo: int = 2) -> None:
        super().__init__()
        self._comprimento_maximo = comprimento_maximo
        self._comprimento_minimo = comprimento_minimo

    def _verificar(self, identificador_externo: str, residuos: str) -> str | None:
        if len(residuos) < self._comprimento_minimo:
            return f"comprimento menor que {self._comprimento_minimo}"
        if len(residuos) > self._comprimento_maximo:
            return f"comprimento maior que {self._comprimento_maximo}"
        return None


class IdentificadorSemRepeticao(RegraDeValidacao):
    def __init__(self) -> None:
        super().__init__()
        self._vistos: set[str] = set()

    def _verificar(self, identificador_externo: str, residuos: str) -> str | None:
        if identificador_externo in self._vistos:
            return "identificador repetido no arquivo"
        self._vistos.add(identificador_externo)
        return None


def montar_cadeia_padrao(comprimento_maximo: int) -> RegraDeValidacao:
    primeira = IdentificadorPresente()
    atual = primeira
    for regra in (
        SequenciaNaoVazia(),
        ApenasAminoacidosConhecidos(),
        ComprimentoDentroDoLimite(comprimento_maximo),
        IdentificadorSemRepeticao(),
    ):
        atual = atual.encadear(regra)
    return primeira


class LeitorDeCsvDeSequencias:
    """Converte o CSV do solicitante em sequências válidas e rejeições."""

    def __init__(self, comprimento_maximo: int, sequencias_maximas: int) -> None:
        self._comprimento_maximo = comprimento_maximo
        self._sequencias_maximas = sequencias_maximas

    def ler(self, conteudo: bytes) -> ResultadoDaValidacao:
        texto = self._decodificar(conteudo)
        leitor = csv.DictReader(io.StringIO(texto))
        self._conferir_colunas(leitor.fieldnames)

        cadeia = montar_cadeia_padrao(self._comprimento_maximo)
        resultado = ResultadoDaValidacao()

        for numero_da_linha, registro in enumerate(leitor, start=2):
            if len(resultado.sequencias) >= self._sequencias_maximas:
                raise ArquivoInvalido(
                    f"O arquivo excede o limite de {self._sequencias_maximas} sequências por execução."
                )
            identificador_externo = (registro.get(COLUNA_IDENTIFICADOR) or "").strip()
            residuos = (registro.get(COLUNA_SEQUENCIA) or "").strip().upper()
            motivo = cadeia.validar(identificador_externo, residuos)
            if motivo is None:
                resultado.sequencias.append(Sequencia(identificador_externo, residuos))
            else:
                resultado.rejeicoes.append(Rejeicao(numero_da_linha, identificador_externo, motivo))

        if not resultado.tem_sequencias_validas:
            raise ArquivoInvalido("Nenhuma sequência válida foi encontrada no arquivo.")
        return resultado

    def _decodificar(self, conteudo: bytes) -> str:
        try:
            return conteudo.decode("utf-8-sig")
        except UnicodeDecodeError as erro:
            raise ArquivoInvalido("O arquivo precisa estar codificado em UTF-8.") from erro

    def _conferir_colunas(self, colunas: list[str] | None) -> None:
        if not colunas:
            raise ArquivoInvalido("O CSV está vazio ou sem cabeçalho.")
        normalizadas = {coluna.strip().lower() for coluna in colunas}
        faltantes = {COLUNA_IDENTIFICADOR, COLUNA_SEQUENCIA} - normalizadas
        if faltantes:
            esperadas = f"{COLUNA_IDENTIFICADOR},{COLUNA_SEQUENCIA}"
            raise ArquivoInvalido(f"O CSV precisa das colunas {esperadas}. Faltando: {', '.join(sorted(faltantes))}.")
