from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path

import numpy as np
import onnxruntime as ort

from .config import load_config
from .text import normalize_text
from .types import EmbeddingBackend

INPUT_DIM = 256
EMBED_DIM = 64


def _chargrams(text: str) -> list[str]:
    normalized = f" {normalize_text(text)} "
    grams: list[str] = []
    for size in (3, 4, 5):
        if len(normalized) < size:
            continue
        grams.extend(normalized[index:index + size] for index in range(len(normalized) - size + 1))
    return grams


def build_chargram_input(text: str, *, dimension: int = INPUT_DIM) -> np.ndarray:
    vector = np.zeros((dimension,), dtype=np.float32)
    grams = _chargrams(text)
    if not grams:
        return vector
    for gram in grams:
        digest = hashlib.sha1(gram.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:2], "little") % dimension
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vector[bucket] += sign
    norm = float(np.linalg.norm(vector))
    return vector if norm == 0 else vector / norm


class OnnxLocalEmbeddingBackend:
    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path
        self.embedding_dim = EMBED_DIM
        self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name

    def encode(self, texts: list[str]) -> list[list[float]]:
        features = np.stack([build_chargram_input(text) for text in texts]).astype(np.float32)
        outputs = self.session.run([self.output_name], {self.input_name: features})[0]
        return outputs.astype(np.float32).tolist()

    @classmethod
    def from_repo_defaults(cls) -> "OnnxLocalEmbeddingBackend":
        config = load_config(fail_fast=False)
        return cls(config.embedding_model_path)

    @classmethod
    def from_repo_defaults(cls) -> "OnnxLocalEmbeddingBackend":
        config = load_config(fail_fast=False)
        return cls(config.embedding_model_path)


class LocalOnnxEmbeddingBackend(OnnxLocalEmbeddingBackend):
    pass


@lru_cache(maxsize=1)
def load_embedding_backend() -> OnnxLocalEmbeddingBackend:
    config = load_config(fail_fast=False)
    return OnnxLocalEmbeddingBackend(config.embedding_model_path)


def embedding_backend_info() -> EmbeddingBackend:
    backend = load_embedding_backend()
    return EmbeddingBackend(
        backend_name="onnx_local",
        model_path=str(backend.model_path),
        embedding_dim=backend.embedding_dim,
    )


def build_onnx_embedding_model(output_path: Path, *, input_dim: int = INPUT_DIM, embed_dim: int = EMBED_DIM, seed: int = 42) -> Path:
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    rng = np.random.default_rng(seed)
    weights = rng.normal(loc=0.0, scale=0.15, size=(input_dim, embed_dim)).astype(np.float32)
    bias = np.zeros((embed_dim,), dtype=np.float32)
    graph = helper.make_graph(
        nodes=[
            helper.make_node("MatMul", inputs=["input", "weights"], outputs=["projected"]),
            helper.make_node("Add", inputs=["projected", "bias"], outputs=["output"]),
        ],
        name="hsm_chargram_projector",
        inputs=[helper.make_tensor_value_info("input", TensorProto.FLOAT, ["batch", input_dim])],
        outputs=[helper.make_tensor_value_info("output", TensorProto.FLOAT, ["batch", embed_dim])],
        initializer=[
            numpy_helper.from_array(weights, name="weights"),
            numpy_helper.from_array(bias, name="bias"),
        ],
    )
    model = helper.make_model(
        graph,
        producer_name="hidden-service-miner",
        opset_imports=[helper.make_operatorsetid("", 13)],
    )
    model.ir_version = 10
    output_path.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, output_path)
    return output_path


LocalOnnxEmbeddingBackend = OnnxLocalEmbeddingBackend
