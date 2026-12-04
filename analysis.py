"""Local text classification with labeled examples and character n-grams."""

import csv
import re
from collections import Counter
from functools import lru_cache
from math import sqrt
from pathlib import Path


def features(text):
    normalized = ' ' + ' '.join(re.findall(r'\w+', text.casefold())) + ' '
    return Counter(normalized[i:i+n] for n in (2, 3, 4) for i in range(len(normalized)-n+1))


@lru_cache(maxsize=1)
def training_set():
    with Path(__file__).with_name('training_examples.csv').open(encoding='utf-8', newline='') as file:
        return [(features(row['text']), row['message_type'], row['category'])
                for row in csv.DictReader(file)]


def similarity(left, right):
    norm = sqrt(sum(n*n for n in left.values()) * sum(n*n for n in right.values()))
    return sum(n * right[k] for k, n in left.items()) / norm if norm else 0.0


def classify_text(text: str) -> dict:
    """Return nearest labeled example. Confidence is similarity, not probability."""
    query = features(text)
    score, kind, category = max((similarity(query, row), kind, cat)
                                for row, kind, cat in training_set())
    return {
        'message_type': kind if score >= .20 else 'other',
        'category': category if score >= .20 else 'other',
        'confidence': round(score, 3),
        'needs_review': score < .42,
    }
