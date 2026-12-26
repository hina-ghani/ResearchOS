"""Two small language models that run on this computer, with no internet and no key.

embed():     turns a text into 384 numbers. Texts with a similar meaning get similar numbers.
             Model: snowflake-arctic-embed-xs, trained to match questions with passages.
relevance(): reads a question and a passage together and scores how well the passage answers it.
             Model: ms-marco-MiniLM-L6-v2. Slower and more precise, so it only sees the best candidates.

Both are stored in the models folder in a compressed form (about 23 MB each).
"""
from functools import lru_cache

import numpy as np
import onnxruntime
from tokenizers import Tokenizer

from .config import MODELS

# How the meaning model wants to be used. "first" means: the first output vector stands for the whole text.
MEANING_MODEL = {"folder": MODELS, "file": "meaning", "read": "first",
                 "question_prefix": "Represent this sentence for searching relevant passages: "}
BATCH = 16


@lru_cache
def _load(folder, name):
    tokenizer = Tokenizer.from_file(str(folder / f"{name}-tokenizer.json"))
    tokenizer.enable_truncation(512)
    tokenizer.enable_padding()
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    model = onnxruntime.InferenceSession(str(folder / f"{name}.onnx"), options, providers=["CPUExecutionProvider"])
    return tokenizer, model, {i.name for i in model.get_inputs()}


def _run(folder, name, inputs):
    tokenizer, model, wanted = _load(folder, name)
    encoded = tokenizer.encode_batch(inputs)
    arrays = {"input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
              "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
              "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64)}
    return model.run(None, {k: v for k, v in arrays.items() if k in wanted})[0], arrays["attention_mask"]


def _in_batches(items, work):
    """Work through similar lengths together, then put the results back in the original order."""
    order = sorted(range(len(items)), key=lambda i: len(str(items[i])))
    results = [None] * len(items)
    for start in range(0, len(order), BATCH):
        group = order[start:start + BATCH]
        for i, result in zip(group, work([items[i] for i in group])):
            results[i] = result
    return results


def embed(texts):
    """One row of 384 numbers per text. Multiplying two rows gives their closeness, from 0 to 1."""
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)

    def work(group):
        output, mask = _run(MEANING_MODEL["folder"], MEANING_MODEL["file"], group)
        if MEANING_MODEL["read"] == "first":
            vectors = output[:, 0]
        else:
            vectors = (output * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    return np.array(_in_batches(list(texts), work), dtype=np.float32)


def embed_question(question):
    return embed([MEANING_MODEL["question_prefix"] + question])[0]


def relevance(question, passages):
    """One score per passage, from about -11 (unrelated) to +10 (answers the question directly)."""
    if not passages:
        return []

    def work(group):
        return _run(MODELS, "reranker", group)[0][:, 0]

    return [float(score) for score in _in_batches([(question, p) for p in passages], work)]
