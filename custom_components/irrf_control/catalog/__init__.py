"""IR/RF device catalog: types, brands, models and their encoders."""

from __future__ import annotations

from .devices import MODELS
from .model import DeviceModel, DeviceType, Profile

__all__ = [
    "DeviceModel",
    "DeviceType",
    "Profile",
    "brands",
    "get_model",
    "models",
    "types",
]

_BY_ID = {m.id: m for m in MODELS}


def types() -> list[DeviceType]:
    """Device types that have at least one model."""
    return sorted({m.type for m in MODELS})


def brands(device_type: DeviceType | str) -> list[str]:
    """Brands with models of ``device_type``, sorted case-insensitively."""
    return sorted({m.brand for m in MODELS if m.type == device_type}, key=str.casefold)


def models(device_type: DeviceType | str, brand: str) -> list[DeviceModel]:
    """Models of one type and brand."""
    return sorted(
        (m for m in MODELS if m.type == device_type and m.brand == brand),
        key=lambda m: m.model.casefold(),
    )


def get_model(model_id: str) -> DeviceModel:
    """Look up a model by id. Raises KeyError when it is unknown."""
    return _BY_ID[model_id]
