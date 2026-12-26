"""Voz local do Windows via Windows.Media.SpeechSynthesis. Apenas texto simples."""
from contextlib import ExitStack
import ctypes as c
import io
import os
import time
import uuid
import wave

import numpy as np

P = c.c_void_p
U = c.c_uint32
CLASS = "Windows.Media.SpeechSynthesis.SpeechSynthesizer"
INSTALLED = "7d526ecc-7533-4c3f-85be-888c2baeebdc"
SYNTH = "ce9f7c76-97f4-4ced-ad68-d51c458e45c6"
SYNTH2 = "a7c5ecb2-4339-4d6a-bbf8-c7a4f1544c2e"
OPTIONS2 = "1cbef60e-119c-4bed-b118-d250c3a25793"
ASYNC_INFO = "00000036-0000-0000-c000-000000000046"
ISTREAM = "0000000c-0000-0000-c000-000000000046"


def guid(value):
    return (c.c_ubyte*16).from_buffer_copy(uuid.UUID(value).bytes_le)


def check(hr):
    if hr < 0:
        raise OSError("Falha de voz do Windows (0x%08X)." % (hr & 0xffffffff))


def invoke(obj, slot, *args):
    # Cada argumento é um tipo ctypes explícito. Os métodos WinRT começam após
    # os seis métodos IUnknown/IInspectable e os de IStream, após os três de IUnknown.
    vtable = c.cast(obj, c.POINTER(c.POINTER(P))).contents
    func = c.WINFUNCTYPE(c.c_int32, P, *(type(a) for a in args))(vtable[slot])
    return func(obj, *args)


class Speech(ExitStack):
    """Objetos e referências ficam na mesma thread de síntese até o fim da leitura."""
    def __enter__(self):
        super().__enter__()
        try:
            self.api = c.WinDLL("combase.dll")
            hr = self.api.RoInitialize(1)
            if hr >= 0:
                self.callback(self.api.RoUninitialize)
            elif hr != -2147417850:  # RPC_E_CHANGED_MODE em uma thread já inicializada
                check(hr)
            self.kind = self.string(CLASS)
            return self
        except Exception:
            self.close()
            raise

    def string(self, value):
        out = P()
        n = len(value.encode("utf-16-le"))//2
        check(self.api.WindowsCreateString(c.c_wchar_p(value), U(n), c.byref(out)))
        self.callback(self.api.WindowsDeleteString, out)
        return out

    def own(self, ptr):
        if not ptr:
            raise RuntimeError("O Windows não disponibilizou essa voz.")
        self.callback(invoke, ptr, 2)  # Release
        return ptr

    def object(self, src, slot, *args):
        result = P()
        check(invoke(src, slot, *args, c.pointer(result)))
        return self.own(result)

    def interface(self, src, iid):
        return self.object(src, 0, c.pointer(guid(iid)))

    def read_name(self, src, slot):
        item = P()
        check(invoke(src, slot, c.pointer(item)))
        try:
            n = U()
            fn = self.api.WindowsGetStringRawBuffer
            fn.restype = P
            data = fn(item, c.byref(n))
            return c.wstring_at(data, n.value) if data else ""
        finally:
            self.api.WindowsDeleteString(item)

    def voices(self):
        factory = P()
        check(self.api.RoGetActivationFactory(self.kind, c.byref(guid(INSTALLED)), c.byref(factory)))
        items = self.object(self.own(factory), 6)
        size = U()
        check(invoke(items, 7, c.pointer(size)))
        for i in range(size.value):
            info = self.object(items, 6, U(i))
            if self.read_name(info, 8).casefold() == "pt-br":
                name = self.read_name(info, 6).removeprefix("Microsoft ").strip()
                yield name, info

    def synthesize(self, name, text, speed, cancel):
        selected = next((v for n,v in self.voices() if n == name), None)
        if not selected:
            raise RuntimeError(f"A voz {name} não está instalada no Windows.")
        base = P()
        check(self.api.RoActivateInstance(self.kind, c.byref(base)))
        engine = self.interface(self.own(base), SYNTH)
        check(invoke(engine, 8, selected))
        opts = self.object(self.interface(base, SYNTH2), 6)
        options = self.interface(opts, OPTIONS2)
        check(invoke(options, 9, c.c_double(max(.5, min(2., speed)))))
        op = self.object(engine, 6, self.string(text))  # SynthesizeTextToStreamAsync
        info = self.interface(op, ASYNC_INFO)
        status = c.c_int32()
        deadline = time.monotonic()+35
        while True:
            check(invoke(info, 7, c.pointer(status)))
            if status.value:
                break
            if cancel.wait(.012):
                invoke(info, 9)  # Cancel
                return b""
            if time.monotonic() > deadline:
                invoke(info, 9)
                raise TimeoutError("O Windows demorou para gerar o áudio.")
        stream = self.object(op, 8)  # IAsyncOperation.GetResults
        reader = P()
        check(c.WinDLL("shcore.dll").CreateStreamOverRandomAccessStream(
            stream, c.byref(guid(ISTREAM)), c.byref(reader)))
        self.own(reader)
        wave_file = bytearray()
        buf, count = c.create_string_buffer(32768), U()
        while not cancel.is_set():
            check(invoke(reader, 3, c.cast(buf,P), U(len(buf)), c.pointer(count)))
            if not count.value:
                break
            wave_file.extend(buf.raw[:count.value])
            if len(wave_file) > 32*1024*1024:
                raise ValueError("Trecho de áudio grande demais.")
        return wave_file


def available():
    if os.name != "nt":
        return ()
    try:
        with Speech() as tts:
            return tuple(dict.fromkeys(n for n,_ in tts.voices()))
    except (OSError, RuntimeError, AttributeError):
        return ()


def synthesize(name, text, speed, cancel):
    with Speech() as tts:
        raw = tts.synthesize(name, text, speed, cancel)
    if cancel.is_set():
        return np.empty(0, dtype=np.float32), 16000
    with wave.open(io.BytesIO(raw), "rb") as audio:
        if audio.getsampwidth() != 2:
            raise ValueError("A voz do Windows precisa produzir PCM de 16 bits.")
        rate = audio.getframerate()
        data = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
        samples = data.astype(np.float32).reshape(-1,audio.getnchannels()).mean(axis=1)
        return samples / 32768., rate
