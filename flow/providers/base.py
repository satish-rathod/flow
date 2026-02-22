"""Protocol definitions for speech providers."""

from typing import Callable, Protocol, runtime_checkable

from flow.stt import STTEvent


@runtime_checkable
class STTProvider(Protocol):
    """Speech-to-text provider interface."""

    async def start(self, on_event: Callable[[STTEvent], None]) -> None: ...
    def stop(self) -> None: ...


@runtime_checkable
class TTSProvider(Protocol):
    """Text-to-speech provider interface."""

    async def speak(self, text: str) -> None: ...
    async def stop(self) -> None: ...
