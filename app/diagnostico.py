"""Informações reais da chamada local, sem expor o texto de raciocínio."""
import time
import threading
from pathlib import Path
from contexto import DEFAULT_CONTEXT as CONTEXT_SIZE, metadata, declared_context

def model_context(path):
    return declared_context(metadata(path))

def fmt_int(value):
    return f"{int(value):,}".replace(",",".") if isinstance(value,(int,float)) else "—"

def context_line(data):
    cap=data.get("context")
    prompt=data.get("prompt_tokens")
    generated=data.get("generated_tokens")
    used=(prompt+(generated or 0)) if prompt is not None else None
    if cap is None:return "Contexto: automático · aguardando modelo"
    if used is None:return f"Contexto: — / {fmt_int(cap)} tokens"
    pct=min(100,round(100*used/max(1,cap)))
    return f"Contexto: {fmt_int(used)} / {fmt_int(cap)} tokens · {pct}%" + (" (entrada)" if generated is None else "")

def details_text(data):
    def secs(v):return f"{v:.1f} s" if isinstance(v,(int,float)) else "—"
    speed=data.get("tokens_per_second")
    prompt=data.get("prompt_tokens");generated=data.get("generated_tokens")
    cap=data.get("context")
    free=max(0,cap-prompt-(generated or 0)) if cap is not None and prompt is not None and generated is not None else None
    return "\n".join([
        "Modelo: "+str(data.get("model","—")),
        "Etapa: "+str(data.get("stage","Aguardando")),
        context_line(data),
        "Capacidade declarada no GGUF: "+fmt_int(data.get("model_context"))+" tokens",
        "Ajuste automático: "+str(data.get("context_reason","Aguardando")),
        "RAM disponível antes de carregar: "+fmt_int(data.get("ram_available_mib"))+" MiB",
        "Reserva de segurança: "+fmt_int(data.get("ram_reserve_mib"))+" MiB",
        "Tamanho do modelo: "+fmt_int(data.get("model_size_mib"))+" MiB",
        "Contexto confirmado pelo motor: "+("Sim" if data.get("context_confirmed") else "—"),
        "Reduções após falha de memória: "+fmt_int(data.get("context_retries")),
        "Entrada: "+fmt_int(prompt)+" tokens",
        "Geração (inclui raciocínio): "+fmt_int(generated)+" tokens",
        "Disponíveis nesta chamada: "+fmt_int(free)+" tokens",
        "Tempo total: "+secs(data.get("elapsed")),
        "Carregamento: "+secs(data.get("load_seconds")),
        "Tempo até a primeira resposta: "+secs(data.get("first_seconds")),
        "Velocidade de geração: "+(f"{speed:.2f} tokens/s" if isinstance(speed,(int,float)) else "—"),
        "Repetições adjacentes recebidas do motor (podem ser intencionais): "+fmt_int(data.get("adjacent_repetitions")),
        "Processamento: "+str(data.get("profile","—")),
        "Busca nas memórias locais: "+secs(data.get("search_seconds")),
        "Mensagens recentes / memórias / trechos: "+ " / ".join(fmt_int(data.get(k)) for k in ("history_count","memory_count","related_count")),
    ])

class Telemetry:
    def __init__(self, model, profile, callback, plan=None):
        self.callback=callback;self.start=time.monotonic();self.lock=threading.RLock()
        self.data={"model":Path(model).name,"context":CONTEXT_SIZE,"model_context":model_context(model) if plan is None else plan.declared,
                   "profile":profile,"stage":"Carregando modelo","prompt_tokens":None,"generated_tokens":None}
        if plan is not None:self.data.update(plan.metrics())
        self.last=0.
        self.update(force=True)
    def update(self,force=False,**values):
        with self.lock:
            now=time.monotonic()
            if self.data.get("stage") in ("Concluído","Cancelado","Interrompido"):return
            self.data.update(values)
            self.data["elapsed"]=now-self.start
            if force or now-self.last>=.35:
                self.last=now
                try:self.callback(dict(self.data))
                except Exception:pass
    def packet(self,packet):
        timing=packet.get("timings") or {}
        usage=packet.get("usage") or {}
        updates={}
        for name,value in (("prompt_tokens",usage.get("prompt_tokens",timing.get("prompt_n"))),
                           ("generated_tokens",usage.get("completion_tokens",timing.get("predicted_n"))),
                           ("tokens_per_second",timing.get("predicted_per_second"))):
            if isinstance(value,(int,float)) and value>=0:updates[name]=value
        for choice in packet.get("choices",()):
            delta=choice.get("delta") or {}
            if delta.get("reasoning_content"):updates["stage"]="Raciocinando"
            if delta.get("content"):
                if "first_seconds" not in self.data:updates["first_seconds"]=time.monotonic()-self.start
                updates["stage"]="Gerando resposta"
        self.update(**updates)
