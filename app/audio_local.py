"""Microfone contínuo, transcrição local e voz personalizada do Uni."""

from collections import deque
from contextlib import suppress
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import queue
import re
import shutil
import tarfile
import tempfile
import textwrap
import threading
import time
import wave
from urllib.request import Request, urlopen
import zipfile

import numpy as np

from servicos import AppError

RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = RATE * FRAME_MS // 1000
# O tempo de espera é medido no áudio capturado, mesmo em uma máquina ocupada.
IDLE_WITHOUT_TEXT = 200
REVIEW_TAIL = 18
VOSK_NAME = "vosk-model-small-pt-0.3"
# Faber continua sendo a voz padrão para preservar os ajustes anteriores.
DEFAULT_VOICE_MODEL = "pt_BR-faber-medium"
KOKORO_DIR = "kokoro-int8-multi-lang-v1_0"
KOKORO_FILES = ("model.int8.onnx", "tokens.txt", "voices.bin", "espeak-ng-data/phondata",
                "espeak-ng-data/lang/roa/pt-BR", "LICENSE")
# IDs da tabela de locutores de kokoro-int8-multi-lang-v1_0.
KOKORO = {"dora": ("Dora", 42), "alex": ("Alex", 43), "santa": ("Santa", 44)}
VOICE_SAMPLE = "Oi, tudo bem? Vamos conversar um pouco sobre o seu dia?"
PAUSE_CHOICES = (1200, 2000, 3000, 4000)
DEFAULT_PAUSE = 2000


@dataclass(frozen=True)
class VoiceProfile:
    speed: int = 80       # porcentagem da velocidade original
    pitch: int = 19       # décimos de semitom
    timbre: int = 15      # décimos de dB de presença
    volume: int = 100     # porcentagem da amplitude

    speaker: str = "faber"

    @property
    def pitch_ratio(self):
        return 2 ** (self.pitch / 120)

    @property
    def synthesis_speed(self):
        # Compensar a mudança de tom sem acelerar a fala.
        return (self.speed / 100) / self.pitch_ratio


VOICE_LIMITS = {"speed": (65, 115), "pitch": (-40, 50),
                "timbre": (-40, 40), "volume": (0, 100)}
DEFAULT_VOICE = VoiceProfile()


def voice_choices():
    import voz_windows
    result = {"faber": "Faber  ·  Piper"}
    result.update(("win:" + name, name + "  ·  Windows") for name in voz_windows.available())
    result.update((key, name + "  ·  Kokoro") for key, (name, _) in KOKORO.items())
    return result


def voice_defaults(speaker):
    if speaker in KOKORO:
        return VoiceProfile(95, 0, 0, 100, speaker)
    if speaker.startswith("win:"):
        return VoiceProfile(105, 0, 0, 100, speaker)
    return DEFAULT_VOICE


def voice_profile(speaker="faber", **values):
    default = voice_defaults(speaker)
    clean = {"speaker": default.speaker}
    for key, (minimum, maximum) in VOICE_LIMITS.items():
        fallback = getattr(default, key)
        try:
            value = int(values.get(key, fallback))
        except (TypeError, ValueError, OverflowError):
            value = fallback
        clean[key] = max(minimum, min(maximum, value))
    return VoiceProfile(**clean)


PIPER_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
WHISPER_URL = "https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base/resolve/main/"
CHECKSUMS = {
    KOKORO_DIR + ".tar.bz2": "72c347230107ef8a31098ec4d468a605244beef5f1ed00db97efa13518800653",
    VOSK_NAME + ".zip": "6e1ce909032e1afa7a88e68a3d628ecafff302bdf195befab308826c395e93b7",
    "vits-piper-pt_BR-faber-medium.tar.bz2": "7add3f923ad6bc25ca8a192805fd1a64d1b3893e4611c4a9719545a825039a83",
    "base-decoder.int8.onnx": "9759d217388a01b3a4c7c15533201067b48ae819c4daafc8624e64b9409dc02d",
    "base-encoder.int8.onnx": "0b8fb1304b6109976038efff5ace81720e00386f3ff6b54ee8c75291ca0a1e11",
    "base-tokens.txt": "b34b360dbb493e781e479794586d661700670d65564001f23024971d1f2fa126",
}


def asset_root():
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / ".local" / "share") / "Uni"


def models_cache(root=None):
    if root is not None:
        return Path(root) / "modelos"
    packaged = os.environ.get("UNI_HOME")
    return (Path(packaged) if packaged else asset_root()) / "modelos"


def diagnostic(message, error):
    first_line = str(error).splitlines()
    detail = first_line[0].strip()[:145] if first_line else type(error).__name__
    return AppError(f"{message} {detail}".strip())


class DownloadCancelled(Exception):
    pass


