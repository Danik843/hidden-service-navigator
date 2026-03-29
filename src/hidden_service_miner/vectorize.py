from __future__ import annotations

import math
from collections import Counter

from .text import tokenize


class TfidfEmbedder:
    def __init__(self, min_doc_frequency: int = 1) -> None:
        self.min_doc_frequency = min_doc_frequency
        self.document_frequencies: Counter[str] = Counter()
        self.document_count = 0
        self.vocabulary: set[str] = set()

    def fit(self, documents: list[str]) -> "TfidfEmbedder":
        self.document_count = len(documents)
        raw_frequencies: Counter[str] = Counter()
        for document in documents:
            raw_frequencies.update(set(tokenize(document)))
        self.document_frequencies = Counter(
            {token: count for token, count in raw_frequencies.items() if count >= self.min_doc_frequency}
        )
        self.vocabulary = set(self.document_frequencies)
        return self

    def transform(self, documents: list[str]) -> list[dict[str, float]]:
        vectors: list[dict[str, float]] = []
        for document in documents:
            term_counts = Counter(token for token in tokenize(document) if token in self.vocabulary)
            total_terms = sum(term_counts.values()) or 1
            vector: dict[str, float] = {}
            for token, count in term_counts.items():
                tf = count / total_terms
                idf = math.log((1 + self.document_count) / (1 + self.document_frequencies[token])) + 1
                vector[token] = tf * idf
            vectors.append(vector)
        return vectors

    def fit_transform(self, documents: list[str]) -> list[dict[str, float]]:
        self.fit(documents)
        return self.transform(documents)


def mean_vector(vectors: list[dict[str, float]]) -> dict[str, float]:
    if not vectors:
        return {}
    accumulator: Counter[str] = Counter()
    for vector in vectors:
        accumulator.update(vector)
    return {token: value / len(vectors) for token, value in accumulator.items()}
