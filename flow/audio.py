"""Audio device management: mic capture and speaker playback."""

import asyncio
import queue

import numpy as np
import sounddevice as sd


class MicCapture:
    """Captures raw PCM audio from the default microphone via sounddevice."""

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
        blocksize: int = 4096,
    ) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self.blocksize = blocksize
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._stream: sd.RawInputStream | None = None
        self._paused = False

    # -- sounddevice callback (called from audio thread) ------------------

    def _callback(
        self,
        indata: bytes,
        frames: int,
        time_info: object,
        status: sd.CallbackFlags,
    ) -> None:
        """Buffer incoming audio unless paused."""
        if not self._paused:
            self._queue.put(bytes(indata))

    # -- lifecycle --------------------------------------------------------

    def start(self) -> None:
        """Open and start the mic input stream."""
        self._stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="int16",
            blocksize=self.blocksize,
            callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        """Stop and close the mic input stream."""
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def pause(self) -> None:
        """Pause capture — audio callback will silently discard data."""
        self._paused = True

    def resume(self) -> None:
        """Resume capture and drain any stale audio that accumulated."""
        # Drain the queue so callers don't receive old audio
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._paused = False

    # -- async reader -----------------------------------------------------

    async def read_chunk(self) -> bytes:
        """Return the next chunk of raw PCM bytes (blocks until available)."""
        if self._stream is None:
            raise RuntimeError("MicCapture is not started — call start() first")
        loop = asyncio.get_running_loop()

        def _get_with_timeout() -> bytes:
            while True:
                try:
                    return self._queue.get(timeout=0.5)
                except queue.Empty:
                    if self._stream is None or not self._stream.active:
                        raise RuntimeError("MicCapture stream has stopped")

        return await loop.run_in_executor(None, _get_with_timeout)


class Speaker:
    """Plays raw PCM audio on the default speaker via sounddevice."""

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
    ) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self._stream: sd.RawOutputStream | None = None

    # -- lifecycle --------------------------------------------------------

    def start(self) -> None:
        """Open and start the speaker output stream."""
        self._stream = sd.RawOutputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="int16",
        )
        self._stream.start()

    def stop(self) -> None:
        """Stop and close the speaker output stream."""
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def clear(self) -> None:
        """Stop playback immediately and clear any buffered audio."""
        if self._stream and self._stream.active:
            self._stream.abort()

    # -- async writer -----------------------------------------------------

    async def play_chunk(self, pcm_data: bytes) -> None:
        """Write a chunk of raw PCM bytes to the speaker."""
        if self._stream is None:
            raise RuntimeError("Speaker is not started — call start() first")
        loop = asyncio.get_running_loop()
        array = np.frombuffer(pcm_data, dtype=np.int16)
        await loop.run_in_executor(None, self._stream.write, array)
