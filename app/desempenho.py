"""Escolha de processamento local e medição reproduzível do llama.cpp."""
from dataclasses import asdict, dataclass, replace
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import tempfile
import time

from contexto import choose_context, DEFAULT_CONTEXT

# Testes pequenos, sem perguntas do usuário. O resultado é medido na máquina.
PROMPT_TOKENS = 48
GEN_TOKENS = 16
RESPONSE_TOKENS = 32
TEST_QUESTION = "Explique em tres frases por que organizar arquivos ajuda no dia a dia."
TEST_SYSTEM = ("Voce responde em portugues de forma clara e natural. Seja direto e util. "
               "Considere o contexto seguinte: o usuario trabalha com varios projetos no computador, "
               "salva documentos, imagens e codigos em pastas diferentes e quer encontrar rapidamente "
               "o que procura. Explique uma solucao simples e pratica, sem listas longas.")
SPEED_RE = re.compile(r"Prompt:\s*([\d.]+)\s*t/s\s*\|\s*Generation:\s*([\d.]+)\s*t/s", re.I)
MODES = ("auto", "cpu", "gpu", "hybrid")
DEVICE_RE = re.compile(r"^\s*(Vulkan\d+)\s*:\s*(.+)$", re.I | re.M)


def cpu_counts():
    logical = getattr(os, "process_cpu_count", os.cpu_count)() or os.cpu_count() or 1
    physical = logical
    if os.name == "nt":
        try:
            api = ctypes.WinDLL("kernel32", use_last_error=True).GetLogicalProcessorInformationEx
            size = ctypes.c_ulong()
            api(0, None, ctypes.byref(size))  # RelationProcessorCore
            if 0 < size.value < 2**20:
                data = ctypes.create_string_buffer(size.value)
                if api(0, data, ctypes.byref(size)):
                    offset = count = 0
                    while offset + 8 <= size.value:
                        relation, length = ctypes.c_ulong.from_buffer(data, offset).value, ctypes.c_ulong.from_buffer(data, offset+4).value
                        if length < 8 or offset + length > size.value:
                            break
                        count += relation == 0
                        offset += length
                    if count:
                        physical = min(logical, count)
        except (AttributeError, OSError, ValueError):
            pass
    else:
        try:
            pairs = set()
            for block in Path("/proc/cpuinfo").read_text().split("\n\n"):
                fields = dict((k.strip(), v.strip()) for k, v in
                              (line.split(":", 1) for line in block.splitlines() if ":" in line))
                if "core id" in fields and "physical id" in fields:
                    pairs.add((fields["physical id"], fields["core id"]))
            if pairs:
                physical = min(logical, len(pairs))
        except OSError:
            pass
    return max(1, physical), max(1, logical)


def display_hardware():
    """Identifica adaptadores instalados (inclusive driver) para invalidar o cache.
    Não escolhe a GPU por marca; Vulkan informa que dispositivos são executáveis."""
    if os.name=="nt":
        try:
            class Display(ctypes.Structure):
                _fields_=[("cb",ctypes.c_ulong),("name",ctypes.c_wchar*32),
                          ("description",ctypes.c_wchar*128),("flags",ctypes.c_ulong),
                          ("id",ctypes.c_wchar*128),("key",ctypes.c_wchar*128)]
            enum=ctypes.windll.user32.EnumDisplayDevicesW
            enum.argtypes=[ctypes.c_wchar_p,ctypes.c_ulong,ctypes.POINTER(Display),ctypes.c_ulong]
            enum.restype=ctypes.c_int
            result=[]
            for i in range(32):
                d=Display();d.cb=ctypes.sizeof(d)
                if not enum(None,i,ctypes.byref(d),0):break
                version=""
                try:
                    import winreg
                    prefix="\\Registry\\Machine\\"
                    if d.key.casefold().startswith(prefix.casefold()):
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,d.key[len(prefix):]) as key:
                            version=str(winreg.QueryValueEx(key,"DriverVersion")[0])
                except (OSError,ImportError):pass
                result.append((d.name,d.description,d.id,version))
            return tuple(sorted(result))
        except (AttributeError,OSError,ValueError):return ()
    # Linux: identificadores PCI dos adaptadores DRM, quando disponíveis.
    result=[]
    for d in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        if not re.fullmatch(r"card\d+",d.name):continue
        try:
            dev=d/"device"
            result.append((str(dev.resolve()),(dev/"vendor").read_text().strip(),
                           (dev/"device").read_text().strip(),str((dev/"driver").resolve())))
        except OSError:pass
    return tuple(result)


