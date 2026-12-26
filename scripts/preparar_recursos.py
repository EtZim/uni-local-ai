"""Preparação explícita: baixa motor oficial e recursos de áudio, não conversa."""
import argparse
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://huggingface.co/buckets/ggml-org/install.sh/resolve/b13219/x86_64/windows/"
ENGINES = {
    "llama-base.exe": ("cpu/kkkkk", "c0ed686edd1c5653560abd43b78b2bb4958dd052064657eaf3f53af4865e8ab6"),
    "llama-avx2.exe": ("cpu/ylkkk", "f5dbd87fa45dc92d6f1d838f25e220730e22490b69b6173bb7bd900076b390f8"),
    "llama-vulkan.exe": ("vulkan/ylkkk", "4ba77989e44a6d80b0730e4b2a9289013f5a3d34959afb3f3cddc2e2a8624d7f"),
}
MAX_COMPRESSED = 110_000_000
MAX_EXE = 110_000_000


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_bounded(source, output, maximum):
    total = 0
    while chunk := source.read(256 * 1024):
        total += len(chunk)
        if total > maximum:
            raise ValueError("O recurso excedeu o limite de tamanho esperado.")
        output.write(chunk)
    return total


def install_engine(directory, name, route, expected):
    target = directory / name
    if target.is_file():
        if file_hash(target) == expected:
            print(f"{name}: verificado.", flush=True)
            return
        raise ValueError(f"Motor existente com hash diferente: {target}. Confira a origem antes de substituir.")
    import zstandard
    directory.mkdir(parents=True, exist_ok=True)
    url = BASE + route + "/llama-app.exe.zst"
    print(f"Baixando {name} (llama.cpp b13219)...", flush=True)
    # Nunca executar ou promover o arquivo antes da verificação SHA-256.
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        archive = Path(folder) / "motor.zst"
        executable = Path(folder) / name
        with urlopen(Request(url, headers={"User-Agent":"Uni-setup/0.1.0"}), timeout=90) as response, archive.open("wb") as out:
            copy_bounded(response, out, MAX_COMPRESSED)
        with archive.open("rb") as stream, executable.open("wb") as out:
            with zstandard.ZstdDecompressor().stream_reader(stream) as reader:
                copy_bounded(reader, out, MAX_EXE)
        if file_hash(executable) != expected:
            raise ValueError(f"SHA-256 divergente para {name}; o arquivo não foi instalado.")
        executable.replace(target)
    print(f"{name}: instalado e verificado.", flush=True)


def install_audio(root):
    # UNI_HOME impede downloads automáticos durante uma conversa. A preparação
    # é a ação explícita do operador, não uma solicitação do modelo.
    previous = os.environ.pop("UNI_HOME", None)
    sys.path.insert(0, str(ROOT / "app"))
    try:
        from audio_local import vosk_folder, piper_folder, download, WHISPER_URL
        cancel = threading.Event()
        cache = root / "modelos"
        print("Preparando Vosk (reconhecimento de fala)...", flush=True)
        vosk_folder(cache, cancel)
        print("Preparando Piper/Faber (voz)...", flush=True)
        piper_folder(cache, cancel)
        print("Preparando Whisper (revisão da transcrição)...", flush=True)
        for name in ("base-encoder.int8.onnx", "base-decoder.int8.onnx", "base-tokens.txt"):
            download(cache/"whisper-base",name,WHISPER_URL+name,cancel,150_000_000)
    finally:
        if previous is not None:
            os.environ["UNI_HOME"] = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sem-audio", action="store_true", help="Preparar somente conversa por texto.")
    parser.add_argument("--sem-gpu", action="store_true", help="Não baixar o motor Vulkan.")
    args = parser.parse_args()
    if os.name != "nt" or sys.maxsize <= 2**32:
        parser.error("Esta versão Beta destina-se a Windows x64.")
    for name,(route,expected) in ENGINES.items():
        if args.sem_gpu and name == "llama-vulkan.exe":
            continue
        install_engine(ROOT/"motor-assinado",name,route,expected)
    if not args.sem_audio:
        install_audio(ROOT)
    (ROOT/"Modelos-IA").mkdir(exist_ok=True)
    print("Recursos prontos. Nenhum modelo GGUF foi baixado.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        sys.exit(f"Falha na preparacao: {error}")
