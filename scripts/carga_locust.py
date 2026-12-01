"""Teste de carga do PeptiFlow com Locust.

Quem gera a carga, mede o tempo de cada requisição, calcula percentis e desenha
o relatório é o Locust. Aqui só está descrito o que um usuário faz: envia um CSV
e acompanha a execução até encerrar. A versão anterior deste arquivo media tempo
e vazão à mão, com threads e `statistics`, e não tinha percentil, rampa de
usuários nem relatório.

Uso:
    locust -f scripts/carga_locust.py --host http://localhost:8000
    locust -f scripts/carga_locust.py --host http://localhost:8000 \
        --headless --users 8 --spawn-rate 2 --run-time 5m \
        --html relatorios/carga.html

Variáveis de ambiente:
    PEPTIFLOW_CARGA_SEQUENCIAS  sequências por envio (padrão 200)
    PEPTIFLOW_CARGA_ARQUIVO     CSV pronto, em vez de gerar um
    PEPTIFLOW_CARGA_TEMPO_MAXIMO  segundos para a execução encerrar (padrão 900)
"""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

import gevent
from locust import HttpUser, between, events, task

sys.path.insert(0, str(Path(__file__).resolve().parent))

SITUACOES_FINAIS = ("concluida", "falhou")

tarefas_por_worker: Counter = Counter()


def _conteudo_do_envio() -> bytes:
    arquivo = os.getenv("PEPTIFLOW_CARGA_ARQUIVO")
    if arquivo:
        return Path(arquivo).read_bytes()

    from gerar_csv import gerar_csv

    quantidade = int(os.getenv("PEPTIFLOW_CARGA_SEQUENCIAS", "200"))
    return gerar_csv(quantidade, 8, 30, "carga", 7).encode("utf-8")


class UsuarioQueEnviaCsv(HttpUser):
    """Um pesquisador que envia um lote e espera o resultado."""

    wait_time = between(1, 3)

    def on_start(self) -> None:
        self.conteudo = _conteudo_do_envio()
        self.tempo_maximo = float(os.getenv("PEPTIFLOW_CARGA_TEMPO_MAXIMO", "900"))

    @task(4)
    def enviar_e_acompanhar(self) -> None:
        with self.client.post(
            "/execucoes",
            files={"arquivo": ("carga.csv", self.conteudo, "text/csv")},
            headers={"X-Solicitante": f"carga-{id(self)}"},
            name="POST /execucoes",
            catch_response=True,
        ) as resposta:
            if resposta.status_code != 202:
                resposta.failure(f"envio recusado: {resposta.status_code}")
                return
            identificador = resposta.json()["identificador_da_execucao"]

        self._acompanhar(identificador)

    @task(1)
    def consultar_workers(self) -> None:
        self.client.get("/workers", name="GET /workers")

    def _acompanhar(self, identificador: str) -> None:
        caminho = f"/execucoes/{identificador}"
        decorrido = 0.0
        while decorrido < self.tempo_maximo:
            with self.client.get(
                caminho, name="GET /execucoes/{id}", catch_response=True
            ) as resposta:
                if resposta.status_code != 200:
                    resposta.failure(f"consulta recusada: {resposta.status_code}")
                    return
                andamento = resposta.json()
                if andamento["situacao"] in SITUACOES_FINAIS:
                    self._anotar_distribuicao(andamento)
                    if andamento["situacao"] == "falhou":
                        resposta.failure("a execução terminou em falha")
                    return
            espera = self.wait_time()
            decorrido += espera
            gevent.sleep(espera)

    def _anotar_distribuicao(self, andamento: dict) -> None:
        tarefas_por_worker.update(
            tarefa["identificador_do_worker"] or "sem_worker"
            for tarefa in andamento["tarefas"]
        )


@events.quitting.add_listener
def imprimir_distribuicao(environment, **_argumentos) -> None:
    """Mostra o balanceamento observado, que o Locust não mede por conta."""
    if not tarefas_por_worker:
        return
    print("\n=== Tarefas por worker ===")
    for worker, quantidade in sorted(tarefas_por_worker.items()):
        print(f"  {worker}: {quantidade}")
