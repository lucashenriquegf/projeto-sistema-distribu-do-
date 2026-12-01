"""Adaptador RabbitMQ.

Escolhas que sustentam a recuperação:

- uma fila durável por worker, para que a seleção do coordenador decida o
  destino, e não o balanceamento interno do broker;
- mensagens persistentes e `basic_qos(prefetch_count=1)`, para que um worker só
  segure a tarefa que está realmente processando;
- confirmação de publicação (`confirm_delivery`) com `mandatory=True`: a
  publicação só retorna quando o broker aceitou e roteou a mensagem;
- confirmação manual (`basic_ack`) da tarefa só depois de a resposta sair; se o
  worker cair antes disso, a mensagem volta para a fila;
- `dead letter exchange` por fila de worker, para inspecionar mensagens recusadas.
"""

from __future__ import annotations

import json
import logging
import time
from contextlib import suppress
from typing import Any, Callable

from peptiflow.configuracao import ConfiguracaoDaMensageria
from peptiflow.infraestrutura.reconexao import insistir

registrador = logging.getLogger("peptiflow.mensageria")

# O prazo da volta do coordenador é conferido a cada mensagem e a cada silêncio
# deste tamanho, então sinais de atividade frequentes não seguram a ronda.
ESPERA_CURTA_EM_SEGUNDOS = 1.0


