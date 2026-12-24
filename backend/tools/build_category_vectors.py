"""Precompute the text vectors of the built-in categories.

They ship with the app, so scene classification works without the 254 MB text encoder.
Usage: python tools/build_category_vectors.py MODELS_DIR
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from memento.ml import categories, clip, models

store = models.ModelStore(Path(sys.argv[1]))
text, vocab = store.require("search")
encoder = clip.TextEncoder(text, vocab, threads=4)
arrays = {"background": encoder.encode(list(categories.BACKGROUND_PROMPTS))}
for category in categories.BUILTIN:
    if category.prompts:
        arrays[category.key] = encoder.encode(list(category.prompts))
target = Path(categories.__file__).parent / "data" / f"categories-{clip.CLIP_MODEL}.npz"
np.savez_compressed(target, **{k: v.astype(np.float32) for k, v in arrays.items()})
print(target, target.stat().st_size)
