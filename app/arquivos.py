"""Importação explícita de texto e gravação confirmada pelo usuário."""
from dataclasses import dataclass
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

MAX_BYTES=256_000
MAX_CHARS=100_000
MAX_FILES=8
TEXT_EXTS={".txt",".md",".csv",".tsv",".json",".jsonl",".xml",".yaml",".yml",".ini",".cfg",".log",
           ".py",".js",".ts",".html",".htm",".css",".sql",".java",".c",".cpp",".h",".cs",".gml",
           ".bat",".ps1",".sh",".rtf",".tex",".toml",".srt",".vtt",".rb",".php",".go",".rs"}

@dataclass(frozen=True)
class Attachment:
    name:str
    text:str

def read_attachment(path):
    path=Path(path);suffix=path.suffix.lower()
    if suffix==".docx":
        with zipfile.ZipFile(path) as z:
            info=z.getinfo("word/document.xml")
            if info.file_size>MAX_BYTES:raise ValueError("Documento muito grande para a janela local.")
            with z.open(info) as f:raw=f.read(MAX_BYTES+1)
        root=ET.fromstring(raw)
        ns="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        text="\n".join("".join(n.text or "" for n in p.iter(ns+"t")) for p in root.iter(ns+"p"))
    elif suffix==".pdf":
        try:from pypdf import PdfReader
        except ImportError:raise ValueError("Leitura de PDF não disponível neste runtime. Exporte como TXT.")
        if path.stat().st_size>10_000_000:raise ValueError("PDF grande demais para leitura local.")
        reader=PdfReader(str(path))
        if reader.is_encrypted:raise ValueError("PDF protegido; exporte seu texto primeiro.")
        if len(reader.pages)>80:raise ValueError("PDF longo demais; selecione um trecho em TXT.")
        parts=[];total=0
        for page in reader.pages:
            chunk=page.extract_text() or "";total+=len(chunk)
            if total>MAX_CHARS:raise ValueError("PDF excede o limite de texto; selecione um trecho.")
            parts.append(chunk)
        text="\n".join(parts)
    elif suffix in TEXT_EXTS or not suffix:
        with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError("Arquivo muito grande; selecione um trecho.")
        if raw.startswith((b"\xff\xfe",b"\xfe\xff")):text=raw.decode("utf-16")
        else:
            try:text=raw.decode("utf-8-sig")
            except UnicodeDecodeError:text=raw.decode("cp1252")
        if "\x00" in text or any(ord(c)<32 and c not in "\t\r\n\f" for c in text):
            raise ValueError("Arquivo binário não suportado por este modelo de texto.")
    else:
        raise ValueError("Formato não suportado. Use texto, código, CSV, JSON, DOCX ou PDF textual quando disponível.")
    if not text.strip():raise ValueError("Nenhum texto legível no arquivo.")
    if len(text)>MAX_CHARS:raise ValueError("Arquivo excede o limite de texto; selecione um trecho.")
    return Attachment(path.name,text)

def compose_message(text,attachments):
    text=text.strip()
    if not attachments:return text
    if len(attachments)>MAX_FILES or sum(len(a.text) for a in attachments)>MAX_CHARS:
        raise ValueError("Os anexos excedem o limite total; remova algum arquivo.")
    blocks=[text] if text else []
    for a in attachments:
        blocks.append(f"--- Arquivo: {a.name} ---\n{a.text}\n--- Fim do arquivo: {a.name} ---")
    return "\n\n".join(blocks)

_EXTENSIONS={"python":"py","py":"py","javascript":"js","js":"js","typescript":"ts","ts":"ts","html":"html",
             "css":"css","json":"json","csv":"csv","sql":"sql","markdown":"md","md":"md","xml":"xml","text":"txt",
             "txt":"txt","bash":"sh","sh":"sh","powershell":"ps1","ps1":"ps1","java":"java","cpp":"cpp","c":"c",
             "csharp":"cs","yaml":"yaml","yml":"yml","gml":"gml","toml":"toml"}
def safe_name(value,default="resposta.txt"):
    # Nunca honrar caminho absoluto/relativo ou nome de dispositivo sugerido.
    name=re.split(r"[/\\]",str(value))[-1].strip().strip(".")
    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name)[:100]
    if not name or name.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}:return default
    return name
def file_candidates(text):
    out=[("Resposta completa","resposta.txt",text)]
    for i,m in enumerate(re.finditer(r"(?ms)^\s*```([^\r\n`]*)\r?\n(.*?)^\s*```[ \t]*(?:\r?\n|$)",text),1):
        info=m.group(1).strip().split()
        lang=info[0].lower() if info else "text"
        name=next((x for x in info if "." in x),f"arquivo-{i}.{_EXTENSIONS.get(lang,'txt')}")
        out.append((f"Bloco {i} · {safe_name(name)}",safe_name(name),m.group(2)))
    return out