def binary_stamp(path):
    try:
        p=Path(path);st=p.stat()
        return (p.name,st.st_size,st.st_mtime_ns)
    except OSError:return (str(path),None,None)


def valid_visible(value):
    return isinstance(value,str) and (value=="" or bool(re.fullmatch(r"(?:[0-9]|[12][0-9]|3[01])",value)))


def real_gpu(device):
    # Um rasterizador Vulkan em software não é uma placa física.
    return not re.search(r"llvmpipe|lavapipe|swiftshader|basic render|software raster",device.name,re.I)


@dataclass(frozen=True)
class Profile:
    threads: int
    batch_threads: int
    device: str = ""
    layers: int = 0
    gpu_name: str = ""
    visible: str = ""
    batch: int = 128

    def valid(self, logical):
        return (type(self.threads) is int and type(self.batch_threads) is int
                and 1 <= self.threads <= logical and 1 <= self.batch_threads <= logical
                and type(self.layers) is int and 0 <= self.layers <= 999
                and isinstance(self.device, str) and isinstance(self.gpu_name, str)
                and valid_visible(self.visible)
                and self.batch in (128,256,512)
                and ((self.layers == 0 and not self.device) or
                     (self.layers > 0 and re.fullmatch(r"Vulkan\d+", self.device, re.I))))

    def label(self):
        where = f"{self.gpu_name or self.device} · {self.layers if self.layers < 999 else 'Todas as'} camadas" if self.device else "CPU"
        return f"{where} · {self.threads}/{self.batch_threads} threads · lote {self.batch}"

    def environment(self):
        env = os.environ.copy()
        if self.device:
            # A enumeração normal não altera camadas do fabricante.
            # Somente na recuperação de drivers híbridos a GPU é isolada.
            if self.visible:
                env["GGML_VK_VISIBLE_DEVICES"] = self.visible
                env["DISABLE_LAYER_AMD_SWITCHABLE_GRAPHICS_1"] = "1"
            else:
                env.pop("GGML_VK_VISIBLE_DEVICES",None)
        return env

    def cli_args(self):
        args = ["--threads", str(self.threads), "--threads-batch", str(self.batch_threads),
                "-ngl", str(self.layers), "--batch-size", str(self.batch), "--ubatch-size", "128"]
        if self.device:
            args += ["--device", self.device]
            # Usa a mesma estratégia de contexto que a conversa real;
            # a cache KV fica na RAM, independentemente do fabricante.
            args += ["--no-kv-offload"]
        return args


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    memory_mib: int
    free_mib: int
    visible: str = ''


def parse_devices(output, visible=''):
    devices = []
    for match in DEVICE_RE.finditer(output):
        name = match[2].strip()
        # Formato do --list-devices: (2048 MiB, 1950 MiB free).
        values = re.findall(r"(\d+)\s*MiB", name, re.I)
        total = int(values[0]) if values else 0
        free = int(values[1]) if len(values) > 1 else total
        clean = re.sub(r"\s*\([^()]*\d+\s*MiB[^()]*\)\s*$", "", name, flags=re.I)
        devices.append(Device(match[1], clean, total, free, visible))
    return devices


def model_files(path):
    path = Path(path)
    match = re.fullmatch(r"(.+)-(\d{5})-of-(\d{5})\.gguf", path.name, re.I)
    if match:
        return [path.with_name(f"{match[1]}-{i:05d}-of-{match[3]}.gguf")
                for i in range(1, int(match[3])+1)]
    return [path]


