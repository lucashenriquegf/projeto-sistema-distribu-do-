"""Extração de embeddings com ESM-2 pré-treinado em GPU.

O modelo é carregado uma única vez por processo e fica na memória da GPU do
worker. Não há treinamento: só inferência sobre sequências existentes.
"""

from __future__ import annotations

from typing import Sequence

from peptiflow.configuracao import MARGEM_DE_TOKENS_ESPECIAIS
from peptiflow.dominio.modelos import Embedding, Sequencia
from peptiflow.extracao.processador_de_tarefas import ErroDeProcessamento


class ExtratorEsm2:
    def __init__(
        self,
        nome_do_modelo: str,
        versao_do_modelo: str,
        dispositivo_preferido: str = "cuda",
        usar_meia_precisao: bool = True,
    ) -> None:
        self._nome_do_modelo = nome_do_modelo
        self._versao_do_modelo = versao_do_modelo
        self._usar_meia_precisao = usar_meia_precisao
        self._torch = self._importar_torch()
        self._dispositivo = self._escolher_dispositivo(dispositivo_preferido)
        self._tokenizador, self._modelo = self._carregar_modelo()
        self._comprimento_maximo_de_tokens = int(
            getattr(self._tokenizador, "model_max_length", 1024) or 1024
        )

    @property
    def versao_do_modelo(self) -> str:
        return self._versao_do_modelo

    @property
    def dispositivo(self) -> str:
        return str(self._dispositivo)

    def extrair(self, sequencias: Sequence[Sequencia]) -> list[Embedding]:
        if not sequencias:
            return []

        self._conferir_comprimentos(sequencias)
        residuos = [self._espacar(sequencia.residuos) for sequencia in sequencias]
        entradas = self._tokenizador(
            residuos,
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=self._comprimento_maximo_de_tokens,
        )
        entradas = {nome: tensor.to(self._dispositivo) for nome, tensor in entradas.items()}

        with self._torch.inference_mode():
            saida = self._modelo(**entradas)

        estados = saida.last_hidden_state
        mascara = entradas["attention_mask"].unsqueeze(-1).to(estados.dtype)
        somas = (estados * mascara).sum(dim=1)
        comprimentos = mascara.sum(dim=1).clamp(min=1)
        medias = (somas / comprimentos).float().cpu()

        return [
            Embedding(sequencia.identificador_externo, tuple(round(float(valor), 6) for valor in vetor))
            for sequencia, vetor in zip(sequencias, medias)
        ]

    def _conferir_comprimentos(self, sequencias: Sequence[Sequencia]) -> None:
        """Corte silencioso devolveria o embedding de um peptídeo parcial."""
        limite = self._comprimento_maximo_de_tokens - MARGEM_DE_TOKENS_ESPECIAIS
        longas = [sequencia.identificador_externo for sequencia in sequencias if sequencia.comprimento > limite]
        if longas:
            raise ErroDeProcessamento(
                f"Sequências acima de {limite} resíduos para a janela deste modelo: "
                f"{', '.join(longas[:5])}.",
                recuperavel=False,
            )

    def liberar_memoria(self) -> None:
        if self._dispositivo.type == "cuda":
            self._torch.cuda.empty_cache()

    def _espacar(self, residuos: str) -> str:
        return " ".join(residuos)

    def _escolher_dispositivo(self, preferido: str):
        if preferido.startswith("cuda") and not self._torch.cuda.is_available():
            raise RuntimeError(
                "O worker foi configurado para GPU, mas o CUDA não está disponível no container."
            )
        return self._torch.device(preferido)

    def _carregar_modelo(self):
        from transformers import AutoModel, AutoTokenizer

        tokenizador = AutoTokenizer.from_pretrained(self._nome_do_modelo)
        modelo = AutoModel.from_pretrained(self._nome_do_modelo)
        if self._usar_meia_precisao and self._dispositivo.type == "cuda":
            modelo = modelo.half()
        modelo.to(self._dispositivo)
        modelo.eval()
        return tokenizador, modelo

    def _importar_torch(self):
        try:
            import torch
        except ImportError as erro:
            raise RuntimeError(
                "PyTorch não está instalado neste processo. Use a imagem do worker ou "
                "configure PEPTIFLOW_TIPO_EXTRATOR=simulado."
            ) from erro
        return torch
