"""Testes da validação do CSV enviado pelo solicitante."""

from __future__ import annotations

import pytest
from conftest import montar_csv

from peptiflow.aplicacao.validacao import ArquivoInvalido, LeitorDeCsvDeSequencias


def montar_leitor(comprimento_maximo: int = 100, sequencias_maximas: int = 1000) -> LeitorDeCsvDeSequencias:
    return LeitorDeCsvDeSequencias(comprimento_maximo, sequencias_maximas)


def test_le_as_sequencias_validas_do_arquivo():
    resultado = montar_leitor().ler(montar_csv(3))

    assert [sequencia.identificador_externo for sequencia in resultado.sequencias] == [
        "pep-0000",
        "pep-0001",
        "pep-0002",
    ]
    assert resultado.rejeicoes == []


def test_recusa_arquivo_sem_as_colunas_esperadas():
    conteudo = b"nome,cadeia\npep-1,ACDE\n"

    with pytest.raises(ArquivoInvalido) as erro:
        montar_leitor().ler(conteudo)

    assert "identificador" in str(erro.value)


def test_recusa_arquivo_vazio():
    with pytest.raises(ArquivoInvalido):
        montar_leitor().ler(b"")


def test_recusa_arquivo_sem_nenhuma_sequencia_valida():
    conteudo = b"identificador,sequencia\npep-1,\npep-2,ZZZZ\n"

    with pytest.raises(ArquivoInvalido) as erro:
        montar_leitor().ler(conteudo)

    assert "Nenhuma sequência válida" in str(erro.value)


def test_rejeita_a_linha_com_caractere_desconhecido_e_mantem_as_demais():
    conteudo = b"identificador,sequencia\npep-1,ACDEFG\npep-2,ACBX\n"

    resultado = montar_leitor().ler(conteudo)

    assert len(resultado.sequencias) == 1
    assert resultado.rejeicoes[0].identificador_externo == "pep-2"
    assert "B" in resultado.rejeicoes[0].motivo


def test_rejeita_identificador_repetido_mantendo_a_primeira_ocorrencia():
    conteudo = b"identificador,sequencia\npep-1,ACDEFG\npep-1,KLMNPQ\n"

    resultado = montar_leitor().ler(conteudo)

    assert len(resultado.sequencias) == 1
    assert resultado.rejeicoes[0].motivo == "identificador repetido no arquivo"


def test_rejeita_sequencia_acima_do_comprimento_maximo():
    conteudo = b"identificador,sequencia\npep-1,ACDEFGHIKL\npep-2,ACDE\n"

    resultado = montar_leitor(comprimento_maximo=5).ler(conteudo)

    assert [sequencia.identificador_externo for sequencia in resultado.sequencias] == ["pep-2"]
    assert "comprimento maior que 5" in resultado.rejeicoes[0].motivo


def test_rejeita_linha_sem_identificador():
    conteudo = b"identificador,sequencia\n,ACDEFG\npep-2,ACDE\n"

    resultado = montar_leitor().ler(conteudo)

    assert resultado.rejeicoes[0].motivo == "identificador ausente"


def test_recusa_arquivo_acima_do_limite_de_sequencias():
    with pytest.raises(ArquivoInvalido) as erro:
        montar_leitor(sequencias_maximas=5).ler(montar_csv(10))

    assert "limite de 5 sequências" in str(erro.value)


def test_normaliza_letras_minusculas_e_espacos():
    conteudo = b"identificador,sequencia\n pep-1 , acdefg \n"

    resultado = montar_leitor().ler(conteudo)

    assert resultado.sequencias[0].identificador_externo == "pep-1"
    assert resultado.sequencias[0].residuos == "ACDEFG"


def test_recusa_arquivo_que_nao_esta_em_utf8():
    conteudo = "identificador,sequencia\npeptídeo-1,ACDEFG\n".encode("latin-1")

    with pytest.raises(ArquivoInvalido) as erro:
        montar_leitor().ler(conteudo)

    assert "UTF-8" in str(erro.value)