def download(cache, filename, url, cancel, max_bytes, *, optional_voice=False):
    target = cache / filename
    expected_hash = CHECKSUMS[filename]
    if target.is_file():
        with target.open("rb") as existing:
            if hashlib.file_digest(existing, "sha256").hexdigest() == expected_hash:
                return target
    if os.environ.get("UNI_HOME") and not optional_voice:
        raise AppError(f"Recurso de áudio ausente ou inválido: {filename}. Execute Preparar-Uni.cmd para instalar os recursos de voz.")
    cache.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"User-Agent": "Uni-local/0.1"})
    temporary = None
    digest = hashlib.sha256()
    try:
        with tempfile.NamedTemporaryFile(dir=cache, suffix=".download", delete=False) as output:
            temporary = Path(output.name)
            with urlopen(request, timeout=30) as response:
                while True:
                    if cancel.is_set():
                        raise DownloadCancelled
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    if output.tell() + len(chunk) > max_bytes:
                        raise ValueError("O tamanho do arquivo excedeu o esperado.")
                    output.write(chunk)
                    digest.update(chunk)
            if digest.hexdigest() != expected_hash:
                raise ValueError("O arquivo baixado não corresponde ao modelo esperado.")
        temporary.replace(target)
        return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def unpack(cache, name, archive, expected_files, cancel=None):
    target = cache / name
    if all((target / child).is_file() for child in expected_files):
        return target
    with tempfile.TemporaryDirectory(dir=cache) as folder:
        folder = Path(folder)
        extracted_size = 0

        def install(entry_name, is_dir, size, reader):
            nonlocal extracted_size
            if cancel is not None and cancel.is_set():
                raise DownloadCancelled
            parts = PurePosixPath(entry_name).parts
            if (not parts or parts[0] != name or ".." in parts
                    or ":" in entry_name or chr(92) in entry_name):
                raise ValueError("O arquivo do modelo contém um caminho inesperado.")
            extracted_size += size
            if extracted_size > (215_000_000 if name == KOKORO_DIR else 125_000_000):
                raise ValueError("O modelo descompactado excedeu o tamanho esperado.")
            output = folder.joinpath(*parts)
            if is_dir:
                output.mkdir(parents=True, exist_ok=True)
            else:
                output.parent.mkdir(parents=True, exist_ok=True)
                with reader() as data, output.open("wb") as file:
                    shutil.copyfileobj(data, file)

        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as source:
                for entry in source.infolist():
                    install(entry.filename, entry.is_dir(), entry.file_size, lambda: source.open(entry))
        else:
            with tarfile.open(archive, "r:bz2") as source:
                for entry in source:
                    if entry.isdir() or entry.isfile():
                        install(entry.name, entry.isdir(), entry.size, lambda: source.extractfile(entry))
        if not all((folder / name / child).is_file() for child in expected_files):
            raise ValueError("O pacote do modelo está incompleto.")
        (folder / name).replace(target)
    return target


def vosk_folder(cache, cancel):
    filename = VOSK_NAME + ".zip"
    if (cache / VOSK_NAME / "final.mdl").is_file():
        return cache / VOSK_NAME
    archive = download(cache, filename, f"https://alphacephei.com/vosk/models/{filename}",
                       cancel, 52_000_000)
    return unpack(cache, VOSK_NAME, archive, ("final.mdl", "mfcc.conf"))


def piper_folder(cache, cancel):
    model = DEFAULT_VOICE_MODEL
    name = "vits-piper-" + model
    filename = name + ".tar.bz2"
    expected = (model + ".onnx", "tokens.txt", "espeak-ng-data/phondata")
    root = cache / name
    if all((root / child).is_file() for child in expected):
        return root
    archive = download(cache, filename, PIPER_URL + filename, cancel, 82_000_000)
    return unpack(cache, name, archive, expected)


class EchoReference:
    """Amostras que foram agendadas para sair nos alto-falantes."""

    def __init__(self):
        self.frames = deque(maxlen=36)
        self.lock = threading.Lock()
        self.play_until = 0.0
        self.meter = (0.,0.)

    def observe_input(self, pcm, voiced, stamp):
        # Só o nível de um quadro pós-filtro, sem armazenar áudio adicional.
        amplitude = np.std(np.frombuffer(pcm,dtype="<i2")) if voiced else 0.
        self.meter = (stamp, min(1.,float(amplitude/2300.)**.67))

    def input_level(self, stamp):
        t, level = self.meter
        return level if 0. <= stamp-t < .16 else 0.

    def write(self, start, rate, pcm):
        with self.lock:
            self.frames.append((start, rate, pcm))
            self.play_until = start + len(pcm) / (2 * rate)

    def window(self, start, samples):
        with self.lock:
            snapshot = tuple(self.frames)
            playing = self.play_until > start - 0.23
        result = np.zeros(samples, dtype=np.int16)
        if not playing:
            return result, False
        end = start + samples / RATE
        for stamp, rate, pcm in snapshot:
            length = len(pcm) // 2
            if stamp >= end or stamp + length / rate <= start:
                continue
            first = max(0, round((stamp - start) * RATE))
            last = min(samples, round((stamp + length / rate - start) * RATE))
            positions = (start - stamp) * rate + np.arange(first, last) * (rate / RATE)
            source = np.frombuffer(pcm, dtype="<i2")
            result[first:last] = np.interp(positions, np.arange(length), source)
        return result, playing

    def voice_level(self, stamp):
        # O brilho acompanha a amostra agendada para este instante no alto-falante.
        audio, _ = self.window(stamp - 0.018, 320)
        level = np.linalg.norm(audio.astype(np.float32)) / np.sqrt(len(audio))
        return float(np.clip((level - 125) / 4200, 0, 1) ** 0.65)


