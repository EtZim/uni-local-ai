"""Contexto automático: estimativas conservadoras e limites declarados no GGUF."""
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
import ctypes
import math
import os
import re
import struct

MIB=1024**2
DEFAULT_CONTEXT=6144
# Metadados necessários para estimar a cache K/V; nunca lê pesos.
_KEYS=("context_length","block_count","embedding_length","attention.head_count",
       "attention.head_count_kv","attention.key_length","attention.value_length")
_FORMATS={0:"B",1:"b",2:"H",3:"h",4:"I",5:"i",6:"f",7:"?",10:"Q",11:"q",12:"d"}

@lru_cache(maxsize=48)
def _metadata(path, size, modified):
    try:
        with Path(path).open("rb") as f:
            def number(fmt):
                return struct.unpack("<"+fmt,f.read(struct.calcsize("<"+fmt)))[0]
            def seek(n):
                if n<0 or f.tell()+n>size:raise ValueError("GGUF inválido")
                f.seek(n,1)
            def string(keep=False):
                n=number("Q")
                if n>size-f.tell():raise ValueError("GGUF inválido")
                if not keep:seek(n);return None
                if n>2**20:raise ValueError("GGUF inválido")
                return f.read(n).decode("utf-8","replace")
            def value(kind,keep=False):
                if kind==8:return string(keep)
                if kind==9:
                    typ,n=number("I"),number("Q")
                    if n>10_000_000 or typ==9:raise ValueError("GGUF inválido")
                    if typ in _FORMATS:
                        fmt=_FORMATS[typ]
                        if keep and n<=4096:return tuple(number(fmt) for _ in range(n))
                        seek(n*struct.calcsize("<"+fmt));return None
                    if typ==8:
                        for _ in range(n):string(False)
                        return None
                    raise ValueError("GGUF inválido")
                fmt=_FORMATS[kind]
                if keep:return number(fmt)
                seek(struct.calcsize("<"+fmt));return None
            if f.read(4)!=b"GGUF" or number("I") not in (2,3):return {}
            _,count=number("Q"),number("Q")
            if count>100000:return {}
            fields={}
            for _ in range(count):
                key=string(True);kind=number("I")
                wanted=key=="general.architecture" or any(key.endswith("."+field) for field in _KEYS)
                val=value(kind,wanted)
                if wanted:fields[key]=val
            architecture=fields.get("general.architecture")
            if not isinstance(architecture,str):return {}
            return {field:fields.get(architecture+"."+field) for field in _KEYS}
    except (OSError,ValueError,KeyError,struct.error,OverflowError):
        return {}

def metadata(path):
    try:
        p=Path(path);s=p.stat()
        return dict(_metadata(str(p.resolve()),s.st_size,s.st_mtime_ns))
    except OSError:return {}

def declared_context(meta):
    n=meta.get("context_length")
    # Qt usa inteiros de 32 bits; GGUF malformado não deve permitir overflow.
    return n if type(n) is int and 1<=n<=2**31-1 else None

def _max_int(value):
    if isinstance(value,tuple):
        return max((x for x in value if type(x) is int and x>0),default=0)
    return value if type(value) is int and value>0 else 0

def bytes_per_token(meta):
    """F16 K/V, todas as camadas por precaução (híbridos podem usar menos).
    Soma margem para buffers de atenção com microbatch de 128 tokens."""
    layers=_max_int(meta.get("block_count"))
    heads=_max_int(meta.get("attention.head_count"))
    kv=_max_int(meta.get("attention.head_count_kv")) or heads
    emb=_max_int(meta.get("embedding_length"))
    kd=_max_int(meta.get("attention.key_length")) or (math.ceil(emb/heads) if heads and emb else 0)
    vd=_max_int(meta.get("attention.value_length")) or kd
    if not all((layers,heads,kv,kd,vd)) or layers>4096 or max(heads,kv,kd,vd)>65536:return None
    # Attention scratch + reserve for alignment/padding and backend-specific overhead.
    return max(1024,math.ceil((2*layers*kv*(kd+vd)+4*128*heads)*1.25))

@dataclass(frozen=True)
class Memory:
    total:int
    available:int
    commit:int|None=None

def memory_status():
    """RAM física disponível no momento, não a memória virtual anunciada."""
    if os.name=="nt":
        try:
            class Status(ctypes.Structure):
                _fields_=[("length",ctypes.c_ulong),("load",ctypes.c_ulong)]+[(k,ctypes.c_ulonglong) for k in (
                    "total","available","page_total","page_available","virtual_total","virtual_available","extended")]
            m=Status();m.length=ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return Memory(int(m.total),int(m.available),int(m.page_available))
        except (OSError,AttributeError,ValueError):pass
    else:
        try:
            fields=dict((r.split(":")[0],int(r.split()[1])*1024) for r in Path("/proc/meminfo").read_text().splitlines() if len(r.split())>=2)
            if fields.get("MemTotal") and fields.get("MemAvailable"):
                return Memory(fields["MemTotal"],fields["MemAvailable"])
        except (OSError,ValueError,KeyError):pass
    return None

