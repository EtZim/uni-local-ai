"""Testes do SSE e das fronteiras de uma resposta, sem Qt nem modelo real."""
import json,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from local_ai import OfflineAI,ContextMemoryError,EngineError
from contexto import ContextPlan

class StreamTests(unittest.TestCase):
    def server(self,frames,checks=None):
        class Response:
            status=200
            def __iter__(self):
                for i,frame in enumerate(frames):
                    if checks:checks(i)
                    if frame=="DONE":yield b"data: [DONE]\n\n"
                    else:yield b"data: "+json.dumps(frame,ensure_ascii=False).encode()+b"\n\n"
        class Connection:
            def __init__(self,*args,**kwargs):pass
            def request(self,*args,**kwargs):pass
            def getresponse(self):return Response()
            def close(self):pass
        return Connection
    def event(self,**delta):
        return {"choices":[{"index":0,"delta":delta}]}
    def finish(self,reason):
        return {"choices":[{"index":0,"delta":{},"finish_reason":reason}]}
    def test_live_chunks_before_done_without_reasoning(self):
        seen=[]
        frames=[self.event(reasoning_content="não publicar"),self.event(content="Olá"),
                self.event(content=", mundo!"),self.finish("stop"),"DONE"]
        def check(i):
            if i==2:self.assertEqual(seen,["Olá"])
        with patch("local_ai.http.client.HTTPConnection",self.server(frames,check)):
            result=OfflineAI._chat_response(1,"x",[],on_text=seen.append)
        self.assertEqual(result,"Olá, mundo!")
        self.assertEqual("".join(seen),result)
        self.assertNotIn("não publicar","".join(seen))
    def test_repeticao_em_tokens_recebidos_nao_e_duplicada_pelo_cliente(self):
        seen=[]
        frames=[self.event(content="de "),self.event(content="de"),self.finish("stop"),"DONE"]
        with patch("local_ai.http.client.HTTPConnection",self.server(frames)):
            result=OfflineAI._chat_response(1,"x",[],on_text=seen.append)
        self.assertEqual(result,"de de")
        self.assertEqual("".join(seen),result)
    def test_length_and_broken_stream_not_completed(self):
        for frames in ([self.event(content="parcial"),self.finish("length"),"DONE"],
                       [self.event(content="parcial")]):
            seen=[]
            with patch("local_ai.http.client.HTTPConnection",self.server(frames)):
                with self.assertRaises(ValueError):OfflineAI._chat_response(1,"x",[],on_text=seen.append)
            self.assertEqual("".join(seen),"parcial")
    def test_retry_resets_preview(self):
        instance=object.__new__(OfflineAI);instance.closed=False
        plan=ContextPlan(8192,32768,None,None,None,None,"teste")
        seen=[];attempts=[]
        def fake(model,messages,cancel,work,profile,engine,telemetry,p,emit):
            attempts.append(p.size)
            if len(attempts)==1:raise ContextMemoryError("memória","erro")
            emit("texto");return "texto"
        instance._generate_context=fake
        with patch("local_ai.choose_context",return_value=plan):
            self.assertEqual(instance.generate(Path("a"),[],threading.Event(),Path("."),None,None,on_text=seen.append),"texto")
        self.assertEqual(attempts,[8192,4096]);self.assertEqual(seen,[None,None,"texto"])
    def test_cancel_does_not_emit_or_generate(self):
        instance=object.__new__(OfflineAI);instance.closed=False
        seen=[];cancel=threading.Event();cancel.set()
        instance._generate_context=lambda *a:self.fail("não deve gerar")
        with patch("local_ai.choose_context",return_value=ContextPlan(4096,None,None,None,None,None,"teste")):
            self.assertEqual(instance.generate(Path("a"),[],cancel,Path("."),None,None,on_text=seen.append),"")
        self.assertEqual(seen,[])
if __name__=="__main__":unittest.main(verbosity=2)
