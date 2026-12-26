"""Motor de conversa portátil para arquivos GGUF locais."""

import atexit
import ctypes
import http.client
import json
import queue
import secrets
import socket
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

from audio_local import asset_root
from modelos import ModelFolder
from servicos import AppError, chat_messages
from desempenho import Performance
from diagnostico import Telemetry
from contexto import choose_context, smaller_context, allocated_context, memory_status, allocation_failure, MIB


class EngineError(AppError):
    def __init__(self, message, details, exit_code=None):
        super().__init__(message)
        self.details = details
        self.exit_code = exit_code


class ContextMemoryError(EngineError):
    pass


class OfflineAI:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.models = ModelFolder(self.directory / "Modelos-IA")
        engine_dir = self.directory / "motor-assinado"
        self.baseline = engine_dir / ("llama-base.exe" if os.name == "nt" else "llama")
        self.engine = self.baseline
        # PF_AVX2_INSTRUCTIONS_AVAILABLE. Older processors use the baseline build.
        if os.name == "nt" and ctypes.windll.kernel32.IsProcessorFeaturePresent(40):
            optimized = engine_dir / "llama-avx2.exe"
            if optimized.is_file():
                self.engine = optimized
        self.process = None
        self.closed = False
        self.lock = threading.Lock()
        self.turn_lock = threading.Lock()
        self.performance = Performance(self.directory, asset_root() / "desempenho-0.1.json",
                                       lambda: self.engine, engine_dir / "llama-vulkan.exe",
                                       self.run_test_process)
        atexit.register(self.close)

    def check_engine(self):
        if not self.engine.is_file():
            raise EngineError(
                "O arquivo do motor local está ausente.",
                f"Arquivo esperado:\n{self.engine}\n\nExecute Preparar-Uni.cmd ou confira se o pacote portátil foi extraído por completo. "
                "Se o Windows notificou um bloqueio, confira o Histórico de proteção em Segurança do Windows.",
            )

    def available_models(self):
        return self.models.list()

    def configure(self, mode, threads):
        self.performance.configure(mode, threads)

    def calibrate(self, model, cancel, progress=lambda _: None):
        with self.turn_lock:
            if cancel.is_set() or self.closed:
                return None
            self.check_engine()
            return self.performance.calibrate(self.models.resolve(model), cancel, progress, retry=True)

    def run_test_process(self, args, cancel, timeout, env=None, measure=None):
        # Arquivos temporários em vez de PIPE evitam bloquear por excesso de
        # saída. O mesmo controle de processo serve para teste e conversa.
        with TemporaryDirectory(prefix="uni-teste-") as folder:
            out, err = Path(folder)/"stdout.txt", Path(folder)/"stderr.txt"
            process, timed = None, False
            try:
                with self.lock:
                    if self.closed or cancel.is_set():
                        return -1, "", "", False
                    with out.open("wb") as stdout, err.open("wb") as stderr:
                        process = subprocess.Popen(args, cwd=str(Path(args[0]).parent),
                            stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, env=env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self.process = process
                started = time.monotonic()
                deadline = started + timeout
                while process.poll() is None:
                    if measure is not None:
                        self.observe_test(process,out,started,measure)
                    if cancel.wait(.08) or self.closed:
                        break
                    if time.monotonic() >= deadline:
                        timed = True
                        break
                if measure is not None:
                    measure["seconds"] = time.monotonic()-started
                    self.observe_test(process,out,started,measure,finished=True)
                self.stop_process(process)
                return (process.poll(), out.read_text(encoding="utf-8",errors="replace"),
                        err.read_text(encoding="utf-8",errors="replace"), timed)
            except OSError as error:
                return -1, "", str(error), False
            finally:
                self.stop_process(process)
                with self.lock:
                    if self.process is process:
                        self.process = None

    @staticmethod
    def observe_test(process,out,started,measure,finished=False):
        if measure.get("first") is None and not finished:
            try:
                data = out.read_text(encoding="utf-8",errors="replace")
                marker = "> "+measure["question"]+"\n"
                if marker in data:
                    tail = data.split(marker,1)[1].lstrip()
                    if tail and not tail.startswith("[ Prompt:") and not tail.startswith("Exiting"):
                        measure["first"] = time.monotonic()-started
            except OSError:
                pass
        if os.name == "nt":
            try:
                from ctypes import wintypes
                class Counters(ctypes.Structure):
                    _fields_ = [("cb",wintypes.DWORD),("faults",wintypes.DWORD)] + [
                        (name,ctypes.c_size_t) for name in ("peak","working","quota_peak_paged",
                        "quota_paged","quota_peak_nonpaged","quota_nonpaged","pagefile","peak_pagefile")]
                counters = Counters()
                counters.cb = ctypes.sizeof(counters)
                if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(int(process._handle)),
                        ctypes.byref(counters),counters.cb):
                    measure["ram_mib"] = max(measure.get("ram_mib",0),counters.peak/1024**2)
            except (OSError,AttributeError,ValueError):
                pass

    def reply(self, model, history, question, cancel=None, memories=(), prior=(), progress=lambda _: None,
              *, dialog_system=None, base_instruction="", telemetry=None, on_text=None):
        cancel = cancel if cancel is not None else threading.Event()
        with self.turn_lock:
            if cancel.is_set() or self.closed:
                return ""
            self.check_engine()
            model_path = self.models.resolve(model)
            # Ligação: contexto independente de qualquer histórico ou memória.
            # Somente a base explicitamente salva pelo usuário pode adicionar sistema.
            if dialog_system == "":
                messages = [{"role": "user", "content": question}]
            else:
                messages = chat_messages(history, question, memories, prior)
                if dialog_system is not None:
                    if messages and messages[0]["role"] == "system":
                        messages[0] = {"role": "system", "content": dialog_system}
                    elif dialog_system:
                        messages.insert(0, {"role": "system", "content": dialog_system})
            base_instruction = base_instruction.strip()
            if base_instruction:
                if messages and messages[0]["role"] == "system":
                    messages[0] = {"role": "system", "content": base_instruction + "\n\n" + messages[0]["content"]}
                else:
                    messages.insert(0, {"role": "system", "content": base_instruction})
            with TemporaryDirectory(prefix="nimbo-") as directory:
                work = Path(directory)
                profile = self.performance.resolve(model_path, cancel, progress)
                if cancel.is_set() or self.closed:
                    return ""
                self.performance.active = profile
                progress("Preparando a resposta · " + profile.label())
                if profile.device:
                    try:
                        return self.generate(model_path, messages, cancel, work,
                                             profile, self.performance.gpu_engine, telemetry, on_text)
                    except EngineError as error:
                        if cancel.is_set() or self.closed:
                            return ""
                        # A GPU pode não ter memória suficiente no contexto
                        # real, ou o driver pode falhar após o teste.
                        profile = self.performance.fallback(model_path,profile,error)
                        self.performance.active = profile
                        progress("GPU indisponível nesta conversa. Continuando pela CPU…")
                try:
                    return self.generate(model_path, messages, cancel, work, profile, self.engine, telemetry, on_text)
                except EngineError as error:
                    if (error.exit_code != 0xC000001D or self.engine == self.baseline
                            or cancel.is_set() or self.closed):
                        raise
                    self.engine = self.baseline
                    self.check_engine()
                    return self.generate(model_path, messages, cancel, work, profile, self.engine, telemetry, on_text)

    @staticmethod
    def _local_port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            return listener.getsockname()[1]

    @staticmethod
    def _health(port, secret):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            connection.request("GET", "/health", headers={"Authorization": "Bearer " + secret})
            response = connection.getresponse()
            response.read()
            return response.status == 200
        except (OSError, http.client.HTTPException):
            return False
        finally:
            connection.close()

    @staticmethod
    def _local_json(port, secret, path, payload=None):
        connection=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
        try:
            connection.request("POST" if payload is not None else "GET",path,
                               body=json.dumps(payload,ensure_ascii=False).encode("utf-8") if payload is not None else None,
                               headers={"Content-Type":"application/json","Authorization":"Bearer "+secret})
            response=connection.getresponse()
            data=response.read()
            return json.loads(data) if response.status==200 else None
        except (OSError,http.client.HTTPException,ValueError):
            return None
        finally:connection.close()

    @staticmethod
    def _chat_response(port, secret, messages, observer=None,on_text=None):
        # A API nativa separa tokens de raciocínio e conteúdo público. Não
        # inclua o raciocínio, rótulos do terminal ou metadados no próximo turno.
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=None)
        try:
            body={"messages":messages,"stream":True}
            if observer is not None:
                # Endpoints auxiliares locais; não adicionam textos ao prompt.
                observer.update(force=True,stage="Calculando tokens da entrada")
                rendered=OfflineAI._local_json(port,secret,"/apply-template",{"messages":messages})
                if isinstance(rendered,dict) and isinstance(rendered.get("prompt"),str):
                    tokens=OfflineAI._local_json(port,secret,"/tokenize",{"content":rendered["prompt"],
                                                        "add_special":True,"parse_special":True})
                    if isinstance(tokens,dict) and isinstance(tokens.get("tokens"),list):
                        count=len(tokens["tokens"])
                        observer.update(force=True,prompt_tokens=count)

                observer.update(force=True,stage="Processando entrada")
                body.update(stream_options={"include_usage":True},timings_per_token=True)
            payload = json.dumps(body,ensure_ascii=False).encode("utf-8")
            connection.request("POST", "/v1/chat/completions", body=payload,
                               headers={"Content-Type": "application/json",
                                        "Authorization": "Bearer " + secret})
            response = connection.getresponse()
            if observer is not None and response.status in (400,422):
                # A versão do servidor pode não aceitar opções de telemetria.
                response.read();connection.close()
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=None)
                connection.request("POST","/v1/chat/completions",
                    body=json.dumps({"messages":messages,"stream":True},ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type":"application/json","Authorization":"Bearer "+secret})
                response=connection.getresponse()
            if response.status != 200:
                raise ValueError(f"Resposta HTTP {response.status} do motor local.")
            parts = []
            pending=[];last_emit=None
            def emit(force=False):
                nonlocal last_emit
                if on_text is None or not pending:return
                now=time.monotonic()
                if force or last_emit is None or now-last_emit>=.055:
                    chunk="".join(pending);pending.clear();last_emit=now
                    try:on_text(chunk)
                    except Exception:pass
            finish = None
            done = False
            for line in response:
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    done = True
                    break
                packet = json.loads(data)
                if observer is not None:observer.packet(packet)
                if "error" in packet:
                    raise ValueError("O motor informou um erro durante a geração.")
                for choice in packet.get("choices", ()):
                    if choice.get("index", 0) != 0:
                        continue
                    delta = choice.get("delta") or {}
                    content = delta.get("content")
                    if isinstance(content, str):
                        parts.append(content)
                        if content and on_text is not None:
                            pending.append(content);emit()
                    if choice.get("finish_reason") is not None:
                        finish = choice["finish_reason"]
            emit(force=True)
            if not done or finish is None:
                raise ValueError("O fluxo do motor terminou sem confirmar o fim da resposta.")
            if finish == "length":
                raise ValueError("O modelo atingiu o limite do contexto antes de concluir a resposta.")
            if finish != "stop":
                raise ValueError("O modelo encerrou sem uma resposta de chat completa.")
            result = "".join(parts).strip()
            if not result:
                raise ValueError("O modelo terminou sem uma resposta em texto.")
            if observer is not None:
                from fala_texto import adjacent_repetitions
                observer.update(force=True, adjacent_repetitions=adjacent_repetitions(result))
            return result
        finally:
            connection.close()

    def generate(self, model, messages, cancel, work, profile, engine, telemetry=None,on_text=None):
        plan=choose_context(model)
        while not cancel.is_set() and not self.closed:
            try:
                if on_text is not None:
                    try:on_text(None)
                    except Exception:pass
                return self._generate_context(model,messages,cancel,work,profile,engine,telemetry,plan,on_text)
            except ContextMemoryError:
                # Somente erros de alocação durante a inicialização. Nunca
                # regere nem descarte uma resposta por ter utilizado o contexto.
                smaller=smaller_context(plan)
                if smaller is None or plan.retries>=3 or cancel.is_set() or self.closed:raise
                plan=smaller
        return ""

    @staticmethod
    def _startup_log(log_path):
        try:
            with log_path.open("rb") as log:
                log.seek(max(0,log.seek(0,os.SEEK_END)-65536))
                return log.read().decode("utf-8","replace")
        except OSError:return ""

    def _generate_context(self, model, messages, cancel, work, profile, engine, telemetry, plan,on_text=None):
        log_path = asset_root() / "logs" / "motor-offline.log"
        process = None
        reader = None
        stream_active=None
        observer=Telemetry(model,profile.label(),telemetry,plan) if telemetry is not None else None
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            port = self._local_port()
            secret = secrets.token_urlsafe(32)
            keyfile = work / "local-api-key.txt"
            keyfile.write_text(secret, encoding="ascii")
            cli=profile.cli_args()
            # KV em RAM física quando a GPU participa; a estimativa não conta
            # VRAM disponível, evitando reservas excessivas em GPUs com pouca memória.
            if getattr(profile,"device",None):
                if "--no-kv-offload" not in cli:cli += ["--no-kv-offload"]
            if "--batch-size" not in cli:cli += ["--batch-size","256"]
            if "--ubatch-size" not in cli:cli += ["--ubatch-size","128"]
            args = [
                str(engine), "serve", "--model", str(model), "--ctx-size", str(plan.size),
                *cli,
                "--host", "127.0.0.1", "--port", str(port), "--api-key-file", str(keyfile),
                "--parallel", "1", "--no-cache-prompt", "--cache-ram", "0",
                "--no-ui", "--offline", "--jinja", "--predict", "-1",
                "--no-context-shift", "--no-warmup", "--reasoning-format", "deepseek",
            ]
            with self.lock:
                if cancel.is_set() or self.closed:
                    return ""
                with log_path.open("wb") as log:
                    log.write(f"Motor: {engine}\nModelo: {model.name}\nPerfil: {profile.label()}\nContexto solicitado: {plan.size}\n".encode("utf-8"))
                    log.flush()
                    try:
                        process = subprocess.Popen(
                            args, cwd=engine.parent, stdin=subprocess.DEVNULL,
                            stdout=log, stderr=log, env=profile.environment(),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                    except OSError as error:
                        raise self.start_error(error, log_path, engine) from error
                    self.process = process

            last_memory_check=0.
            while not cancel.is_set() and not self.closed:
                if process.poll() is not None:
                    error=self.exit_error(model, process.returncode, log_path)
                    if allocation_failure(self._startup_log(log_path),error.exit_code):
                        raise ContextMemoryError("Memória insuficiente para carregar o contexto.",error.details,error.exit_code)
                    raise error
                if self._health(port, secret):
                    real=allocated_context(self._startup_log(log_path))
                    if observer is not None:
                        updates={"stage":"Modelo carregado","load_seconds":time.monotonic()-observer.start}
                        if real:updates.update(context=real,context_confirmed=True)
                        observer.update(force=True,**updates)
                    break
                now=time.monotonic()
                if now-last_memory_check>=1 and plan.size>512 and plan.available is not None:
                    last_memory_check=now
                    ram=memory_status()
                    if ram and (ram.available<256*MIB or (ram.commit is not None and ram.commit<128*MIB)):
                        raise ContextMemoryError("Memória livre crítica ao carregar o modelo.","O Uni reduziu o contexto para proteger o sistema.")

                if observer is not None:observer.update()
                if cancel.wait(.12):
                    return ""
            if cancel.is_set() or self.closed:
                return ""
            results = queue.Queue(maxsize=1)
            stream_active=threading.Event();stream_active.set()
            def stream(delta):
                if on_text is not None and stream_active.is_set() and not cancel.is_set() and not self.closed:
                    on_text(delta)
            def receive():
                try:
                    if on_text is not None:result=self._chat_response(port,secret,messages,observer,stream)
                    elif observer is not None:result=self._chat_response(port,secret,messages,observer)
                    else:result=self._chat_response(port,secret,messages)
                    results.put((result,None))
                except Exception as error:
                    results.put(("", error))
            reader = threading.Thread(target=receive, daemon=True, name="uni-local-http")
            reader.start()
            while not cancel.is_set() and not self.closed:
                try:
                    answer, error = results.get(timeout=.08)
                except queue.Empty:
                    if observer is not None:observer.update()
                    if process.poll() is not None:
                        raise self.exit_error(model, process.returncode, log_path)
                    continue
                if cancel.is_set() or self.closed:
                    return ""
                if error:
                    if process.poll() is not None:
                        raise self.exit_error(model, process.returncode, log_path)
                    raise EngineError(str(error), self.log_details(model, log_path))
                if observer is not None:observer.update(force=True,stage="Concluído")
                return answer
            return ""
        except OSError as error:
            raise EngineError("Não foi possível preparar a comunicação local com o motor.", str(error)) from error
        finally:
            if stream_active is not None:stream_active.clear()
            if observer is not None and observer.data.get("stage")!="Concluído":
                observer.update(force=True,stage="Cancelado" if cancel.is_set() or self.closed else "Interrompido")
            self.stop_process(process)
            if reader is not None:
                reader.join(timeout=2)
            with self.lock:
                if self.process is process:
                    self.process = None

    def start_error(self, error, log_path, engine=None):
        code = getattr(error, "winerror", None)
        messages = {
            2: "O Windows não encontrou o executável do motor local.",
            5: "O Windows negou acesso ao executável do motor local.",
            126: "O Windows não encontrou uma biblioteca do motor local.",
            193: "O Windows não conseguiu abrir esta versão do motor local.",
            225: "O Windows informou que a proteção bloqueou o executável do motor local.",
            226: "O Windows informou que a proteção removeu o executável do motor local.",
            577: "O Windows recusou a assinatura do executável do motor local.",
            1260: "Uma política do Windows bloqueou o executável do motor local.",
            4551: "O Controle de Aplicativos do Windows bloqueou o motor local.",
        }
        return EngineError(
            messages.get(code, "Não foi possível iniciar o motor local."),
            f"Motor: {engine or self.engine}\n{error}\nRegistro: {log_path}",
        )

    @staticmethod
    def log_details(model, log_path):
        details = f"Modelo: {model.name}\nRegistro: {log_path}"
        try:
            with log_path.open("rb") as log:
                length = log.seek(0, os.SEEK_END)
                log.seek(max(0, length - 4096))
                tail = log.read().decode("utf-8", errors="replace").strip()
            if tail:
                details += "\n\n" + tail
        except OSError:
            pass
        return details

    def exit_error(self, model, code, log_path):
        status = code & 0xFFFFFFFF
        message = {
            0xC0000135: "Falta uma biblioteca do motor local no Windows.",
            0xC000007B: "O Windows encontrou uma biblioteca incompatível com o motor local.",
            0xC000001D: "O processador não reconheceu uma instrução do motor local.",
            0xC0000428: "O Windows recusou a assinatura de um arquivo do motor local.",
        }.get(status, "O motor local encerrou antes de responder.")
        detail = f"Código de saída: {code} (0x{status:08X})\n{self.log_details(model, log_path)}"
        return EngineError(message, detail, exit_code=status)

    def close(self):
        with self.lock:
            self.closed = True
            process = self.process
        self.stop_process(process)

    @staticmethod
    def stop_process(process):
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            except OSError:
                pass


def packaged_model():
    source = Path(os.environ.get("UNI_HOME", Path(__file__).resolve().parent.parent))
    return OfflineAI(source.resolve())
