"""Mensagens do Uni e cliente opcional para Ollama."""

import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

OLLAMA_URL = "http://127.0.0.1:11434"
# O Uni não define identidade, idioma, personalidade ou papel para o modelo.
# Memórias explicitamente salvas e histórico de conversa continuam sendo contexto.
SYSTEM_MESSAGE = ""


def _legacy_group_prompt(text):
    return str(text).removeprefix("Usuário: ").startswith("Orientação atual do Mestre:\n")


def chat_messages(history, question, memories=(), prior=()):
    context=[]
    if memories:
        context.append("Memórias salvas pelo usuário:\n"+"\n".join(f"- {memo}" for memo in memories))
    prior=[item for item in prior if not _legacy_group_prompt(item)]
    if prior:
        context.append("Trechos de mensagens antigas desta sessão:\n"+"\n".join(prior))
    messages=[]
    if context:
        messages.append({"role":"system","content":"\n\n".join(context)})
    # Não reintroduzir prompts artificiais armazenados pelas versões antigas da ligação.
    skip_reply=False
    for item in history[-12:]:
        role=item.get("role")
        content=item.get("content","")
        if role=="user" and _legacy_group_prompt(content):
            skip_reply=True
            continue
        if role=="assistant" and skip_reply:
            skip_reply=False
            continue
        skip_reply=False
        if role in ("user","assistant"):
            messages.append({"role":role,"content":content})
    messages.append({"role":"user","content":question})
    return messages


class AppError(Exception):
    """Erro que pode ser apresentado diretamente na interface."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Ollama:
    def __init__(self, url=OLLAMA_URL):
        self.url = url
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, path, data=None, timeout=5, cancel=None):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        request = Request(
            self.url + path,
            data=body,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                if cancel is None:
                    return json.load(response)
                chunks = []
                for line in response:
                    if cancel.is_set():
                        return None
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if chunk.get("error"):
                        raise AppError(f"Ollama: {str(chunk['error'])[:300]}")
                    chunks.append(chunk.get("message", {}).get("content", ""))
                    if chunk.get("done"):
                        break
                return {"message": {"content": "".join(chunks)}}
        except HTTPError as error:
            try:
                detail = json.loads(error.read(8192)).get("error", "")
            except (ValueError, AttributeError):
                detail = ""
            message = str(detail)[:300] or f"HTTP {error.code}"
            raise AppError(f"Ollama: {message}") from error
        except (TimeoutError, URLError, OSError) as error:
            if isinstance(error, TimeoutError) or isinstance(
                getattr(error, "reason", None), TimeoutError
            ):
                raise AppError("O Ollama demorou para responder. Tente novamente.") from error
            raise AppError("Abra o Ollama no Windows e clique em Atualizar.") from error
        except (ValueError, UnicodeError) as error:
            raise AppError("O Ollama devolveu uma resposta inválida.") from error

    def available_models(self):
        result = self.request("/api/tags")
        models = set()
        for item in result.get("models", []):
            name = item.get("name") or item.get("model") or ""
            if (
                name
                and not item.get("remote_model")
                and not item.get("remote_host")
                and not re.search(r"(?::|-)cloud(?:$|[-:])", name.lower())
                and item.get("size", 1)
            ):
                models.add(name)
        return sorted(models, key=str.casefold)

    def reply(self, model, history, question, cancel=None, memories=(), prior=()):
        if cancel is not None and cancel.is_set():
            return ""
        messages = chat_messages(history, question, memories, prior)
        data = {"model": model, "messages": messages, "stream": cancel is not None}
        if "lumi" in model.lower():
            data["think"] = False

        result = self.request("/api/chat", data, timeout=240, cancel=cancel)
        if result is None or (cancel is not None and cancel.is_set()):
            return ""
        answer = result.get("message", {}).get("content", "").strip()
        if not answer:
            raise AppError("O modelo respondeu sem texto. Tente outra pergunta ou outro modelo.")
        return answer