def layer_count(path):
    """Lê apenas o cabeçalho GGUF, sem carregar pesos ou tokenizer."""
    import struct
    sizes = {0:1, 1:1, 2:2, 3:2, 4:4, 5:4, 6:4, 7:1, 10:8, 11:8, 12:8}
    try:
        with path.open("rb") as f:
            def read(fmt):
                return struct.unpack("<"+fmt,f.read(struct.calcsize("<"+fmt)))[0]
            def string():
                length = read("Q")
                if length > 2**20:
                    raise ValueError("GGUF string")
                return f.read(length)
            def skip(kind):
                if kind == 8:
                    f.seek(read("Q"),1)
                elif kind == 9:
                    sub, count = read("I"), read("Q")
                    if sub in sizes:
                        f.seek(count*sizes[sub],1)
                    elif sub == 8 and count <= 2**20:
                        for _ in range(count):
                            f.seek(read("Q"),1)
                    else:
                        raise ValueError("GGUF array")
                else:
                    f.seek(sizes[kind],1)
            if f.read(4)!=b"GGUF" or read("I") not in (2,3):
                return 0
            read("Q")
            count = read("Q")
            for _ in range(min(count,100000)):
                key, kind = string(), read("I")
                if key.endswith(b".block_count") and kind in (4,5):
                    return min(999, max(0, read("I")))
                skip(kind)
    except (OSError, ValueError, KeyError, struct.error, OverflowError):
        pass
    return 0