def weights_size(path):
    p=Path(path)
    match=re.fullmatch(r"(.+)-(\d{5})-of-(\d{5})\.gguf",p.name,re.I)
    if match:
        parts=int(match[3])
        if not 1<=parts<=999:return None
        files=[p.with_name(f"{match[1]}-{i:05d}-of-{parts:05d}.gguf") for i in range(1,parts+1)]
    else:files=[p]
    try:return sum(f.stat().st_size for f in files)
    except OSError:return None

@dataclass(frozen=True)
class ContextPlan:
    size:int
    declared:int|None
    available:int|None
    reserve:int|None
    weights:int|None
    per_token:int|None
    reason:str
    retries:int=0
    def metrics(self):
        return {"context":self.size,"model_context":self.declared,"context_reason":self.reason,
                "ram_available_mib":self.available//MIB if self.available is not None else None,
                "ram_reserve_mib":self.reserve//MIB if self.reserve is not None else None,
                "model_size_mib":self.weights//MIB if self.weights is not None else None,
                "context_retries":self.retries}

def plan_context(meta, memory, weight):
    limit=declared_context(meta)
    per=bytes_per_token(meta)
    fallback=min(DEFAULT_CONTEXT,limit or DEFAULT_CONTEXT)
    if memory is None or not memory.total or weight is None or not per or limit is None:
        # Sem metadados suficientes, não presumir capacidade ilimitada.
        return ContextPlan(fallback,limit,memory.available if memory else None,None,weight,per,
                           "Estimativa indisponível; contexto conservador")
    # Deixar o Windows, o Uni, o áudio e outros aplicativos respirarem.
    reserve=max(768*MIB,min(2*1024*MIB,int(memory.total*.08)))
    buffers=max(384*MIB,min(1024*MIB,int(weight*.06)))
    physical=max(0,memory.available-reserve-weight-buffers)
    if memory.commit is not None:
        physical=min(physical,max(0,memory.commit-reserve-buffers))
    tokens=physical//per
    if tokens>=limit:n=limit;reason="Limite declarado do modelo"
    else:
        # Não testar alocações perigosas para descobrir o máximo absoluto.
        # Contexto mínimo pequeno permite carregar modelos mapeados quando a RAM está apertada.
        n=min(limit,max(512,(tokens//256)*256))
        reason="RAM disponível e margem de segurança" if tokens>=512 else "RAM apertada; mínimo conservador"
        if tokens<DEFAULT_CONTEXT and n<min(limit,DEFAULT_CONTEXT):
            # Os pesos GGUF são mapeados em arquivo pelo motor: quando não
            # cabem integralmente na RAM, o Windows pode reler páginas do disco.
            # Permitir até o antigo contexto só se a própria cache e buffers
            # couberem na RAM livre com reserva. Nunca usar paginação para
            # justificar um contexto ampliado.
            cache_budget=max(0,memory.available-reserve-buffers)
            if memory.commit is not None:cache_budget=min(cache_budget,max(0,memory.commit-reserve-buffers))
            modest=min(limit,DEFAULT_CONTEXT,(cache_budget//per//256)*256)
            if modest>n:
                n=modest
                reason="RAM apertada; contexto moderado (pesos podem usar disco)"
    return ContextPlan(int(n),limit,memory.available,reserve,weight,per,reason)

def choose_context(path):
    return plan_context(metadata(path),memory_status(),weights_size(path))

def smaller_context(plan):
    if plan.size<=min(512,plan.declared or 512):return None
    n=max(512,(plan.size//2//256)*256)
    if plan.declared:n=min(n,plan.declared)
    if n>=plan.size:return None
    return replace(plan,size=n,retries=plan.retries+1,reason="Reduzido após pressão de memória ou falha de alocação")

def allocated_context(log_text):
    # Um único slot: n_ctx_slot é a janela realmente atribuída pelo motor.
    matches=re.findall(r"\bn_ctx_slot\s*=\s*(\d+)",log_text)
    if not matches:matches=re.findall(r"\bn_ctx_seq\s*=\s*(\d+)",log_text)
    return int(matches[-1]) if matches and 0<int(matches[-1])<=2**31-1 else None

def allocation_failure(text,exit_code=None):
    if exit_code in (0xC0000017,0xC000009A,0x8007000E):return True
    return bool(re.search(r"out of (?:device |host )?memory|failed to allocate|cannot allocate memory|std::bad_alloc|not enough memory|VK_ERROR_OUT_OF_(?:DEVICE|HOST)_MEMORY|failed to (?:create|reserve) .*buffer",text,re.I))
