"""Adaptador RabbitMQ.

Escolhas que sustentam a recuperação:

- uma fila durável por worker, para que a seleção do coordenador decida o
  destino, e não o balanceamento interno do broker;
- mensagens persistentes e `basic_qos(prefetch_count=1)`, para que um worker só
  segure a tarefa que está realmente processando;
- confirmação manual (`basic_ack`) após publicar a resposta: se o worker cair
  antes disso, a mensagem volta para a fila;
- `dead letter exchange` por fila, para inspecionar mensagens recusadas.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from peptiflow.configuracao import ConfiguracaoDaMensageria
from peptiflow.infraestrutura.reconexao import insistir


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
        self._declarar_estruturas_fixas()

    def fechar(self) -> None:
        if self._conexao is not None and self._conexao.is_open:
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

        def ao_receber(canal, metodo, propriedades, corpo):
            try:
                tratador(json.loads(corpo))
            finally:
                canal.basic_ack(delivery_tag=metodo.delivery_tag)

        self._canal.basic_consume(queue=nome_da_fila, on_message_callback=ao_receber, auto_ack=False)
        self._canal.start_consuming()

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
        """Drena a fila de respostas por um tempo e devolve o controle.

        O coordenador usa isso para alternar entre tratar respostas e rodar a
        ronda do supervisor em um único processo, sem segunda thread sobre a
        mesma conexão.
        """
        self.conectar()
        tratadas = 0
        for metodo, propriedades, corpo in self._canal.consume(
            queue=self._configuracao.fila_de_respostas, inactivity_timeout=segundos, auto_ack=False
        ):
            if metodo is None:
                break
            try:
                tratador(json.loads(corpo))
                self._canal.basic_ack(delivery_tag=metodo.delivery_tag)
                tratadas += 1
            except Exception:
                self._canal.basic_nack(delivery_tag=metodo.delivery_tag, requeue=False)
                raise
            if tratadas >= maximo_de_mensagens:
                break
        self._canal.cancel()
        return tratadas

    def _declarar_estruturas_fixas(self) -> None:
        self._canal.exchange_declare(
            exchange=self._configuracao.troca_de_tarefas, exchange_type="direct", durable=True
        )
        self._canal.queue_declare(queue=self._configuracao.fila_de_respostas, durable=True)

    def _publicar(self, troca: str, chave: str, mensagem: dict[str, Any]) -> None:
        self.conectar()
        self._canal.basic_publish(
            exchange=troca,
            routing_key=chave,
            body=json.dumps(mensagem).encode("utf-8"),
            properties=self._pika.BasicProperties(delivery_mode=2, content_type="application/json"),
        )

    def _importar_pika(self):
        try:
            import pika
        except ImportError as erro:
            raise RuntimeError("pika não está instalado; instale as dependências do serviço.") from erro
        return pika
