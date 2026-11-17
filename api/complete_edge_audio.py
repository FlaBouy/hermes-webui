"""Complete Edge audio before HTTP success; cooperative async cancellation only.

The deadline covers stream awaits and custody checks. OS resolver calls and
async-generator/default-executor cleanup can exceed it; this is not a hard
process deadline. No engine fallback or additional provider retry is added.
"""
import asyncio
from contextlib import aclosing
import math
import time


def buffer_edge_audio(comm, *, max_bytes, deadline=None, check=None):
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError('Invalid Edge audio byte cap.')
    if deadline is None:
        deadline = time.monotonic() + 40
    if not math.isfinite(deadline):
        raise ValueError('Invalid Edge audio deadline.')

    def remaining():
        if check is not None:
            check()
        budget = deadline - time.monotonic()
        if budget <= 0:
            raise TimeoutError('Bounded Edge generation deadline exceeded.')
        return budget

    async def collect():
        audio = bytearray()
        remaining()
        # Consume the native async stream directly: stream_sync loses worker
        # exceptions and can wait forever on an empty queue.
        async with aclosing(aiter(comm.stream())) as stream:
            while True:
                budget = remaining()
                try:
                    chunk = await asyncio.wait_for(anext(stream), timeout=budget)
                except StopAsyncIteration:
                    break
                remaining()
                if chunk.get('type') == 'audio' and chunk.get('data'):
                    data = chunk['data']
                    if not isinstance(data, (bytes, bytearray)):
                        raise ValueError('Invalid Edge audio chunk.')
                    if len(data) > max_bytes - len(audio):
                        raise ValueError('Bounded Edge audio response exceeded.')
                    audio.extend(data)
        remaining()
        if not audio:
            raise ValueError('Edge TTS produced no audio.')
        return bytes(audio)

    return asyncio.run(collect())