class EchoFilter:
    def __init__(self, reference):
        self.reference = reference
        self.processor = None
        try:
            from pywebrtc_audio import AudioProcessor

            self.processor = AudioProcessor(
                sample_rate=RATE, num_channels=1, echo_cancellation=True,
                noise_suppression=True, high_pass_filter=True, ns_level=2, stream_delay_ms=15,
            )
        except (ImportError, OSError):
            # A comparação com o áudio reproduzido continua disponível sem o filtro nativo.
            pass

    def clean(self, pcm, stamp):
        near = np.frombuffer(pcm, dtype="<i2")
        back = 1920
        bank, playing = self.reference.window(stamp - back / RATE, back + len(near))
        clean = self.processor.process(near, bank[back:]) if self.processor else near
        if not playing:
            return pcm, False
        # A referência recente também ajuda a descartar eco residual na detecção de fala.
        render = bank[::4].astype(np.float32)
        capture = near[::4].astype(np.float32)
        correlations = np.correlate(render, capture, mode="valid")
        square = np.concatenate(([0.0], np.cumsum(render * render, dtype=np.float64)))
        energy = np.sum(capture * capture, dtype=np.float64)
        if energy > 1e6:
            windows = square[len(capture):] - square[:-len(capture)]
            scores = np.abs(correlations) / np.sqrt(np.maximum(windows * energy, 1.0))
            best = int(np.argmax(scores))
            if scores[best] > 0.94:
                clean = np.zeros_like(near)
            elif scores[best] > 0.76:
                start = best * 4
                reference = bank[start:start + len(near)].astype(np.float32)
                raw = near.astype(np.float32)
                strength = np.dot(raw, reference) / max(1.0, np.dot(reference, reference))
                residual = raw - strength * reference
                if np.std(residual) < np.std(clean):
                    clean = np.clip(residual, -32768, 32767).astype(np.int16)
        return clean.tobytes(), playing


_NON_SPEECH = re.compile(r"[<\[(](?:unk|noise|silence|music|ruído|música|silêncio)[>\])]", re.I)


def recognized_text(text):
    clean = _NON_SPEECH.sub("", text).strip()
    return clean if any(char.isalnum() for char in clean) else ""


# Ganhar um pouco de tempo quando a última palavra costuma ligar duas frases.
_UNFINISHED = re.compile(
    r"\b(?:e|eu|mas|ou|que|porque|se|quando|como|então|para|pra|com|por|de|do|da|um|uma|queria|quero|preciso|sobre|você|é|em|no|na|também)$",
    re.IGNORECASE,
)


