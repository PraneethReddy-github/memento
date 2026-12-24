"""Built-in scene categories and the zero-shot scoring rule used for them and for custom categories."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class BuiltinCategory:
    key: str
    name: str
    prompts: tuple[str, ...]
    threshold: float = 0.5
    #: ``faces`` categories are decided from detected faces instead of the scene model.
    source: str = "clip"


BUILTIN: tuple[BuiltinCategory, ...] = (
    BuiltinCategory(
        "landscapes",
        "Landscapes & mountains",
        (
            "a photo of a mountain landscape",
            "a scenic view of mountains",
            "a panoramic landscape with hills and a valley",
            "a snowy mountain peak",
        ),
    ),
    BuiltinCategory(
        "nature",
        "Nature & forests",
        (
            "a photo of a forest",
            "a photo of trees and plants",
            "a photo of a waterfall in nature",
            "a photo of flowers in a meadow",
        ),
    ),
    BuiltinCategory(
        "wildlife",
        "Animals & wildlife",
        (
            "a photo of an animal",
            "a photo of a bird",
            "a photo of wildlife",
            "a photo of a dog or a cat",
        ),
    ),
    BuiltinCategory(
        "architecture",
        "Architecture & monuments",
        (
            "a photo of a historic building",
            "a photo of a monument",
            "a photo of a castle or a cathedral",
            "a photo of architecture",
        ),
    ),
    BuiltinCategory(
        "food",
        "Food & drinks",
        (
            "a photo of food on a plate",
            "a photo of a meal at a restaurant",
            "a photo of a drink in a glass",
            "a photo of a dessert",
        ),
    ),
    BuiltinCategory(
        "cityscapes",
        "Cityscapes",
        (
            "a photo of a city skyline",
            "a photo of skyscrapers",
            "a photo of a busy city street",
            "an aerial view of a city",
        ),
    ),
    BuiltinCategory(
        "sunsets",
        "Sunrises & sunsets",
        (
            "a photo of a sunset",
            "a photo of a sunrise",
            "a photo of an orange sky at dusk",
        ),
    ),
    BuiltinCategory(
        "night",
        "Night photography",
        (
            "a photo taken at night",
            "a night scene with city lights",
            "a photo of the night sky with stars",
            "fireworks at night",
        ),
    ),
    BuiltinCategory(
        "water",
        "Beaches & lakes",
        (
            "a photo of a beach",
            "a photo of a lake",
            "a photo of the sea and the coast",
            "a photo of a river",
        ),
    ),
    BuiltinCategory(
        "transport",
        "Transportation",
        (
            "a photo of a car",
            "a photo of a train",
            "a photo of an airplane",
            "a photo of a boat",
            "a photo of a bicycle or motorcycle",
        ),
    ),
    BuiltinCategory(
        "activities",
        "Activities",
        (
            "a photo of people playing sports",
            "a photo of people hiking",
            "a photo of people skiing or snowboarding",
            "a photo of people dancing at a party",
            "a photo of someone swimming or surfing",
        ),
    ),
    BuiltinCategory("portraits", "Portraits", (), source="faces"),
    BuiltinCategory("groups", "Group photographs", (), source="faces"),
)

#: Neutral prompts that compete with every category so that unrelated images stay unclassified.
BACKGROUND_PROMPTS: tuple[str, ...] = (
    "a photo",
    "a blurry photo",
    "a photo of an object",
    "a photo of a person",
    "a close-up portrait of a face",
    "a photo of a room indoors",
    "a screenshot of text",
    "a document",
    "a photo of a product",
    "a drawing or an illustration",
)

LOGIT_SCALE = 100.0
MAX_BACKGROUND = 1


def category_scores(images: np.ndarray, prompts: list[np.ndarray], background: np.ndarray) -> np.ndarray:
    """Independent score in [0, 1] per image and category.

    Every category competes against the neutral background prompts only, not against the other categories,
    so that one photograph can be a beach *and* a sunset. The score is a two-way softmax between the best
    prompt of the category and the best background prompt.
    """
    base = (images @ background.T).max(1)
    columns = [(images @ p.T).max(1) if len(p) else np.full(len(images), -1.0, np.float32) for p in prompts]
    margin = (np.stack(columns, 1) - base[:, None]) * LOGIT_SCALE
    return 1 / (1 + np.exp(-np.clip(margin, -30, 30)))


def builtin_vectors() -> dict[str, np.ndarray]:
    """Text vectors shipped with the app; see ``tools/build_category_vectors.py``."""
    from importlib import resources

    from .clip import CLIP_MODEL

    with resources.files(__package__).joinpath(f"data/categories-{CLIP_MODEL}.npz").open("rb") as handle:
        data = np.load(handle)
        return {name: data[name] for name in data.files}
