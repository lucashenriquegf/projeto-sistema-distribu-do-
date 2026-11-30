"""Gera um CSV de sequências para testes de carga e demonstração.

Uso: python scripts/gerar_csv.py --quantidade 500 --saida dados_exemplo/lote.csv
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

AMINOACIDOS = "ACDEFGHIKLMNPQRSTVWY"


def gerar_sequencia(gerador: random.Random, comprimento_minimo: int, comprimento_maximo: int) -> str:
    comprimento = gerador.randint(comprimento_minimo, comprimento_maximo)
    return "".join(gerador.choice(AMINOACIDOS) for _ in range(comprimento))


def gerar_csv(
    quantidade: int,
    comprimento_minimo: int,
    comprimento_maximo: int,
    prefixo: str,
    semente: int,
) -> str:
    gerador = random.Random(semente)
    linhas = ["identificador,sequencia"]
    for numero in range(quantidade):
        sequencia = gerar_sequencia(gerador, comprimento_minimo, comprimento_maximo)
        linhas.append(f"{prefixo}-{numero:05d},{sequencia}")
    return "\n".join(linhas) + "\n"


def principal() -> None:
    argumentos = argparse.ArgumentParser(description="Gera CSV de peptídeos para testes.")
    argumentos.add_argument("--quantidade", type=int, default=200)
    argumentos.add_argument("--comprimento-minimo", type=int, default=8)
    argumentos.add_argument("--comprimento-maximo", type=int, default=30)
    argumentos.add_argument("--prefixo", default="pep")
    argumentos.add_argument("--semente", type=int, default=42)
    argumentos.add_argument("--saida", type=Path, default=Path("dados_exemplo/lote.csv"))
    opcoes = argumentos.parse_args()

    conteudo = gerar_csv(
        opcoes.quantidade,
        opcoes.comprimento_minimo,
        opcoes.comprimento_maximo,
        opcoes.prefixo,
        opcoes.semente,
    )
    opcoes.saida.parent.mkdir(parents=True, exist_ok=True)
    opcoes.saida.write_text(conteudo, encoding="utf-8")
    print(f"{opcoes.quantidade} sequências gravadas em {opcoes.saida}")


if __name__ == "__main__":
    principal()