class Dictation:
    def __init__(self, recognizer, emit, pause_ms=DEFAULT_PAUSE):
        self.pause_ms = pause_ms
        self.recognizer = recognizer
        self.emit = emit
        self.reset()

    def reset(self, keep_pre_roll=False):
        if not keep_pre_roll:
            self.pre_roll = deque(maxlen=26)
        self.decoder = None
        self.stable = []
        self.audio = []
        self.silent = 0
        self.last_display = ""
        self.previous_words = []
        self.partial_progress = 0
        self.last_text_frame = 0
        self.confirmed_text = ""
        self.levels = deque(maxlen=165)
        self.last_voice = 0
        self.last_change = 0

    def _remember(self, pcm, voiced):
        self.levels.append((voiced, float(np.std(np.frombuffer(pcm,dtype="<i2")))))
        if voiced:
            self.last_voice = len(self.audio)+1

    def _background_only(self, frames):
        # Só uma transcrição parada não prova que o usuário terminou. Também
        # exigimos nível praticamente constante ou apenas alguns ruídos isolados.
        if len(self.levels) < frames:
            return False
        recent = list(self.levels)[-frames:]
        count = sum(v for v,_ in recent)
        if count <= frames*.15 and self.silent >= 11:
            return True
        levels = np.asarray([rms for _,rms in recent])
        lo,hi = np.quantile(levels,[.12,.88])
        if hi < 1:
            return self.silent > 0
        return (hi < max(1.,lo)*1.8 and np.max(levels[-11:]) < hi*1.8
                and float(np.std(levels)) < .34*hi)

    def accept(self, pcm, voiced, playing):
        self.pre_roll.append((pcm, voiced))
        if self.decoder is None:
            limit = 8 if playing else 4
            if not voiced or sum(flag for _, flag in list(self.pre_roll)[-10:]) < limit:
                return
            self.decoder = self.recognizer()
            for frame, flag in self.pre_roll:
                self._remember(frame, flag)
                self.decode(frame)
            return
        self.silent = 0 if voiced else self.silent + 1
        self._remember(pcm, voiced)
        self.decode(pcm)
        text_pause = len(self.audio) - self.last_text_frame
        recent = self.last_display or self.confirmed_text
        extra = 700 if _UNFINISHED.search(recent[-40:].strip()) else 0
        pause = (self.pause_ms + extra + FRAME_MS-1)//FRAME_MS
        # O VAD pode desligar durante uma sílaba baixa. Palavras novas também
        # prolongam a captura. Um resultado parcial do Vosk não encerra o turno.
        quiet = (self.silent >= pause and text_pause >= 22
                 and len(self.audio)-self.last_change >= 18)
        noise = (bool(self.confirmed_text) and text_pause >= max(100,pause+27)
                 and len(self.audio)%4 == 0 and self._background_only(pause))
        if quiet or noise:
            final = recognized_text(json.loads(self.decoder.FinalResult()).get("text", ""))
            text = " ".join((*self.stable, final)).strip() or self.last_display or self.confirmed_text
            if self.last_display and not final and self.last_display.startswith(text+" "):
                text = self.last_display
            if text:
                self.confirm(text)
                # Guardar o áudio da última sílaba para a revisão. Nunca podar
                # por falta de palavras novas enquanto ainda houver fala.
                keep_until = len(self.audio)
                if quiet:
                    keep_until = min(keep_until, max(self.last_voice+REVIEW_TAIL,
                                                      self.last_text_frame+10))
                self.emit("final", (text, b"".join(self.audio[:keep_until])))
            self.reset()
        elif not self.confirmed_text and text_pause >= IDLE_WITHOUT_TEXT:
            self.reset(keep_pre_roll=True)

    def decode(self, pcm):
        self.audio.append(pcm)
        if self.decoder.AcceptWaveform(pcm):
            text = recognized_text(json.loads(self.decoder.Result()).get("text", ""))
            if text:
                self.last_text_frame = len(self.audio)
                self.stable.append(text)
                self.confirm(text)
            self.previous_words = []
            self.partial_progress = 0
        if len(self.audio) % 4 == 0:
            partial = recognized_text(json.loads(self.decoder.PartialResult()).get("partial", ""))
            words = re.findall(r"[^\W_]+", partial.casefold())
            # Só palavras presentes em duas hipóteses sucessivas representam
            # avanço: volume constante ou hipóteses que oscilam não bastam.
            common = 0
            for old, new in zip(self.previous_words, words):
                if old != new:
                    break
                common += 1
            if common > self.partial_progress:
                self.partial_progress = common
                self.last_text_frame = len(self.audio)
            if self.silent < 8 and any(len(word) > 1 for word in words[:common]):
                self.confirm(partial)
            if words and words != self.previous_words and len(words) >= self.partial_progress:
                # Uma nova hipótese protege a retomada antes da próxima confirmação.
                if self.confirmed_text and self.silent <= 6:
                    self.last_change = len(self.audio)
            self.previous_words = words
            display = " ".join((*self.stable, partial)).strip()
            if self.confirmed_text and display and display != self.last_display:
                self.last_display = display
                self.emit("partial", display)

    def confirm(self, text):
        if not self.confirmed_text and text:
            self.confirmed_text = text
            self.last_text_frame = len(self.audio)
            self.emit("speaking", text)


def has_speech(vad, pcm):
    # O VAD pode marcar ruído digital muito baixo como fala após o fim do eco.
    speech = vad.is_speech(pcm, RATE)
    return speech and np.std(np.frombuffer(pcm, dtype="<i2")) >= 60


class VoiceInput:
    def __init__(self, reference, root=None):
        self.cache = models_cache(root)
        self.reference = reference
        self.asr = None
        self.pause_ms = DEFAULT_PAUSE
        self.lock = threading.Lock()

    def run(self, cancel, emit):
        try:
            self._run(cancel, emit)
        except DownloadCancelled:
            pass
        except Exception as error:
            if not cancel.is_set():
                emit("error", error if isinstance(error, AppError)
                     else diagnostic("Falha na escuta local.", error))

    def _run(self, cancel, emit):
        with self.lock:
            if cancel.is_set():
                return
            try:
                import sounddevice as sd
                import vosk
                import webrtcvad
                echo = EchoFilter(self.reference)
            except (ImportError, OSError) as error:
                raise diagnostic("As bibliotecas de áudio não carregaram.", error) from error
            if self.asr is None:
                emit("loading", "Preparando a transcrição ao vivo em português…")
                vosk.SetLogLevel(-1)
                self.asr = vosk.Model(str(vosk_folder(self.cache, cancel)))
            if cancel.is_set():
                return
            process = Dictation(lambda: vosk.KaldiRecognizer(self.asr, RATE), emit)
            audio = queue.Queue(maxsize=220)

            def capture(data, _frames, info, _status):
                stamp = time.monotonic() + (info.inputBufferAdcTime - info.currentTime)
                with suppress(queue.Full):
                    audio.put_nowait((bytes(data), stamp))

            try:
                native_rate = round(sd.query_devices(kind="input")["default_samplerate"])
                try:
                    sd.check_input_settings(channels=1, dtype="int16", samplerate=RATE)
                    native_rate = RATE
                except sd.PortAudioError:
                    pass
                native_samples = round(native_rate * FRAME_MS / 1000)
                positions = np.arange(FRAME_SAMPLES) * (native_samples / FRAME_SAMPLES)
                native_positions = np.arange(native_samples)
                vad = webrtcvad.Vad(2)
                with sd.RawInputStream(
                    channels=1, dtype="int16", samplerate=native_rate,
                    blocksize=native_samples, callback=capture,
                ) as stream:
                    emit("ready", None)
                    while not cancel.is_set():
                        try:
                            pcm, stamp = audio.get(timeout=0.12)
                        except queue.Empty:
                            if not stream.active:
                                raise AppError("O microfone perdeu a conexão. Ative-o de novo.") from None
                            continue
                        if len(pcm) != 2 * native_samples:
                            continue
                        if native_rate != RATE:
                            samples = np.frombuffer(pcm, dtype="<i2")
                            pcm = np.interp(positions, native_positions, samples).astype("<i2").tobytes()
                        cleaned, playing = echo.clean(pcm, stamp)
                        voiced = has_speech(vad, cleaned)
                        self.reference.observe_input(cleaned, voiced, time.monotonic())
                        process.pause_ms = self.pause_ms
                        process.accept(cleaned, voiced, playing)
            except (sd.PortAudioError, ValueError) as error:
                raise diagnostic("O microfone não abriu ou perdeu a conexão.", error) from error


