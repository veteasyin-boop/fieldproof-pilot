"""Local synchronous speech for demo transcript replay only."""

import ctypes as ct
import io
import threading
import wave
from functools import cache
from pathlib import Path

import espeakng_loader as engine

lock = threading.Lock()


@cache
def library() -> tuple:
    lib = engine.load_library()
    hz = lib.espeak_Initialize(
        2, 80, str(Path(engine.get_data_path()).parent).encode(), 0
    )
    if hz < 1 or lib.espeak_SetVoiceByName(b"hi") != 0:
        raise RuntimeError("Hindi voice missing")
    return lib, hz


def render(lines: list[str]) -> bytes:
    with lock:
        lib, hz = library()
        output = io.BytesIO()
        with wave.open(output, "wb") as w:
            w.setparams((1, 2, hz, 0, "NONE", "PCM"))

            @ct.CFUNCTYPE(ct.c_int, ct.c_void_p, ct.c_int, ct.c_void_p)
            def write(ptr: int, count: int, event: int) -> int:
                if ptr:
                    w.writeframesraw(ct.string_at(ptr, count * 2))
                return int(w.tell() >= hz * 180)

            lib.espeak_SetSynthCallback(write)
            raw = "। ".join(lines)[:2000].encode()
            lib.espeak_Synth(raw, ct.c_size_t(len(raw) + 1), 0, 1, 0, 1, None, None)
        return output.getvalue()
