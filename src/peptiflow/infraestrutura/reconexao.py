"""Reespera de conexão com a infraestrutura, feita pela tenacity.

API, coordenador e workers sobem junto com o PostgreSQL e o RabbitMQ, então a
primeira conexão falha com frequência enquanto o broker ou o banco ainda está
abrindo. Quem cuida da repetição, do intervalo crescente e do limite de
tentativas é a tenacity: o número de tentativas vem da configuração, e o último
erro é relançado com o motivo original quando o limite se esgota.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, TypeVar

from tenacity import (
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

registrador = logging.getLogger("peptiflow.reconexao")

# TypeVar em vez da sintaxe `def f[T]` do Python 3.12: a imagem do worker
# (pytorch/pytorch) traz Python 3.11, e este módulo também roda lá.
Resultado = TypeVar("Resultado")

ESPERA_INICIAL_EM_SEGUNDOS = 1.0
ESPERA_MAXIMA_EM_SEGUNDOS = 10.0


def insistir(
    acao: Callable[[], Resultado],
    *,
    tentativas: int,
    descricao: str,
    erros: tuple[type[BaseException], ...] = (Exception,),
) -> Resultado:
    """Executa `acao` repetindo com intervalo crescente até o limite."""
    repetidor = Retrying(
        stop=stop_after_attempt(tentativas),
        wait=wait_exponential(
            multiplier=ESPERA_INICIAL_EM_SEGUNDOS, max=ESPERA_MAXIMA_EM_SEGUNDOS
        ),
        retry=retry_if_exception_type(erros),
        before_sleep=_anotar(descricao),
        reraise=True,
    )
    return repetidor(acao)


def _anotar(descricao: str) -> Callable[[Any], None]:
    def anotar(estado: Any) -> None:
        registrador.warning(
            "%s falhou na tentativa %s; repito em %.1fs.",
            descricao,
            estado.attempt_number,
            estado.next_action.sleep if estado.next_action else 0.0,
        )

    return anotar