def gpu_candidates(device, model):
    available = min(device.memory_mib, device.free_mib) if device.memory_mib else 0
    if device.memory_mib and available < 640:
        return []
    layers = layer_count(model)
    total_bytes = sum(p.stat().st_size for p in model_files(model))
    if not layers or not available:
        return [4]
    # Margem para contexto, buffers e outros programas. Medição confirma a
    # estimativa, e cada candidato tem prazo e volta segura para CPU.
    budget = max(0, available - max(512, int(available*.15))) * 1024**2
    limit = int(layers * budget / (total_bytes * 1.10))
    if limit < 1:
        return []
    if limit >= layers and budget >= total_bytes*1.15:
        return sorted(set([max(1,layers//2),999]))
    limit = min(layers-1, limit)
    return sorted(set(([min(2,max(1,limit))] if available<=4096 else [])+[max(1,limit//2),max(1,limit)]))


def parse_bench(output):
    try:
        start, end = output.index("["), output.rindex("]")+1
        rows = json.loads(output[start:end])
        prompt = generation = 0.
        for r in rows:
            tps = float(r["avg_ts"])
            if not (tps > 0 and math.isfinite(tps)):
                continue
            if r["n_prompt"] == PROMPT_TOKENS and r["n_gen"] == 0:
                prompt = tps
            elif r["n_prompt"] == 0 and r["n_gen"] == GEN_TOKENS:
                generation = tps
        if prompt and generation:
            return prompt, generation
    except (ValueError, TypeError, KeyError, IndexError, OverflowError):
        pass
    return None


def reading_cost(row):
    # Tempo estimado de interação com 128 tokens de entrada e 64 de saída.
    return row.get("seconds", 128/row["prompt"] + 64/row["generation"])


def make_result(profile, speeds):
    return {"profile":asdict(profile), "prompt":speeds[0], "generation":speeds[1]}


def safe_result(row, logical):
    if not isinstance(row,dict):
        return False
    try:
        required = ("prompt","generation")
        if "seconds" in row:
            required += ("seconds",)
        optional = ("first","ram_mib")
        return (Profile(**row["profile"]).valid(logical) and all(
            type(row[k]) in (int,float) and math.isfinite(row[k]) and row[k] > 0
            for k in required) and all(
            row.get(k) is None or (type(row[k]) in (int,float) and math.isfinite(row[k]) and row[k] >= 0)
            for k in optional))
    except (TypeError, KeyError, ValueError):
        return False


class Performance:
    def __init__(self, directory, cache_path, cpu_engine, gpu_engine, run):
        self.directory = Path(directory)
        self.cache_path = Path(cache_path)
        self.cpu_engine = cpu_engine
        self.gpu_engine = gpu_engine
        self.run = run
        self.physical, self.logical = cpu_counts()
        self.mode, self.manual = "auto", 0
        self.probe_result = None
        self.active = None
        self.failures = []
        self.hardware=display_hardware()
        self.benchmark_context=None

    def configure(self,mode="auto",threads=0):
        self.mode = mode if mode in MODES else "auto"
        self.manual = max(0,min(self.logical,int(threads)))

    def default(self):
        return Profile(self.physical,self.logical)

    def key(self,model):
        # Identifica máquina, versão do motor e cada parte do arquivo.
        files = [(p.name,p.stat().st_size,p.stat().st_mtime_ns) for p in model_files(model)]
        signature = ["uni17-b13219-universal-v3",platform.node(),platform.machine(),platform.processor(),
                     self.physical,self.logical,self.hardware,binary_stamp(self.cpu_engine()),
                     binary_stamp(self.gpu_engine),files]
        return hashlib.sha256(json.dumps(signature,ensure_ascii=False).encode()).hexdigest()

    def load_all(self):
        try:
            if self.cache_path.stat().st_size < 2**20:
                data = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(data,dict):
                    return data
        except (OSError,ValueError):
            pass
        return {}

    def report(self,model):
        try:
            data = self.load_all().get(self.key(model))
            if not isinstance(data,dict):
                return None
            rows = data.get("results", [])
            if not isinstance(rows,list) or not all(safe_result(r,self.logical) for r in rows):
                return None
            if not rows:return None
            return data
        except (OSError,TypeError,ValueError):
            return None

    def save(self,model,report):
        try:
            data = self.load_all()
            data[self.key(model)] = report
            self.cache_path.parent.mkdir(parents=True,exist_ok=True)
            # Pequeno cache local. Não contém conversa nem prompts do usuário.
            name = None
            try:
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.cache_path.parent,
                                                prefix="desempenho-",suffix=".tmp",delete=False) as f:
                    name = Path(f.name)
                    json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
                name.replace(self.cache_path)
            finally:
                if name is not None:
                    name.unlink(missing_ok=True)
        except (OSError,ValueError):
            pass

    def probe(self,cancel,progress,retry=False):
        if self.probe_result is not None and not retry:
            return self.probe_result
        if not self.gpu_engine.is_file() or not self.cpu_engine().name.endswith("avx2.exe"):
            result = [], "Motor Vulkan indisponível para este processador."
        else:
            progress("Verificando as placas de vídeo pelo Vulkan…")
            # Tenta todos os adaptadores de uma vez (AMD, NVIDIA, Intel etc.).
            # Se um driver antigo bloquear a enumeração, tenta índices
            # isolados, com prazo curto e sem modificar drivers/registro.
            found=[];timed_out=False
            env=Profile(1,1,"Vulkan0",1).environment()
            rc,out,err,timed=self.run([str(self.gpu_engine),"bench","--list-devices"],cancel,12,env)
            timed_out|=timed
            if rc==0 and not timed:
                found=[d for d in parse_devices(out+"\n"+err) if real_gpu(d)]
            if len(found)<max(1,len(self.hardware)) and not cancel.is_set():
                # A enumeração normal pode listar só uma das GPUs instaladas
                # por causa de uma camada de drivers híbridos.
                isolated=[]
                # O número de monitores não é o número de GPUs: a detecção
                # normal não tem limite. Na recuperação, limitar tentativas
                # para que drivers bloqueados não prendam a interface.
                limit=min(8,max(4,len(self.hardware)+2))
                misses=0
                for index in range(limit):
                    if cancel.is_set():break
                    visible=str(index)
                    env=Profile(1,1,"Vulkan0",1,visible=visible).environment()
                    rc,out,err,timed=self.run([str(self.gpu_engine),"bench","--list-devices"],cancel,10,env)
                    timed_out|=timed
                    devices=[d for d in parse_devices(out+"\n"+err,visible) if real_gpu(d)] if rc==0 and not timed else []
                    if devices:
                        # Não eliminar duas placas físicas só porque têm o mesmo nome.
                        isolated.extend(devices);misses=0
                    else:
                        misses+=1
                        if index>=max(1,len(self.hardware)-1) and misses>=2:break
                # Mesma placa pode aparecer na lista normal e na isolada.
                # Compare multiplicidades: duas Radeon idênticas continuam
                # duas placas, sem testar cada adapter normal duas vezes.
                normal_counts={}
                for d in found:normal_counts[d.name]=normal_counts.get(d.name,0)+1
                isolated_counts={}
                for d in isolated:
                    isolated_counts[d.name]=isolated_counts.get(d.name,0)+1
                    if isolated_counts[d.name]>normal_counts.get(d.name,0):found.append(d)
            if found:
                note = f"{len(found)} adaptador(es) Vulkan detectado(s). Todos serão avaliados."
                if timed_out:
                    note += " Outro dispositivo/driver não respondeu à enumeração."
                result = found, note
            elif timed_out:
                result = [], "O driver Vulkan não respondeu ao teste."
            else:
                result = [], "Nenhuma GPU compatível respondeu ao Vulkan."
        if not cancel.is_set():
            self.probe_result = result
        return result

    def bench(self,model,profile,cancel,progress):
        """Mede uma conversa real com o mesmo contexto e motor do Uni."""
        engine = self.gpu_engine if profile.device else self.cpu_engine()
        progress("Testando " + profile.label() + "…")
        with tempfile.TemporaryDirectory(prefix="uni-resposta-teste-") as folder:
            output = Path(folder)/"resposta.txt"
            context=self.benchmark_context
            if context is None:context=min(DEFAULT_CONTEXT,choose_context(model).size)
            args = [str(engine),"cli","--model",str(model),"--ctx-size",str(context),
                    *profile.cli_args(),"--jinja","--reasoning","off","--reasoning-budget","0",
                    "--chat-template-kwargs",'{"enable_thinking":false}',"--temp","0","--seed","42",
                    "--predict",str(RESPONSE_TOKENS),"--ignore-eos","--single-turn","--simple-io",
                    "--no-display-prompt","--color","off","--no-warmup",
                    "--system-prompt",TEST_SYSTEM,"--prompt",TEST_QUESTION,"--output",str(output)]
            metrics = {"question":TEST_QUESTION}
            before = time.monotonic()
            size_gib=sum(p.stat().st_size for p in model_files(model))/1024**3
            timeout=min(210,max(75,round(40+size_gib*12)))
            rc,out,err,timed = self.run(args,cancel,timeout,profile.environment(),measure=metrics)
            elapsed = metrics.get("seconds", time.monotonic()-before)
            if cancel.is_set():
                return None
            match = SPEED_RE.search(out)
            try:
                transcript = output.read_text(encoding="utf-8",errors="replace")
                answer = transcript.split("\nAssistant:\n",1)[1].strip()
            except (OSError,IndexError):
                answer = ""
            if rc==0 and not timed and match and answer and elapsed>0:
                speeds = tuple(map(float,match.groups()))
                if all(math.isfinite(x) and x>0 for x in speeds):
                    row = make_result(profile,speeds)
                    row.update(seconds=elapsed,first=metrics.get("first"),ram_mib=metrics.get("ram_mib"),samples=1)
                    return row
            code = f"0x{rc & 0xffffffff:08X}" if isinstance(rc,int) else "indefinido"
            note = "tempo limite" if timed else (f"falha {code}" if rc else "sem resposta/taxa válida")
            self.failures.append(profile.label()+" — "+note)
            return None

    @staticmethod
    def average(a,b):
        row = dict(a)
        for k in ("seconds","prompt","generation","first"):
            if a.get(k) is not None and b.get(k) is not None:
                row[k] = (a[k]+b[k])/2
        values = [x for x in (a.get("ram_mib"),b.get("ram_mib")) if x is not None]
        if values:
            row["ram_mib"] = max(values)
        row["samples"] = 2
        return row

    def calibrate(self,model,cancel,progress=lambda _:None,*,include_gpu=True,retry=False):
        if cancel.is_set():
            return None
        rows = []
        self.failures = []
        self.benchmark_context=min(DEFAULT_CONTEXT,choose_context(model).size)
        def test(profile):
            if cancel.is_set():
                return None
            row = self.bench(model,profile,cancel,progress)
            if row:
                rows.append(row)
                progress(f"{profile.label()}: {row['seconds']:.1f}s · {row['generation']:.1f} t/s")
            return row
        # Warm the OS file cache once with the standard profile, without
        # changing the model or saving the synthetic conversation.
        progress("Aquecendo o modelo para uma comparação justa…")
        first = self.bench(model,self.default(),cancel,progress)
        if cancel.is_set():
            return None
        candidates = sorted(set((max(1,self.physical//2), self.physical,
                                 (self.physical+self.logical)//2,self.logical)))
        for n in candidates:
            test(Profile(n,n))
            if cancel.is_set():
                return None
            if not rows and first is None:
                break
        if not rows and first is not None:rows.append(first)
        if rows:
            cpu=Profile(**min(rows,key=reading_cost)["profile"])
            if cpu.batch_threads!=self.logical:test(replace(cpu,batch_threads=self.logical))
            cpu=Profile(**min(rows,key=reading_cost)["profile"])
            for batch in (256,512):test(replace(cpu,batch=batch))
            cpu=Profile(**min(rows,key=reading_cost)["profile"])
        else:
            # Uma GPU com muita VRAM ainda pode executar o modelo quando a
            # CPU não consegue medi-lo. Não bloquear a descoberta por isso.
            progress("Não foi possível medir a CPU. Verificando as demais opções…")
            cpu=self.default()
        if cancel.is_set():
            return None
        gpu_note = "Teste de GPU desativado."
        gpu_devices = []
        if include_gpu:
            devices,gpu_note = self.probe(cancel,progress,retry)
            gpu_devices = [asdict(d) for d in devices]
            ordered=sorted(devices,key=lambda d:d.free_mib,reverse=True)
            for device in ordered:
                candidates=gpu_candidates(device,model)
                if not candidates:self.failures.append(device.name+" — VRAM livre insuficiente para um teste seguro.")
                for layers in candidates:
                    if cancel.is_set():
                        return None
                    profile = replace(cpu,device=device.id,layers=layers,gpu_name=device.name,
                                      visible=device.visible,batch=128)
                    row = test(profile)
                    if not row:
                        # Stop on driver errors or allocation failures; the other
                        # adapters and CPU remain usable.
                        break
            if devices:
                gpu_note += (" GPU medida com sucesso." if any(r["profile"]["device"] for r in rows)
                             else " Nenhuma GPU concluiu a geração real.")
        if cancel.is_set():
            return None
        # Confirm the top CPU shortlist and the fastest GPU before ranking
        # the automatic profile. Unstable GPU trials are discarded.
        groups=[([r for r in rows if not r["profile"]["device"]],3)]
        device_groups={}
        for row in rows:
            p=row["profile"]
            if p["device"]:device_groups.setdefault((p["visible"],p["device"]),[]).append(row)
        groups += [(group,1) for group in device_groups.values()]
        for group,count in groups:
            for winner in sorted(group,key=reading_cost)[:count]:
                index = rows.index(winner)
                progress("Confirmando " + Profile(**winner["profile"]).label() + "…")
                again = self.bench(model,Profile(**winner["profile"]),cancel,progress)
                if cancel.is_set():
                    return None
                if again:
                    rows[index] = self.average(winner,again)
                elif winner["profile"]["device"] or len(group)>1:
                    rows.pop(index)
        # Close scores can change after a second pass. Confirm up to two
        # additional CPU candidates that are within 2% of the verified leader.
        confirmed_cpu = [r for r in rows if not r["profile"]["device"] and r.get("samples")==2]
        if confirmed_cpu:
            limit = min(map(reading_cost,confirmed_cpu))*1.02
            close = sorted((r for r in rows if not r["profile"]["device"] and
                            r.get("samples",1)<2 and reading_cost(r)<=limit),key=reading_cost)[:2]
            for winner in close:
                i = rows.index(winner)
                progress("Confirmando perfil próximo ao vencedor…")
                again = self.bench(model,Profile(**winner["profile"]),cancel,progress)
                if cancel.is_set():
                    return None
                if again:
                    rows[i] = self.average(winner,again)
                else:
                    rows.pop(i)
        if not rows:return None
        report = {"results":rows,"gpu_checked":include_gpu,"gpu_note":gpu_note,"devices":gpu_devices,
                  "measured_at":time.strftime("%Y-%m-%d %H:%M"),"failures":list(self.failures),
                  "method":"universal-v3", "tokens":RESPONSE_TOKENS,"context":self.benchmark_context}
        self.save(model,report)
        return report

    def choose(self,report,mode=None,manual=None):
        mode = self.mode if mode is None else mode
        manual = self.manual if manual is None else manual
        rows = report.get("results",[]) if report else []
        cpu = self.default()
        cpu_rows = [r for r in rows if not r["profile"]["device"]]
        gpus = [r for r in rows if r["profile"]["device"]]
        if cpu_rows:
            confirmed = [r for r in cpu_rows if r.get("samples",1)>=2] or cpu_rows
            cpu_best = min(confirmed,key=reading_cost)
            cpu = Profile(**cpu_best["profile"])
            cpu_cost = reading_cost(cpu_best)
        else:
            cpu_cost = float("inf")
        if mode != "cpu" and gpus:
            pool = ([r for r in gpus if r["profile"]["layers"]<999] or gpus) if mode=="hybrid" else gpus
            confirmed = [r for r in pool if r.get("samples",1)>=2] or pool
            selected = min(confirmed,key=reading_cost)
            if mode in ("gpu","hybrid") or reading_cost(selected)<cpu_cost:
                cpu = Profile(**selected["profile"])
        if manual:
            cpu = replace(cpu,threads=manual,batch_threads=manual)
        return cpu

    def resolve(self,model,cancel,progress=lambda _:None):
        mode, manual = self.mode, self.manual
        report = self.report(model)
        if mode == "cpu" and manual:
            return self.choose(report,mode,manual)
        # Uma conversa nunca inicia uma calibração. Somente a ação explícita
        # Calibrar agora mede perfis e salva resultados. GPU manual sem
        # medição usa apenas a enumeração e uma estimativa conservadora.
        profile = self.choose(report,mode,manual)
        if mode in ("gpu","hybrid") and not profile.device and (not report or not report.get("gpu_checked")) and not cancel.is_set():
            progress("Detectando GPU solicitada (sem calibração)…")
            devices,_ = self.probe(cancel,progress)
            for device in sorted(devices,key=lambda d:d.free_mib,reverse=True):
                if cancel.is_set():break
                candidates=gpu_candidates(device,model)
                if mode=="hybrid":candidates=[n for n in candidates if n<999]
                if candidates:
                    layers=999 if mode=="gpu" and 999 in candidates else min(candidates)
                    return replace(profile,device=device.id,layers=layers,gpu_name=device.name,
                                   visible=device.visible,batch=128)
            progress("GPU indisponível para este modelo; usando CPU.")
        return profile

    def fallback(self,model,profile,error):
        report = self.report(model)
        if report and profile.device:
            report["results"] = [r for r in report["results"] if
                                 (r["profile"]["device"],r["profile"].get("visible",""),r["profile"]["gpu_name"])
                                 != (profile.device,profile.visible,profile.gpu_name)]
            report["gpu_note"] = "GPU falhou durante a conversa. CPU em uso. Refaça o teste se desejar."
            self.save(model,report)
        return self.choose(report,"cpu",self.manual)

    def summary(self,model):
        report = self.report(model) if model else None
        profile = self.choose(report)
        if report:
            return profile.label()
        if self.mode in ("gpu","hybrid"):
            return "Sem calibração · GPU por estimativa"
        return profile.label() if self.mode=="cpu" and self.manual else "Sem calibração · CPU padrão"

    def details(self,model,mode=None,manual=None):
        report = self.report(model)
        if not report:
            return "Ainda sem medição para este modelo. O teste não usa o histórico da conversa."
        rows = report["results"]
        lines = [f'Teste real: {report.get("tokens", RESPONSE_TOKENS)} tokens de resposta · contexto de teste {report.get("context",DEFAULT_CONTEXT)} · menor tempo confirmado vence.']
        for i,r in enumerate(sorted(rows,key=reading_cost),1):
            first = f" · 1º texto {r['first']:.1f}s" if r.get("first") is not None else ""
            ram = f" · RAM pico {r['ram_mib']:.0f} MiB" if r.get("ram_mib") is not None else ""
            lines.append(f'{i}. {Profile(**r["profile"]).label()}\n'
                         f'    Total {reading_cost(r):.1f}s{first} · entrada {r["prompt"]:.1f} t/s · saída {r["generation"]:.1f} t/s{ram}'
                         +(" · confirmado" if r.get("samples")==2 else ""))
        for device in report.get("devices",[]):
            lines.append(f'{device["name"]}: {device["memory_mib"]} MiB de memória Vulkan, {device["free_mib"]} MiB livres na detecção.')
        failed = report.get("failures",[])
        if failed:
            lines.append("\nNão concluídos:")
            lines.extend(str(item) for item in failed)
        return report.get("gpu_note","")+"\n\n"+"\n".join(lines)+"\n\nSelecionado: "+self.choose(report,mode,manual).label()