def review_chunks(pcm):
    """Dividir a revisão perto de uma pausa. O envio continua sendo único."""
    # Whisper trabalha com janelas curtas. Preferir uma pausa entre 18 e 26 s.
    signal = np.frombuffer(pcm,dtype="<i2")
    start = 0
    overlap = False
    while len(signal)-start > RATE*27:
        a = start + 18*RATE
        b = start + 26*RATE
        size = RATE//50
        blocks = signal[a:b].reshape(-1,size).astype(np.float32)
        rms = np.std(blocks,axis=1)
        avg = np.convolve(rms,np.ones(10)/10,mode="valid")
        # Entre duas pausas equivalentes, preferir a mais tardia.
        pos = len(avg)-1-int(np.argmin(avg[::-1]))
        split = a+(pos+5)*size
        low = avg[pos] < max(90.,np.quantile(rms,.8)*.13)
        if not low:
            split = b
        yield signal[start:split],overlap
        start = split if low else split-RATE
        overlap = not low
    if start<len(signal):
        yield signal[start:],overlap


def join_review(left, right, overlap):
    if not (left and right and overlap):
        return (left+" "+right).strip()
    a,b = left.split(),right.split()
    def norm(parts):
        return [re.sub(r"[^\w]","",w.casefold()) for w in parts]
    for n in range(min(14,len(a),len(b)),0,-1):
        if norm(a[-n:]) == norm(b[:n]):
            b = b[n:]
            break
    return " ".join(a+b)


def reviewed_or_original(original, revision):
    """Conservar a fala inteira caso a revisão omita palavras ou repetições."""
    if not revision or not revision.strip():
        return original
    before = re.findall(r"\w+",original.casefold())
    after = re.findall(r"\w+",revision.casefold())
    if not after or (len(before) >= 5 and len(after) < .75*len(before)):
        return original
    if len(before) - len(after) >= 2 and before[:len(after)] == after:
        return original
    return revision.strip()


class TranscriptReview:
    def __init__(self, root=None):
        self.cache = models_cache(root) / "whisper-base"
        self.model = None
        self.lock = threading.Lock()

    def revise(self, pcm, cancel):
        with self.lock:
            if cancel.is_set():
                return ""
            if self.model is None:
                import sherpa_onnx as sherpa

                files = ("base-encoder.int8.onnx", "base-decoder.int8.onnx", "base-tokens.txt")
                paths = [
                    str(download(self.cache, name, WHISPER_URL + name, cancel, 150_000_000))
                    for name in files
                ]
                self.model = sherpa.OfflineRecognizer.from_whisper(
                    *paths, language="pt", task="transcribe", num_threads=2, provider="cpu"
                )
            if cancel.is_set():
                return ""
            result = ""
            for samples,overlap in review_chunks(pcm):
                if cancel.is_set():
                    return ""
                stream = self.model.create_stream()
                stream.accept_waveform(RATE, samples.astype(np.float32) / 32768)
                self.model.decode_stream(stream)
                text = stream.result.text.strip()
                if not text or re.fullmatch(r"\s*[\[(].*[)\]]\s*[.!]?",text):
                    # Não substituir o texto completo do Vosk por revisão incompleta.
                    return ""
                result = join_review(result,text,overlap)
            return result


