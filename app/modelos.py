"""Catálogo GGUF do Uni e importação local de pesos do Ollama."""

from dataclasses import dataclass
import filecmp
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from servicos import AppError

SPLIT_NAME = re.compile(r"(.+)-(\d{5})-of-(\d{5})\.gguf\Z", re.IGNORECASE)
OLLAMA_MODEL = "application/vnd.ollama.image.model"
OLLAMA_ADAPTER = "application/vnd.ollama.image.adapter"
BLOB_DIGEST = re.compile(r"sha256:([0-9a-f]{64})\Z")


def is_gguf(path):
    try:
        with path.open("rb") as file:
            return file.read(4) == b"GGUF"
    except OSError:
        return False


def is_chat_file(name):
    lower = name.casefold()
    split = SPLIT_NAME.fullmatch(name)
    return lower.endswith(".gguf") and not lower.startswith("mmproj") and (
        split is None or int(split[2]) == 1
    )


class ModelFolder:
    def __init__(self, directory):
        self.path = Path(directory).resolve()

    def list(self):
        self.path.mkdir(exist_ok=True)
        return sorted(
            (file.name for file in self.path.iterdir()
             if is_chat_file(file.name) and is_gguf(file)),
            key=str.casefold,
        )

    def resolve(self, name):
        if Path(name).name != name or not is_chat_file(name):
            raise AppError("Selecione um arquivo de modelo GGUF da pasta Modelos-IA.")
        file = self.path / name
        if not is_gguf(file):
            raise AppError("O arquivo GGUF escolhido está ausente ou inválido.")
        split = SPLIT_NAME.fullmatch(name)
        if split:
            pieces = int(split[3])
            if pieces < 2 or pieces > 999:
                raise AppError("A quantidade de partes deste GGUF é inválida.")
            for number in range(2, pieces + 1):
                part = f"{split[1]}-{number:05d}-of-{pieces:05d}.gguf"
                if not is_gguf(self.path / part):
                    raise AppError(f"Falta a parte {part} na pasta Modelos-IA.")
        return file

    def import_file(self, source, filename=None):
        source = Path(source).resolve()
        name = filename or (source.name if source.suffix.lower() == ".gguf" else source.name + ".gguf")
        if Path(name).name != name or any(char in name for char in "/\\:"):
            raise AppError("O nome do modelo contém um caminho inválido.")
        if not is_chat_file(name) or not is_gguf(source):
            raise AppError("Escolha um GGUF válido para conversa.")
        if SPLIT_NAME.fullmatch(name):
            raise AppError("Copie todas as partes do GGUF para Modelos-IA e clique em Atualizar.")
        if source.parent == self.path and source.name == name:
            return self.resolve(source.name).name

        self.path.mkdir(exist_ok=True)
        dest = self.path / name
        counter = 2
        while dest.exists():
            if filecmp.cmp(source, dest, shallow=False):
                return dest.name
            dest = self.path / f"{Path(name).stem} ({counter}).gguf"
            counter += 1
        if shutil.disk_usage(self.path).free < source.stat().st_size:
            raise AppError("Falta espaço em disco para copiar este modelo.")
        partial = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path, suffix=".importando", delete=False) as handle:
                partial = Path(handle.name)
                with source.open("rb") as reader:
                    shutil.copyfileobj(reader, handle, length=4 * 1024 * 1024)
            if partial.stat().st_size != source.stat().st_size:
                raise AppError("A cópia do modelo ficou incompleta.")
            partial.rename(dest)
        except OSError as error:
            raise AppError(f"Não foi possível copiar o modelo: {error}") from error
        finally:
            if partial is not None:
                partial.unlink(missing_ok=True)
        return dest.name


def cache_directory(value):
    path = Path(os.path.expandvars(str(value)).strip().strip('"')).expanduser().resolve()
    if path.name.casefold() in ("blobs", "manifests"):
        return path.parent
    if path.name.casefold() == ".ollama" or (path / "models" / "manifests").is_dir():
        return path / "models"
    return path


def ollama_directories():
    values = [os.environ.get("OLLAMA_MODELS")]
    if os.name == "nt":
        import winreg

        for hive, key in (
            (winreg.HKEY_CURRENT_USER, "Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(hive, key) as env:
                    values.append(winreg.QueryValueEx(env, "OLLAMA_MODELS")[0])
            except OSError:
                pass
    values.append(Path.home() / ".ollama" / "models")
    return tuple(dict.fromkeys(cache_directory(value) for value in values if value))


def ollama_directory():
    locations = ollama_directories()
    return next((path for path in locations if (path / "manifests").is_dir()), locations[0])


def blob_path(directory, digest):
    match = BLOB_DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    return directory / "blobs" / ("sha256-" + match[1]) if match else None


def load_manifest(path):
    try:
        if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
            return {}
        content = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(content, str) and BLOB_DIGEST.fullmatch(content):
            return {"digest": content}
        return content if isinstance(content, dict) else {}
    except (OSError, ValueError):
        return {}


def model_blob(directory, manifest):
    entries = manifest.get("layers")
    layers = [layer for layer in entries if isinstance(layer, dict)] if isinstance(entries, list) else []
    if any(layer.get("mediaType") == OLLAMA_ADAPTER for layer in layers):
        return None
    weights = [layer for layer in layers if layer.get("mediaType") == OLLAMA_MODEL]
    if len(weights) != 1:
        return None
    path = blob_path(directory, weights[0].get("digest"))
    return path if path is not None and is_gguf(path) else None


@dataclass(frozen=True)
class CacheModel:
    label: str
    kind: str
    source: Path | None = None
    filename: str = ""


def scan_ollama(directory):
    root = cache_directory(directory)
    manifests = root / "manifests"
    if not manifests.is_dir():
        return []

    result = {}
    for path in manifests.rglob("*"):
        if not path.is_file() or path.name.startswith("."):
            continue
        manifest = load_manifest(path)
        if not manifest:
            continue
        parts = path.relative_to(manifests).parts
        family = parts[2:-1] if parts[:2] == ("registry.ollama.ai", "library") else parts[1:-1]
        label = "/".join(family or parts[:-1]) + ":" + parts[-1]
        if label in result:
            label = "/".join(parts[:-1]) + ":" + parts[-1]
        candidates = [manifest]
        children = manifest.get("manifests")
        if isinstance(children, list):
            candidates.extend(child for child in children if isinstance(child, dict))

        file = None
        formats = set()
        for candidate in candidates:
            file = model_blob(root, candidate)
            format_name = candidate.get("format")
            if isinstance(format_name, str):
                formats.add(format_name.casefold())
            pointer = blob_path(root, candidate.get("digest"))
            if file is None and pointer is not None:
                file = model_blob(root, load_manifest(pointer))
            if file is not None:
                break

        if file is not None:
            stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", label).strip(".-")[:110] or "modelo-ollama"
            result[label] = CacheModel(label, "GGUF disponível", file, stem + ".gguf")
        elif label.casefold().endswith(("-cloud", ":cloud")):
            result[label] = CacheModel(label, "Modelo de nuvem")
        elif "gguf" in formats:
            result[label] = CacheModel(label, "GGUF ausente nesta pasta")
        elif formats:
            result[label] = CacheModel(label, "Formato " + ", ".join(sorted(formats)))
        else:
            result[label] = CacheModel(label, "Sem GGUF importável")
    return sorted(result.values(), key=lambda item: (item.source is None, item.label.casefold()))


def ollama_ggufs(directory=None):
    root = Path(directory) if directory is not None else ollama_directory()
    return {model.label: (model.source, model.filename) for model in scan_ollama(root) if model.source}
