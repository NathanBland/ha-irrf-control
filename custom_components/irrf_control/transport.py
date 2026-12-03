"""Send catalog timings through a Home Assistant infrared entity."""

from __future__ import annotations

from typing import override

from homeassistant.components import infrared
from homeassistant.core import Context, HomeAssistant
from infrared_protocols.commands import Command


class TimingsCommand(Command):
    """An IR command made of precomputed signed timings."""

    def __init__(self, timings: list[int], *, modulation: int = 38000) -> None:
        """Wrap the timings; repeats are already part of them."""
        super().__init__(modulation=modulation, repeat_count=0)
        self._timings = list(timings)

    @override
    def get_raw_timings(self) -> list[int]:
        """Return the timings."""
        return list(self._timings)


async def async_send_timings(
    hass: HomeAssistant,
    emitter_entity_id: str,
    timings: list[int],
    context: Context | None = None,
) -> None:
    """Send one IR transmission."""
    await infrared.async_send_command(
        hass, emitter_entity_id, TimingsCommand(timings), context=context
    )