# Unicode 17.0 Emoji property (emoji-data.txt). Digits, # and * are
# removed only when they form a keycap emoji. See Licencas/Unicode-LICENSE.txt.
_EMOJI = re.compile(
    r"[0-9#*]\ufe0f?\u20e3|["
    r"\u00A9\u00AE\u203C\u2049\u2122\u2139\u2194-\u2199\u21A9-\u21AA\u231A-\u231B"
    r"\u2328\u23CF\u23E9-\u23F3\u23F8-\u23FA\u24C2\u25AA-\u25AB\u25B6\u25C0"
    r"\u25FB-\u25FE\u2600-\u2604\u260E\u2611\u2614-\u2615\u2618\u261D\u2620"
    r"\u2622-\u2623\u2626\u262A\u262E-\u262F\u2638-\u263A\u2640\u2642\u2648-\u2653"
    r"\u265F-\u2660\u2663\u2665-\u2666\u2668\u267B\u267E-\u267F\u2692-\u2697\u2699"
    r"\u269B-\u269C\u26A0-\u26A1\u26A7\u26AA-\u26AB\u26B0-\u26B1\u26BD-\u26BE"
    r"\u26C4-\u26C5\u26C8\u26CE-\u26CF\u26D1\u26D3-\u26D4\u26E9-\u26EA"
    r"\u26F0-\u26F5\u26F7-\u26FA\u26FD\u2702\u2705\u2708-\u270D\u270F\u2712\u2714"
    r"\u2716\u271D\u2721\u2728\u2733-\u2734\u2744\u2747\u274C\u274E\u2753-\u2755"
    r"\u2757\u2763-\u2764\u2795-\u2797\u27A1\u27B0\u27BF\u2934-\u2935\u2B05-\u2B07"
    r"\u2B1B-\u2B1C\u2B50\u2B55\u3030\u303D\u3297\u3299\U0001F004\U0001F0CF"
    r"\U0001F170-\U0001F171\U0001F17E-\U0001F17F\U0001F18E\U0001F191-\U0001F19A"
    r"\U0001F1E6-\U0001F1FF\U0001F201-\U0001F202\U0001F21A\U0001F22F"
    r"\U0001F232-\U0001F23A\U0001F250-\U0001F251\U0001F300-\U0001F321"
    r"\U0001F324-\U0001F393\U0001F396-\U0001F397\U0001F399-\U0001F39B"
    r"\U0001F39E-\U0001F3F0\U0001F3F3-\U0001F3F5\U0001F3F7-\U0001F4FD"
    r"\U0001F4FF-\U0001F53D\U0001F549-\U0001F54E\U0001F550-\U0001F567"
    r"\U0001F56F-\U0001F570\U0001F573-\U0001F57A\U0001F587\U0001F58A-\U0001F58D"
    r"\U0001F590\U0001F595-\U0001F596\U0001F5A4-\U0001F5A5\U0001F5A8"
    r"\U0001F5B1-\U0001F5B2\U0001F5BC\U0001F5C2-\U0001F5C4\U0001F5D1-\U0001F5D3"
    r"\U0001F5DC-\U0001F5DE\U0001F5E1\U0001F5E3\U0001F5E8\U0001F5EF\U0001F5F3"
    r"\U0001F5FA-\U0001F64F\U0001F680-\U0001F6C5\U0001F6CB-\U0001F6D2"
    r"\U0001F6D5-\U0001F6D8\U0001F6DC-\U0001F6E5\U0001F6E9\U0001F6EB-\U0001F6EC"
    r"\U0001F6F0\U0001F6F3-\U0001F6FC\U0001F7E0-\U0001F7EB\U0001F7F0"
    r"\U0001F90C-\U0001F93A\U0001F93C-\U0001F945\U0001F947-\U0001F9FF"
    r"\U0001FA70-\U0001FA7C\U0001FA80-\U0001FA8A\U0001FA8E-\U0001FAC6\U0001FAC8"
    r"\U0001FACD-\U0001FADC\U0001FADF-\U0001FAEA\U0001FAEF-\U0001FAF8"
    r"\uFE0E\uFE0F\u200D\U000E0020-\U000E007F]"
)
_EMOTICON = re.compile(
    r"(?<!\d)(?:[:;=][-^'o]?(?:[()]+|[DPo/\\|*3])|[8B]-[)(DP])(?=$|[\s.,!?;:)\]}])"
    r"|(?<!\w)(?:xD|[Tt]_[Tt]|[oO0]_[oO0]|\^_\^|<3|\\o/|¯\\_\(ツ\)_/¯)(?!\w)",
    re.IGNORECASE,
)
_EMOJI_SHORTCODE = re.compile(r"(?<![:/]):[^\W\d_][\w+-]*:", re.UNICODE)
_EXPRESSION_NAME = re.compile(
    r"\[\[\s*(?:neutral|neutro|happy|feliz|alegria|calm|calma|concerned|"
    r"preocupado|preocupação|surprised|surpresa|curious|curioso|triste|sorriso|"
    r"sorrindo|risos|sad|angry|raiva)\s*\]\]",
    re.IGNORECASE,
)
_EMPTY_MARKER = re.compile(r"\[+\s*\]+|\(\s*\)")


