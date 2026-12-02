"""Lexical similarity: word + character TF-IDF cosine, with a dependency-free fallback."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any

from .text import grams, jaccard, normalize, tokenize

WORD_NGRAM_RANGE = (1, 2)
CHAR_NGRAM_RANGE = (3, 5)
TFIDF_WORD_WEIGHT = 0.55
TFIDF_CHAR_WEIGHT = 0.45
FALLBACK_TOKEN_WEIGHT = 0.60
FALLBACK_CHAR_WEIGHT = 0.40


@dataclass(frozen=True)
class PairwiseLexicalIndex:
    word_vectorizer: Any | None = None
    char_vectorizer: Any | None = None
    backend: str = "empty"

    def score(self, pairs: list[tuple[str, str]]) -> list[float]:
        if not pairs:
            return []
        if self.backend == "empty":
            return [0.0] * len(pairs)
        left = [normalize(a) for a, _ in pairs]
        right = [normalize(b) for _, b in pairs]
        valid = [len(a) >= 8 and len(b) >= 8 for a, b in zip(left, right)]
        if self.backend == "tfidf":
            import numpy as np

            word_left = self.word_vectorizer.transform(left)
            word_right = self.word_vectorizer.transform(right)
            char_left = self.char_vectorizer.transform(left)
            char_right = self.char_vectorizer.transform(right)
            word_scores = np.asarray(word_left.multiply(word_right).sum(axis=1)).ravel()
            char_scores = np.asarray(char_left.multiply(char_right).sum(axis=1)).ravel()
            scores = TFIDF_WORD_WEIGHT * word_scores + TFIDF_CHAR_WEIGHT * char_scores
            return [
                float(max(0.0, min(1.0, scores[index]))) if valid[index] else 0.0
                for index in range(len(pairs))
            ]
        scores = []
        for index, (a, b) in enumerate(zip(left, right)):
            token_score = jaccard(set(tokenize(a)), set(tokenize(b)))
            char_score = jaccard(set(grams(a, 3)), set(grams(b, 3)))
            score = FALLBACK_TOKEN_WEIGHT * token_score + FALLBACK_CHAR_WEIGHT * char_score
            scores.append(float(max(0.0, min(1.0, score))) if valid[index] else 0.0)
        return scores


def fit_pairwise_index(reference_texts: list[str]) -> PairwiseLexicalIndex:
    corpus = [normalize(text) for text in reference_texts if len(normalize(text)) >= 8]
    if len(corpus) < 2:
        return PairwiseLexicalIndex()
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer

        word_vectorizer = TfidfVectorizer(
            ngram_range=WORD_NGRAM_RANGE,
            sublinear_tf=True,
            min_df=1,
            token_pattern=r"(?u)\b[\w']+\b",
        )
        char_vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=CHAR_NGRAM_RANGE,
            sublinear_tf=True,
            min_df=1,
        )
        word_vectorizer.fit(corpus)
        char_vectorizer.fit(corpus)
        return PairwiseLexicalIndex(word_vectorizer, char_vectorizer, "tfidf")
    except Exception:
        return PairwiseLexicalIndex(backend="jaccard")


def pairwise_similarity(texts: list[str]) -> tuple[list[list[float]], str]:
    n = len(texts)
    matrix = [[0.0] * n for _ in range(n)]
    for i in range(n):
        matrix[i][i] = 1.0

    indexes = [i for i, text in enumerate(texts) if len(normalize(text)) >= 8]
    if len(indexes) < 2:
        return matrix, "empty"

    corpus = [normalize(texts[i]) for i in indexes]

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        word_vectorizer = TfidfVectorizer(
            ngram_range=WORD_NGRAM_RANGE,
            sublinear_tf=True,
            min_df=1,
            token_pattern=r"(?u)\b[\w']+\b",
        )
        char_vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=CHAR_NGRAM_RANGE,
            sublinear_tf=True,
            min_df=1,
        )
        word_matrix = cosine_similarity(word_vectorizer.fit_transform(corpus))
        char_matrix = cosine_similarity(char_vectorizer.fit_transform(corpus))
        combined = TFIDF_WORD_WEIGHT * word_matrix + TFIDF_CHAR_WEIGHT * char_matrix

        for a, ia in enumerate(indexes):
            for b, ib in enumerate(indexes):
                matrix[ia][ib] = float(max(0.0, min(1.0, combined[a][b])))
        return matrix, "tfidf"
    except Exception:
        # Small corpora or missing scikit-learn: transparent token/char Jaccard fallback.
        for a in range(len(indexes)):
            for b in range(a + 1, len(indexes)):
                ia, ib = indexes[a], indexes[b]
                ta, tb = set(tokenize(texts[ia])), set(tokenize(texts[ib]))
                token_score = jaccard(ta, tb)
                char_score = jaccard(set(grams(texts[ia], 3)), set(grams(texts[ib], 3)))
                score = FALLBACK_TOKEN_WEIGHT * token_score + FALLBACK_CHAR_WEIGHT * char_score
                matrix[ia][ib] = matrix[ib][ia] = float(max(0.0, min(1.0, score)))
        return matrix, "jaccard"


def cohort_stats(values: list[float]) -> tuple[float, float]:
    clean = [v for v in values if v > 0]
    if not clean:
        return 0.0, 0.0
    mean = statistics.fmean(clean)
    std = statistics.pstdev(clean) if len(clean) > 1 else 0.0
    return mean, std
