"""CLIP ViT-B/32 image and text encoders on ONNX Runtime (weights: OpenAI, MIT)."""

from __future__ import annotations

import gzip
import html
import itertools
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from .faces import make_session

CLIP_MODEL = "clip-vit-b32-openai"
CLIP_DIM = 512
CONTEXT = 77
_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
_STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


def preprocess(image: Image.Image) -> np.ndarray:
    w, h = image.size
    scale = 224 / min(w, h)
    resized = image.resize(
        (max(224, round(w * scale)), max(224, round(h * scale))), Image.Resampling.BICUBIC, reducing_gap=3.0
    )
    left, top = (resized.width - 224) // 2, (resized.height - 224) // 2
    arr = np.asarray(resized.crop((left, top, left + 224, top + 224)).convert("RGB"), np.float32) / 255
    return ((arr - _MEAN) / _STD).transpose(2, 0, 1)


def _normalise(x: np.ndarray) -> np.ndarray:
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-9)


class ImageEncoder:
    def __init__(self, path: Path, providers: list[str] | None = None, threads: int = 2) -> None:
        self._session = make_session(path, providers or ["CPUExecutionProvider"], threads)
        self._input = self._session.get_inputs()[0].name

    def encode(self, images: list[Image.Image]) -> np.ndarray:
        batch = np.stack([preprocess(i) for i in images])
        return _normalise(self._session.run(None, {self._input: batch})[0].astype(np.float32))


class TextEncoder:
    def __init__(self, path: Path, vocab: Path, threads: int = 2) -> None:
        self._session = make_session(path, ["CPUExecutionProvider"], threads)
        self._input = self._session.get_inputs()[0].name
        self._tokenizer = Tokenizer(vocab)

    def encode(self, texts: list[str]) -> np.ndarray:
        tokens = np.stack([self._tokenizer.encode_padded(t) for t in texts])
        return _normalise(self._session.run(None, {self._input: tokens})[0].astype(np.float32))


@lru_cache
def _byte_unicode() -> dict[int, str]:
    keep = [*range(ord("!"), ord("~") + 1), *range(ord("¡"), ord("¬") + 1), *range(ord("®"), ord("ÿ") + 1)]
    chars = keep[:]
    extra = 0
    for b in range(256):
        if b not in keep:
            keep.append(b)
            chars.append(256 + extra)
            extra += 1
    return dict(zip(keep, map(chr, chars), strict=True))


class Tokenizer:
    """The byte-pair tokenizer published with CLIP, without the ``regex``/``ftfy`` dependencies."""

    _pattern = re.compile(
        r"<\|startoftext\|>|<\|endoftext\|>|'s|'t|'re|'ve|'m|'ll|'d|[^\W\d_]+|\d|(?:[^\s\w]|_)+",
        re.IGNORECASE,
    )

    def __init__(self, vocab: Path) -> None:
        self._bytes = _byte_unicode()
        lines = gzip.decompress(vocab.read_bytes()).decode("utf-8").split("\n")
        merges = [tuple(m.split()) for m in lines[1 : 49152 - 256 - 2 + 1]]
        symbols = list(self._bytes.values())
        symbols += [s + "</w>" for s in symbols]
        symbols += ["".join(m) for m in merges]
        symbols += ["<|startoftext|>", "<|endoftext|>"]
        self._ids = {s: i for i, s in enumerate(symbols)}
        self._ranks = {m: i for i, m in enumerate(merges)}
        self._cache: dict[str, list[str]] = {}

    def _bpe(self, token: str) -> list[str]:
        if token in self._cache:
            return self._cache[token]
        word = [*token[:-1], token[-1] + "</w>"]
        while len(word) > 1:
            pairs = {(a, b) for a, b in itertools.pairwise(word)}
            best = min(pairs, key=lambda p: self._ranks.get(p, 1 << 30))
            if best not in self._ranks:
                break
            merged: list[str] = []
            i = 0
            while i < len(word):
                if i + 1 < len(word) and (word[i], word[i + 1]) == best:
                    merged.append(word[i] + word[i + 1])
                    i += 2
                else:
                    merged.append(word[i])
                    i += 1
            word = merged
        if len(self._cache) < 20_000:
            self._cache[token] = word
        return word

    def encode(self, text: str) -> list[int]:
        text = unicodedata.normalize("NFC", html.unescape(text))
        text = " ".join(text.split()).lower()
        out: list[int] = []
        for match in self._pattern.findall(text):
            encoded = "".join(self._bytes[b] for b in match.encode("utf-8"))
            out.extend(self._ids[s] for s in self._bpe(encoded))
        return out

    def encode_padded(self, text: str) -> np.ndarray:
        ids = [self._ids["<|startoftext|>"], *self.encode(text)[: CONTEXT - 2], self._ids["<|endoftext|>"]]
        padded = np.zeros(CONTEXT, np.int64)
        padded[: len(ids)] = ids
        return padded