def speech_text(text):
    """Prepara somente o conteúdo falado, mantendo texto e expressões no chat."""
    from aparencia import extract_expressions
    from fala_texto import prose_only
    text = extract_expressions(prose_only(text))[1]
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = _EMOJI.sub(" ", text)
    text = _EMOJI_SHORTCODE.sub(" ", text)
    text = _EMOTICON.sub(" ", text)
    text = _EXPRESSION_NAME.sub(" ", text)
    text = _EMPTY_MARKER.sub(" ", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s+|[*`]", "", text)
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" +([,.!?;:])", r"\1", text).strip()
    return text if any(char.isalnum() for char in text) else ""


def nimbo_voice_pcm(samples, source_rate, output_rate, profile=DEFAULT_VOICE):
    """Ajusta tom, timbre e volume sobre o áudio de qualquer uma das vozes.

    O sintetizador gera a fala com uma pequena compensação de
    duração. A mudança de frequência desloca também os formantes; uma
    equalização suave mantém a voz inteligível em alto-falantes pequenos.
    """
    samples = np.asarray(samples, dtype=np.float32)
    if not samples.size:
        return b""
    samples = np.nan_to_num(samples, nan=0.0, posinf=0.0, neginf=0.0)
    effective_rate = source_rate * profile.pitch_ratio
    # A margem silenciosa evita artefatos de borda na equalização FFT.
    pad = max(1, round(source_rate * 0.025))
    padded = np.pad(samples, (pad, pad))
    spectrum = np.fft.rfft(padded)
    frequencies = np.fft.rfftfreq(len(padded), d=1 / effective_rate)
    # Remover apenas o excesso de graves e realçar delicadamente a presença.
    safe_freq = np.maximum(frequencies, 1.0)
    bass = np.exp(-0.5 * (np.log2(safe_freq / 190.0) / 0.95) ** 2)
    presence = np.exp(-0.5 * (np.log2(safe_freq / 2100.0) / 1.05) ** 2)
    brightness = profile.timbre / 10
    gain = 10 ** ((-1.13 * brightness * bass + brightness * presence) / 20)
    # Filtro anti-alias suave antes da nova taxa de reprodução.
    limit = min(output_rate, effective_rate) * 0.5
    cutoff = np.clip((limit - frequencies) / max(1.0, limit * 0.12), 0, 1)
    gain *= (0.5 - 0.5 * np.cos(np.pi * cutoff))
    gain[0] = 0
    shaped = np.fft.irfft(spectrum * gain, n=len(padded))[pad:pad+len(samples)]
    positions = np.arange(max(1, round(len(samples) * output_rate / effective_rate)))
    result = np.interp(positions * effective_rate / output_rate, np.arange(len(shaped)), shaped)
    peak = np.max(np.abs(result))
    if peak > 0.96:
        result *= 0.96 / peak
    return (result * (profile.volume / 100) * 32767).astype("<i2").tobytes()


class VoiceOutput:
    def __init__(self, reference, root=None):
        self.cache = models_cache(root)
        self.reference = reference
        self.voice = None
        self.engine = None
        self.lock = threading.Lock()
        self.samples = self.cache.parent / "Amostras"

    def has_piper(self):
        root = self.cache / ("vits-piper-" + DEFAULT_VOICE_MODEL)
        return all((root / name).is_file() for name in (
            DEFAULT_VOICE_MODEL + ".onnx", "tokens.txt", "espeak-ng-data/phondata"))
    
    def has_kokoro(self):
        return all((self.cache / KOKORO_DIR / file).is_file() for file in KOKORO_FILES)

    def install_kokoro(self, cancel):
        # Apenas por solicitação explícita. A reprodução nunca baixa vozes.
        if self.has_kokoro():
            return
        filename = KOKORO_DIR + ".tar.bz2"
        archive = download(self.cache, filename, PIPER_URL + filename, cancel, 135_000_000,
                           optional_voice=True)
        if cancel.is_set():
            raise DownloadCancelled
        unpack(self.cache, KOKORO_DIR, archive, KOKORO_FILES, cancel)

    def neural(self, engine, cancel):
        if self.voice is not None and self.engine == engine:
            return self.voice
        import sherpa_onnx as sh
        # O processo carrega no máximo um modelo de síntese neural por vez.
        self.engine = self.voice = None
        if engine == "kokoro":
            if not self.has_kokoro():
                raise AppError("Em Áudio, abra Vozes e ajustes para baixar as vozes Kokoro.")
            root = self.cache / KOKORO_DIR
            params = dict(kokoro=sh.OfflineTtsKokoroModelConfig(
                model=str(root / "model.int8.onnx"), voices=str(root / "voices.bin"),
                tokens=str(root / "tokens.txt"), lang="pt-br", data_dir=str(root / "espeak-ng-data")))
            threads = min(4, max(1, (os.cpu_count() or 4) // 2))
        else:
            root = piper_folder(self.cache, cancel)
            params = dict(vits=sh.OfflineTtsVitsModelConfig(
                model=str(root / (DEFAULT_VOICE_MODEL + ".onnx")), length_scale=1.0,
                tokens=str(root / "tokens.txt"), data_dir=str(root / "espeak-ng-data")))
            threads = 2
        config = sh.OfflineTtsConfig(model=sh.OfflineTtsModelConfig(**params,num_threads=threads))
        if not config.validate():
            raise AppError("Os arquivos da voz em português estão incompletos.")
        self.voice = sh.OfflineTts(config)
        self.engine = engine
        return self.voice

    def render_part(self, text, profile, cancel):
        key = profile.speaker
        if key.startswith("win:"):
            import voz_windows
            return voz_windows.synthesize(key[4:], text, profile.synthesis_speed, cancel)
        engine = "kokoro" if key in KOKORO else "piper"
        tts = self.neural(engine, cancel)
        if cancel.is_set():
            raise DownloadCancelled
        sid = KOKORO[key][1] if engine == "kokoro" else 0
        samples = tts.generate(text, sid=sid, speed=profile.synthesis_speed).samples
        return np.asarray(samples, dtype=np.float32), tts.sample_rate

    def sample_path(self, key):
        # Nomes fixos, sem caminhos vindos da conversa ou das preferências.
        names = {"win:Maria":"Maria", "win:Daniel":"Daniel", "faber":"Faber"}
        names.update((key, name) for key,(name,_) in KOKORO.items())
        return self.samples / (names[key] + ".wav") if key in names else None

    def sample(self, text, profile):
        if text != VOICE_SAMPLE or profile != voice_defaults(profile.speaker):
            return None
        file = self.sample_path(profile.speaker)
        if not file or not file.is_file():
            return None
        try:
            with wave.open(str(file), "rb") as wav:
                rate = wav.getframerate()
                if (wav.getnchannels() == 1 and wav.getsampwidth() == 2 and
                        8000 <= rate <= 48000 and 0 < wav.getnframes() <= 20*rate):
                    return wav.readframes(wav.getnframes()),rate
        except (wave.Error, OSError, EOFError):
            pass
        return None

    def render(self, text, profile, cancel, *, demo=False):
        if demo:
            cached = self.sample(text, profile)
            if cached:
                yield cached
                return
        width = 125 if profile.speaker in KOKORO else 220
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            for part in textwrap.wrap(sentence, width=width, break_long_words=True):
                if cancel.is_set():
                    return
                if not any(c.isalnum() for c in part):
                    continue
                samples, source_rate = self.render_part(part, profile, cancel)
                if cancel.is_set():
                    return
                if len(samples):
                    yield nimbo_voice_pcm(samples, source_rate, source_rate, profile),source_rate

    def speak(self, text, cancel, profile=DEFAULT_VOICE, demo=False):
        try:
            self._speak(text, cancel, profile, demo)
        except DownloadCancelled:
            pass
        except Exception as error:
            if not cancel.is_set():
                if isinstance(error, AppError):
                    raise
                raise diagnostic("A voz local não iniciou.", error) from error

    def _speak(self, text, cancel, profile, demo):
        text = speech_text(text)
        if not text or cancel.is_set():
            return
        import sounddevice as sd
        # Preparar o próximo trecho enquanto o anterior toca. A fila limitada
        # permite parar imediatamente a reprodução quando o usuário toma a palavra.
        chunks = queue.Queue(maxsize=1)
        done = threading.Event()

        def put(item):
            while not done.is_set() and not cancel.is_set():
                try:
                    chunks.put(item, timeout=.05)
                    return True
                except queue.Full:
                    pass
            return False

        def producer():
            try:
                with self.lock:
                    if cancel.is_set() or done.is_set():
                        return
                    for block in self.render(text, profile, cancel, demo=demo):
                        if not put(block):
                            return
            except Exception as exc:
                put(exc)
            finally:
                put(None)

        threading.Thread(target=producer,daemon=True).start()
        try:
            rates = {}
            while not cancel.is_set():
                try:
                    item = chunks.get(timeout=.05)
                except queue.Empty:
                    continue
                if item is None:
                    return
                if isinstance(item,Exception):
                    raise item
                pcm, source_rate = item
                if source_rate not in rates:
                    try:
                        sd.check_output_settings(channels=1, dtype="int16", samplerate=source_rate)
                        rates[source_rate] = source_rate
                    except sd.PortAudioError:
                        rates[source_rate] = round(sd.query_devices(kind="output")["default_samplerate"])
                rate = rates[source_rate]
                if rate != source_rate:
                    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)/32768
                    pcm = nimbo_voice_pcm(samples, source_rate, rate, VoiceProfile(100,0,0,100))
                if not cancel.is_set() and pcm:
                    self.play_block(sd, pcm, rate, cancel)
        finally:
            done.set()

    def play_block(self, sd, pcm, rate, cancel):
        offset = 0
        completed = threading.Event()

        def render(outdata, frames, info, _status):
            nonlocal offset
            size = frames * 2
            if cancel.is_set():
                outdata[:] = bytes(size)
                raise sd.CallbackAbort
            block = pcm[offset:offset + size]
            outdata[:] = block + bytes(size - len(block))
            if block:
                stamp = time.monotonic() + (info.outputBufferDacTime - info.currentTime)
                self.reference.write(stamp, rate, block)
            offset += len(block)
            if offset >= len(pcm):
                raise sd.CallbackStop

        with sd.RawOutputStream(
            samplerate=rate, channels=1, dtype="int16", latency="low",
            blocksize=round(rate * FRAME_MS / 1000), callback=render,
            finished_callback=completed.set,
        ) as stream:
            while not completed.wait(0.025):
                if cancel.is_set():
                    stream.abort()
                    break
                if not stream.active:
                    break