class BarramentoRabbitMq:
    def __init__(self, configuracao: ConfiguracaoDaMensageria) -> None:
        self._configuracao = configuracao
        self._pika = self._importar_pika()
        self._conexao = None
        self._canal = None

    def conectar(self) -> None:
        if self._canal is not None and self._canal.is_open:
            return
        insistir(
            self._abrir_canal,
            tentativas=self._configuracao.tentativas_de_conexao,
            descricao="Conexão com o RabbitMQ",
        )

    def _abrir_canal(self) -> None:
        parametros = self._pika.URLParameters(self._configuracao.url)
        parametros.heartbeat = 30
        parametros.blocked_connection_timeout = 60
        self._conexao = self._pika.BlockingConnection(parametros)
        self._canal = self._conexao.channel()
        self._canal.basic_qos(prefetch_count=1)
        self._canal.confirm_delivery()
        self._declarar_estruturas_fixas()

    def fechar(self) -> None:
        if self._conexao is not None and self._conexao.is_open:
            # A conexão pode já estar morta; nesse caso basta esquecê-la.
            with suppress(Exception):
                self._conexao.close()
        self._conexao = None
        self._canal = None

    def declarar_fila_de_worker(self, nome_da_fila: str) -> None:
        self.conectar()
        fila_morta = f"{nome_da_fila}.descartadas"
        self._canal.queue_declare(queue=fila_morta, durable=True)
        self._canal.queue_declare(
            queue=nome_da_fila,
            durable=True,
            arguments={
                "x-dead-letter-exchange": "",
                "x-dead-letter-routing-key": fila_morta,
            },
        )
        self._canal.queue_bind(
            exchange=self._configuracao.troca_de_tarefas, queue=nome_da_fila, routing_key=nome_da_fila
        )

    def publicar_tarefa(self, nome_da_fila: str, mensagem: dict[str, Any]) -> None:
        self._publicar(self._configuracao.troca_de_tarefas, nome_da_fila, mensagem)

    def publicar_resultado(self, mensagem: dict[str, Any]) -> None:
        self._publicar("", self._configuracao.fila_de_respostas, mensagem)

    def publicar_sinal_de_atividade(self, mensagem: dict[str, Any]) -> None:
        self._publicar("", self._configuracao.fila_de_respostas, mensagem)

    def consumir_tarefas(self, nome_da_fila: str, tratador: Callable[[dict[str, Any]], None]) -> None:
        self.conectar()
        self.declarar_fila_de_worker(nome_da_fila)
        canal = self._canal

        def ao_receber(_canal, metodo, propriedades, corpo):
            etiqueta = metodo.delivery_tag
            try:
                mensagem = json.loads(corpo)
            except ValueError:
                registrador.error("Tarefa ilegível enviada para %s.descartadas.", nome_da_fila)
                self._recusar(canal, etiqueta, devolver=False)
                return
            try:
                tratador(mensagem)
            except Exception:
                # A resposta não saiu. Na primeira vez a tarefa volta para a fila;
                # se já era uma reentrega, vai para a fila morta e o tempo limite
                # do supervisor cria uma nova tentativa, sem laço infinito.
                registrador.exception("Não consegui responder a tarefa; ela não será confirmada.")
                self._recusar(canal, etiqueta, devolver=not metodo.redelivered)
                raise
            canal.basic_ack(delivery_tag=etiqueta)

        canal.basic_consume(queue=nome_da_fila, on_message_callback=ao_receber, auto_ack=False)
        canal.start_consuming()

    def consumir_respostas(self, tratador: Callable[[dict[str, Any]], None]) -> None:
        self.conectar()

        def ao_receber(canal, metodo, propriedades, corpo):
            try:
                tratador(json.loads(corpo))
                canal.basic_ack(delivery_tag=metodo.delivery_tag)
            except Exception:
                canal.basic_nack(delivery_tag=metodo.delivery_tag, requeue=False)
                raise

        self._canal.basic_consume(
            queue=self._configuracao.fila_de_respostas, on_message_callback=ao_receber, auto_ack=False
        )
        self._canal.start_consuming()

    def consumir_respostas_por_tempo(
        self,
        tratador: Callable[[dict[str, Any]], None],
        segundos: float,
        maximo_de_mensagens: int = 500,
    ) -> int:
        """Drena a fila de respostas por no máximo `segundos` e devolve o controle.

        O coordenador usa isso para alternar entre tratar respostas e rodar a
        ronda do supervisor em um único processo, sem segunda thread sobre a
        mesma conexão. O prazo é medido no relógio monotônico: mensagens chegando
        o tempo todo não adiam a ronda.
        """
        self.conectar()
        prazo = time.monotonic() + segundos
        tratadas = 0
        espera = min(ESPERA_CURTA_EM_SEGUNDOS, segundos)
        try:
            for metodo, _propriedades, corpo in self._canal.consume(
                queue=self._configuracao.fila_de_respostas, inactivity_timeout=espera, auto_ack=False
            ):
                if metodo is not None:
                    try:
                        tratador(json.loads(corpo))
                        self._canal.basic_ack(delivery_tag=metodo.delivery_tag)
                        tratadas += 1
                    except Exception:
                        self._canal.basic_nack(delivery_tag=metodo.delivery_tag, requeue=False)
                        raise
                # A ronda precisa acontecer mesmo quando a fila continua recebendo mensagens.
                if tratadas >= maximo_de_mensagens or time.monotonic() >= prazo:
                    break
        finally:
            if self._canal is not None and self._canal.is_open:
                self._canal.cancel()
        return tratadas

    def _declarar_estruturas_fixas(self) -> None:
        self._canal.exchange_declare(
            exchange=self._configuracao.troca_de_tarefas, exchange_type="direct", durable=True
        )
        self._canal.queue_declare(queue=self._configuracao.fila_de_respostas, durable=True)

    def _publicar(self, troca: str, chave: str, mensagem: dict[str, Any]) -> None:
        corpo = json.dumps(mensagem).encode("utf-8")
        try:
            self._publicar_uma_vez(troca, chave, corpo)
        except self._erros_de_conexao() as erro:
            # Uma conexão ociosa pode ter sido fechada pelo broker sem o cliente
            # perceber. Uma repetição basta; se a primeira chegou e só a
            # confirmação se perdeu, a barreira da tentativa válida descarta a cópia.
            registrador.warning(
                "Conexão AMQP perdida ao publicar em %s (%s); reconecto e repito uma vez.", chave, erro
            )
            self.fechar()
            self._publicar_uma_vez(troca, chave, corpo)

    def _publicar_uma_vez(self, troca: str, chave: str, corpo: bytes) -> None:
        self.conectar()
        self._canal.basic_publish(
            exchange=troca,
            routing_key=chave,
            body=corpo,
            properties=self._pika.BasicProperties(delivery_mode=2, content_type="application/json"),
            mandatory=True,
        )

    def _erros_de_conexao(self) -> tuple[type[BaseException], ...]:
        excecoes = self._pika.exceptions
        # Mensagem recusada ou sem rota (NackError, UnroutableError) não é falha de
        # conexão: repetir não resolve, então ela sobe para quem publicou.
        return (
            excecoes.AMQPConnectionError,
            excecoes.ChannelClosed,
            excecoes.ChannelWrongStateError,
            ConnectionError,
        )

    def _recusar(self, canal, etiqueta: int, devolver: bool) -> None:
        try:
            canal.basic_nack(delivery_tag=etiqueta, requeue=devolver)
        except Exception:
            # Canal já fechado: o broker devolve sozinho a mensagem não confirmada.
            registrador.warning("Não consegui recusar a tarefa; o broker a devolve ao fechar o canal.")

    def _importar_pika(self):
        try:
            import pika
        except ImportError as erro:
            raise RuntimeError("pika não está instalado; instale as dependências do serviço.") from erro
        return pika
