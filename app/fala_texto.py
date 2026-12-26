"""Detecta código para a voz e repetições para diagnóstico, sem editar o chat."""
import re

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_RAW_CODE = re.compile(
    r"^\s*(?:#!|<\?php\b|</?(?:html|head|body|div|script|style|meta|link|span)\b[^>]*>|"
    r"(?:from\s+[\w.]+\s+import\s+\w+|import\s+[\w.]+(?:\s+as\s+\w+)?\s*$)|"
    r"(?:async\s+)?(?:def|class)\s+\w+\s*[(\s:]|"
    r"(?:const|let|var)\s+\w+\s*=|(?:function\s+\w*\s*\(|if\s*\(|for\s*\(|while\s*\()|"
    r"(?:print|console\.\w+|echo)\s*\(|"
    r"[\w.\[\]]+\s*(?:=|\+=|-=)\s*[^=]|"
    r"(?:return|throw)\s+.+;\s*$|[{};]+\s*$)", re.I)


def prose_only(text):
    # Scripts HTML e blocos cercados podem começar no meio de uma linha.
    text=re.sub(r"<(script|style)\b[^>]*>.*?(?:</\1\s*>|\Z)", "\n", str(text), flags=re.I|re.S)
    text=re.sub(r"(`{3,}|~{3,})[^\n]*?\1", " ", text)
    lines=[];fence=None;raw=False
    for line in text.splitlines():
        match=_FENCE.match(line)
        if fence:
            if match and match[1][0]==fence[0] and len(match[1])>=len(fence) and not match[2].strip():
                fence=None
            continue
        if match:
            fence=match[1];raw=False;continue
        if _RAW_CODE.match(line):
            raw=True;continue
        if raw and (not line.strip() or line.startswith(("    ","\t"))):
            continue
        raw=False
        # Markdown inline: retain simple words, omit commands and expressions.
        line=re.sub(r"`{1,2}([^`\n]+)`{1,2}",
                    lambda m:m[1] if re.fullmatch(r"[\w-]+",m[1]) else " ",line)
        lines.append(line)
    return "\n".join(lines)


def adjacent_repetitions(text):
    # Indicador, não filtro: repetições podem ser legítimas.
    return sum(1 for _ in re.finditer(r"(?i)\b([^\W\d_]+)[ \t]+(?=\1\b)",prose_only(text)))
