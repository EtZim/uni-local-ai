"""Testes de grupo, antecipação, mascotes e participação sem bloquear."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import sys,tempfile,threading,time,unittest
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication,QWidget,QComboBox,QDialog,QLabel
from audio_local import voice_profile
from interligacao import Seat,GroupRun,LinkedDialog,SeatEditor
from servicos import chat_messages
from local_ai import OfflineAI
from unittest.mock import patch
from memorias import MemoryStore
from preferencias import base_instruction,save_base_instruction
from mascote import Avatar,Conversation,BehaviorSettingsDialog,AboutDialog,DIALOG_FLAGS


class Models:
    def resolve(self,name):
        if name not in ("Qwen.gguf","Lumi.gguf"):raise ValueError("Modelo indisponível.")
        return Path(name)


class Backend:
    def __init__(self):
        self.models=Models();self.calls=[];self.delay=.025;self.active=0;self.maximum=0;self.script=[]
    def reply(self,model,history,question,cancel,memories,prior,progress,**kw):
        self.calls.append((model,question,dict(kw,history=history,memories=memories,prior=prior)));self.active+=1;self.maximum=max(self.maximum,self.active)
        try:
            if cancel.wait(self.delay):return ""
            return self.script.pop(0) if self.script else "Resposta do "+model+"."
        finally:self.active-=1


class Voice:
    def __init__(self):
        self.calls=[];self.delay=.015;self.active=0;self.maximum=0;self.started=[];self.finished=[]
    def has_kokoro(self):return True
    def speak(self,text,cancel,profile):
        self.calls.append((text,profile));self.started.append(time.monotonic())
        self.active+=1;self.maximum=max(self.maximum,self.active)
        try:cancel.wait(self.delay)
        finally:self.active-=1;self.finished.append(time.monotonic())


class Mic:
    def __init__(self):self.calls=0
    def run(self,cancel,emit):
        self.calls+=1;emit("ready",None)
        if not cancel.wait(.015):
            emit("speaking","minha fala")
            emit("final",("minha fala sobre estrelas",b"x"*18000))
        cancel.wait(.1)


class Owner(QWidget):
    def __init__(self,folder):
        super().__init__()
        self.store=MemoryStore(folder/"test.sqlite3");self.session=self.store.create()
        self.backend=Backend();self.models=QComboBox()
        self.models.addItem("Qwen","Qwen.gguf");self.models.addItem("Lumi","Lumi.gguf")
        self.settings=QSettings(str(folder/"settings.ini"),QSettings.Format.IniFormat)
        self.avatar=SimpleNamespace(state="idle",swarm=SimpleNamespace(set_activity=lambda *a:None,
            clear_expression=lambda:None,express=lambda *a:None),reset_pulse=lambda:None)
        self.speakers={"faber":"Faber","dora":"Dora"}
        self.voice_profile=voice_profile("faber")
        self.voice_output=Voice();self.voice_input=Mic()
        self.improve_transcript=True
        self.transcript_review=SimpleNamespace(revise=lambda pcm,cancel:"Minha fala sobre estrelas revisada.")


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.owner=Owner(Path(self.tmp.name))
        self.d=LinkedDialog(self.owner,"");self.d.show()
        self.d.human_text.setText("O que você pensa sobre astronomia?")
        self.d.rounds.setValue(1)

    def tearDown(self):
        self.d.abort();self.d.hide();self.owner.store.close();self.d.deleteLater()
        self.owner.deleteLater();self.app.processEvents();self.tmp.cleanup()

    def wait(self,condition,timeout=4):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            self.app.processEvents()
            if condition():return
            time.sleep(.005)
        self.fail("tempo limite: "+self.d.status.text())

    def roster(self,n):
        self.d.seats=[self.d._default_seat(i+1,self.owner.session if i==0 else 0) for i in range(n)]
        self.d._refresh_list()

    def complete(self):
        return not self.d.running and self.d.phase=="idle"

    def test_stream_group_voice_and_forward_only_when_completed(self):
        release=threading.Event();started=threading.Event();calls=[]
        def stream(model,history,question,cancel,memories,prior,progress,**kw):
            calls.append(question)
            if len(calls)==1:
                kw["on_text"](None);kw["on_text"]("Primeira frase.")
                started.set()
                while not release.wait(.015):
                    if cancel.is_set():return ""
                kw["on_text"](" Fim.")
                return "Primeira frase. Fim."
            return "Segunda resposta."
        self.owner.backend.reply=stream
        try:
            self.d.start_or_continue()
            self.wait(lambda:started.is_set() and self.d.preview.rendered=="Primeira frase.")
            self.assertEqual(len(calls),1)
            self.assertEqual(self.owner.voice_output.calls,[])
            self.assertEqual(len(self.owner.store.messages(self.d.run_state.group_session)),1)
            release.set()
            self.wait(self.complete)
            self.assertEqual(calls[1],"Primeira frase. Fim.")
            self.assertEqual(self.owner.voice_output.calls[0][0],"Primeira frase. Fim.")
            self.assertFalse(self.d.preview.isVisible())
        finally:release.set()

    def test_stream_preview_resets_on_group_pause(self):
        release=threading.Event()
        def stream(model,history,question,cancel,memories,prior,progress,**kw):
            kw["on_text"]("Texto temporário")
            while not release.wait(.015):
                if cancel.is_set():return ""
            return "Resposta."
        self.owner.backend.reply=stream
        try:
            self.d.start_or_continue();self.wait(lambda:self.d.preview.rendered=="Texto temporário")
            self.d.pause();self.wait(lambda:self.d.phase=="idle")
            self.assertEqual(self.owner.voice_output.calls,[])
            self.assertFalse(self.d.preview.isVisible())
            self.assertEqual(self.d.preview.rendered,"")
        finally:release.set()

    def test_group_attachments_and_message_actions(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtWidgets import QMessageBox
        from arquivos import Attachment
        self.d.mute.setChecked(True)
        self.d.attachments.set_items([Attachment("exemplo.txt","arquivo de teste")])
        self.d.send_human();self.wait(self.complete)
        self.assertIn("arquivo de teste",self.owner.backend.calls[0][1])
        self.assertEqual(self.d.attachments.items,[])
        key=next(k for k,v in self.d.group_rows.items() if v[4] is not None)
        row=self.d.group_rows[key];group,exchange=row[3],row[5]
        self.assertIn("Copiar",self.d.transcript.toPlainText())
        self.d._message_action(QUrl(f"uni:copy:{key}"))
        self.assertEqual(self.app.clipboard().text(),row[1])
        self.d._message_action(QUrl(f"uni:listen:{key}"))
        self.wait(lambda:self.d.manual_read_id is None)
        self.assertEqual(self.owner.voice_output.calls[-1][0],row[1])
        with patch("interligacao.QMessageBox.question",return_value=QMessageBox.StandardButton.Yes):
            self.d._message_action(QUrl(f"uni:delete:{key}"))
        self.assertNotIn(key,self.d.group_rows)
        self.assertIsNone(self.owner.store.message(group,key))
        self.assertIsNone(self.owner.store.message(*exchange))

    def test_four_models_voice_and_history(self):
        self.roster(4)
        self.d.seats[1]=replace(self.d.seats[1],voice=voice_profile("dora",speed=90))
        self.d.seats[2]=replace(self.d.seats[2],speak=False)
        self.d.start_or_continue();self.wait(self.complete)
        run=self.d.run_state
        self.assertEqual(run.total,4)
        self.assertEqual(self.owner.backend.maximum,1)
        self.assertEqual([a[0] for a in self.owner.backend.calls],["Qwen.gguf","Lumi.gguf","Qwen.gguf","Lumi.gguf"])
        self.assertNotIn("temperature",self.owner.backend.calls[1][2]);self.assertNotIn("max_tokens",self.owner.backend.calls[1][2])
        self.assertEqual(self.owner.backend.calls[0][1],"O que você pensa sobre astronomia?")
        self.assertEqual(self.owner.backend.calls[1][1],"Resposta do Qwen.gguf.")
        self.assertEqual(self.owner.backend.calls[2][1],"Resposta do Lumi.gguf.")
        self.assertTrue(all(call[2]["dialog_system"]=="" and call[2]["history"]==[] and call[2]["memories"]==() and call[2]["prior"]==() for call in self.owner.backend.calls))
        self.assertEqual(len(self.owner.voice_output.calls),3)
        self.assertEqual(self.owner.voice_output.calls[1][1].speaker,"dora")
        self.assertEqual(len(self.owner.store.messages(run.group_session)),5)
        ids=set()
        for s in run.participants:
            ids.add(s.session)
            self.assertEqual(len(self.owner.store.messages(s.session)),2)
        self.assertEqual(len(ids),4)

    def test_rounds_continue_without_human(self):
        self.roster(3);self.d.rounds.setValue(2);self.d.mute.setChecked(True)
        self.d.start_or_continue();self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,6)
        self.assertEqual(len(self.owner.store.messages(self.d.run_state.group_session)),7)
        self.assertTrue(self.d.human_text.isEnabled())

    def test_participation_during_generation(self):
        self.roster(3);self.d.mute.setChecked(True);self.owner.backend.delay=.15
        self.d.start_or_continue();self.wait(lambda:len(self.owner.backend.calls)==1)
        self.assertTrue(self.d.mic_button.isEnabled())
        self.d.request_floor()
        self.d.human_text.setText("Uma pergunta minha.");self.d.send_human()
        self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,3)
        self.assertIn("Uma pergunta minha.",self.owner.backend.calls[1][1])
        self.assertEqual(len(self.owner.store.messages(self.d.run_state.group_session)),5)

    def test_microphone_during_conversation(self):
        self.roster(3);self.d.mute.setChecked(True);self.owner.backend.delay=.23
        self.d.start_or_continue();self.d.start_mic()
        self.wait(self.complete)
        self.assertEqual(self.owner.voice_input.calls,1)
        self.assertIn("Minha fala sobre estrelas revisada.",self.owner.backend.calls[1][1])
        self.assertIsNone(self.d.mic_cancel)
        self.assertEqual(self.d.run_state.total,3)

    def test_overlap_and_mascots(self):
        self.roster(3);self.owner.backend.delay=.10;self.owner.voice_output.delay=.55
        before=self.d.mascots.mascots[1].swarm
        self.d.start_or_continue()
        self.wait(lambda:self.d.speech_job and self.d.gen_job)
        self.assertEqual(self.d.mascots.mascots[1].state,"speak")
        self.assertEqual(self.d.mascots.mascots[2].state,"think")
        self.assertEqual(self.d.mascots.mascots[3].state,"idle")
        self.wait(lambda:self.d.ready is not None)
        self.assertEqual(self.d.mascots.mascots[2].state,"ready")
        self.assertEqual(self.d.run_state.total,1)
        self.assertEqual(len(self.owner.store.messages(self.d.run_state.group_session)),2)
        self.assertEqual(len(self.owner.voice_output.calls),1)
        self.d._refresh_list();self.assertIs(before,self.d.mascots.mascots[1].swarm)
        self.d.float_button.setChecked(True);self.app.processEvents()
        self.assertTrue(self.d.stage.isVisible())
        self.assertFalse(self.d.stage.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(self.d.stage.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint)
        self.assertEqual(self.d.stage.view.model().rowCount(),3)
        self.d.stage.close();self.app.processEvents()
        self.assertFalse(self.d.float_button.isChecked())
        self.d.showMinimized();self.app.processEvents()
        self.assertTrue(self.d.isMinimized())
        self.assertTrue(self.d.running)
        self.d.showNormal();self.app.processEvents()
        self.wait(self.complete)
        self.assertEqual(self.owner.backend.maximum,1)
        self.assertEqual(self.owner.voice_output.maximum,1)
        self.assertEqual(self.d.run_state.total,3)
        self.assertTrue(all(m.state=="idle" for m in self.d.mascots.mascots.values()))

    def test_human_invalidates_ready_without_interrupting_speech(self):
        self.roster(3);self.owner.backend.delay=.07;self.owner.voice_output.delay=.5
        self.d.start_or_continue();self.wait(lambda:self.d.ready is not None and self.d.speech_job)
        old_speech=self.d.speech_job
        self.d.human_text.setText("Incluam meu ponto: estrelas.");self.d.send_human()
        self.assertIsNone(self.d.ready)
        self.assertIs(self.d.speech_job,old_speech)
        self.assertFalse(old_speech[1].is_set())
        self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,3)
        self.assertIn("Incluam meu ponto: estrelas.",self.owner.backend.calls[2][1])
        self.assertEqual(len(self.owner.store.messages(self.d.run_state.group_session)),5)
        self.assertEqual(len(self.owner.voice_output.calls),3)

    def test_human_invalidates_inflight(self):
        self.owner.backend.delay=.22;self.owner.voice_output.delay=.5
        self.d.start_or_continue();self.wait(lambda:self.d.speech_job and self.d.gen_job)
        job=self.d.gen_job
        self.d.human_text.setText("Nova contribuicao humana.");self.d.send_human()
        self.assertTrue(job[1].is_set())
        self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,2)
        self.assertIn("Nova contribuicao humana.",self.owner.backend.calls[-1][1])
        self.assertEqual(self.owner.backend.maximum,1)

    def test_skip_audio_keeps_prefetched_reply(self):
        self.owner.backend.delay=.08;self.owner.voice_output.delay=.55
        self.d.start_or_continue();self.wait(lambda:self.d.ready is not None)
        self.d.skip_speech();self.wait(self.complete)
        self.assertEqual(len(self.owner.backend.calls),2)
        self.assertEqual(self.d.run_state.total,2)
        self.assertEqual(self.owner.voice_output.maximum,1)

    def test_disable_overlap(self):
        self.d.pipeline.setChecked(False);self.owner.voice_output.delay=.3
        self.d.start_or_continue();self.wait(lambda:self.d.speech_job is not None)
        self.assertIsNone(self.d.gen_job)
        self.assertEqual(len(self.owner.backend.calls),1)
        self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,2)

    def test_pause_both_lanes(self):
        self.owner.backend.delay=.19;self.owner.voice_output.delay=.6
        self.d.start_or_continue();self.wait(lambda:self.d.gen_job and self.d.speech_job)
        self.d.pause();self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,1)
        self.assertEqual(len(self.owner.voice_output.calls),1)
        self.d.start_or_continue();self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,2)
        self.assertEqual(len(self.owner.voice_output.calls),2)
        self.assertEqual(self.owner.backend.maximum,1)

    def test_pause_cancel_and_continue(self):
        self.owner.backend.delay=.13;self.d.mute.setChecked(True)
        self.d.start_or_continue();self.wait(lambda:len(self.owner.backend.calls)==1)
        self.d.pause();self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,0)
        self.assertEqual(len(self.owner.store.messages(self.owner.session)),0)
        self.d.start_or_continue();self.wait(self.complete)
        self.assertEqual(self.d.run_state.total,2)

    def test_start_selected_recipient_from_send(self):
        self.roster(3);self.d.mute.setChecked(True)
        self.d.recipient.setCurrentIndex(self.d.recipient.findData(2))
        self.d.human_text.setText("Oi, tudo bem?")
        self.d.send_human();self.wait(self.complete)
        self.assertEqual([a[0] for a in self.owner.backend.calls],["Lumi.gguf","Qwen.gguf","Qwen.gguf"])
        self.assertEqual([a[1] for a in self.owner.backend.calls],["Oi, tudo bem?","Resposta do Lumi.gguf.","Resposta do Qwen.gguf."])
        self.assertEqual(self.d.recipient.currentData(),0)
        self.assertEqual(self.d.run_state.next_index,1)

    def test_user_targets_other_while_speaking(self):
        self.roster(3);self.owner.backend.delay=.15;self.owner.voice_output.delay=.55
        self.d.start_or_continue();self.wait(lambda:self.d.speech_job and self.d.gen_job)
        self.d.recipient.setCurrentIndex(self.d.recipient.findData(3))
        self.d.human_text.setText("Você gosta de planetas?");self.d.send_human()
        self.wait(self.complete)
        self.assertEqual(self.owner.backend.calls[2][0],self.d.seats[2].model)
        self.assertEqual(self.owner.backend.calls[2][1],"Você gosta de planetas?")
        self.assertEqual(len(self.owner.voice_output.calls),3)

    def test_two_human_messages_not_discarded(self):
        self.roster(4);self.owner.backend.delay=.14;self.owner.voice_output.delay=.5
        self.d.start_or_continue();self.wait(lambda:self.d.speech_job and self.d.gen_job)
        for uid,msg in ((3,"Primeira pergunta"),(2,"Segunda pergunta")):
            self.d.recipient.setCurrentIndex(self.d.recipient.findData(uid))
            self.d.human_text.setText(msg);self.d.send_human()
        self.wait(self.complete)
        self.assertEqual(self.owner.backend.calls[2][1],"Primeira pergunta")
        self.assertEqual(self.owner.backend.calls[3][1],"Segunda pergunta")
        self.assertEqual(self.d.run_state.total,4)

    def test_no_added_prompts_or_fake_dialog_filter(self):
        self.d.mute.setChecked(True)
        first="IA 2: um exemplo que escrevi. 😊"
        self.owner.backend.script=[first,"Uma resposta real."]
        self.d.start_or_continue();self.wait(self.complete)
        self.assertEqual(len(self.owner.backend.calls),2)
        self.assertEqual(self.owner.backend.calls[1][1],first)
        self.assertEqual(self.owner.backend.calls[1][2]["dialog_system"],"")
        self.assertNotIn("Orientação atual do Mestre",self.owner.backend.calls[1][1])

    def test_no_legacy_history_or_other_context(self):
        self.roster(2);self.d.mute.setChecked(True);self.d.rounds.setValue(2)
        self.owner.store.add_message(self.owner.session,"user","Orientação atual do Mestre:\nVocê é um grupo secreto.")
        self.owner.store.add_message(self.owner.session,"assistant","Mensagem antiga")
        self.d.start_or_continue();self.wait(self.complete)
        self.assertTrue(all(call[2]["history"]==[] and call[2]["dialog_system"]=="" for call in self.owner.backend.calls))

    def test_complete_long_text_forwarded_unchanged(self):
        long_text=" ".join("Esta é uma frase completa sobre astronomia." for _ in range(150))+" Última frase!"
        self.owner.backend.script=[long_text,"Concordo."]
        self.d.start_or_continue();self.wait(self.complete)
        self.assertEqual(self.owner.backend.calls[1][1],long_text)
        self.assertEqual(self.owner.voice_output.calls[0][0],long_text)
        messages=self.owner.store.messages(self.d.run_state.participants[0].session)
        self.assertEqual(messages[-1]["text"],long_text)
        self.assertEqual(len(self.owner.backend.calls),2)

    def test_start_using_microphone(self):
        self.d.mute.setChecked(True)
        self.d.human_text.clear()
        self.d.recipient.setCurrentIndex(self.d.recipient.findData(self.d.seats[1].uid))
        self.d.start_mic()
        self.wait(lambda:self.d.run_state is not None and self.complete())
        self.assertEqual(self.owner.backend.calls[0][1],"Minha fala sobre estrelas revisada.")
        self.assertEqual(self.owner.backend.calls[0][0],self.d.seats[1].model)

    def test_old_behavior_parameters_ignored(self):
        import json
        self.owner.settings.setValue("group/seats",json.dumps([{"uid":1,"name":"IA 1","model":"Qwen.gguf","session":self.owner.session,"persona":"Explique que está em grupo","history":True,"chain_history":True,"max_tokens":160,"temperature":0.1}]))
        again=LinkedDialog(self.owner,"")
        try:
            self.assertFalse(hasattr(again.seats[0],"history"))
            editor=SeatEditor(again,again.seats[0],again.available,again.store.sessions(),again.speakers,"")
            self.assertTrue(all(not hasattr(editor,field) for field in ("persona","history","tokens","temp")))
            editor.deleteLater()
        finally:again.abort();again.deleteLater()

    def test_duplicate_session_rejected(self):
        self.d.seats[1]=replace(self.d.seats[1],session=self.owner.session)
        self.d.start_or_continue()
        self.assertIsNone(self.d.run_state)
        self.assertEqual(len(self.owner.backend.calls),0)

    def test_roster_editor_and_persistence(self):
        self.roster(5);self.d.seats[4]=replace(self.d.seats[4],name="Astrônoma",speak=False,voice=voice_profile("dora"))
        self.d._save_seats()
        again=LinkedDialog(self.owner,"")
        try:
            self.assertEqual(len(again.seats),5);self.assertEqual(again.seats[-1].name,"Astrônoma")
            self.assertFalse(again.seats[-1].speak)
            editor=SeatEditor(again,again.seats[-1],again.available,self.owner.store.sessions(),again.speakers,"")
            self.assertEqual(editor.value().voice.speaker,"dora")
            editor.deleteLater()
        finally:again.abort();again.deleteLater()

    def test_close_during_speech(self):
        self.owner.voice_output.delay=.5;self.owner.backend.delay=.15
        self.d.start_or_continue();self.wait(lambda:self.d.speech_job and self.d.gen_job)
        self.d.reject();self.wait(lambda:not self.d.isVisible())
        self.assertEqual(len(self.owner.store.messages(self.owner.session)),2)

    def test_normal_chat_no_default_system(self):
        self.assertEqual(chat_messages([],"Oi"),[{"role":"user","content":"Oi"}])
        old="Orientação atual do Mestre:\nGrupo. Escreva somente sua próxima mensagem, sem rótulo"
        history=[{"role":"user","content":old},{"role":"assistant","content":"Resposta antiga"},{"role":"user","content":"Meu texto"},{"role":"assistant","content":"Resposta"}]
        self.assertEqual(chat_messages(history,"Oi"),history[2:]+[{"role":"user","content":"Oi"}])
        self.assertIn("Nota escolhida",chat_messages([],"Oi",["Nota escolhida"])[0]["content"])

    def test_chat_http_only_user_message_and_public_answer(self):
        import json
        captured={}
        events=[
            {"choices":[{"index":0,"delta":{"role":"assistant"}}]},
            {"choices":[{"index":0,"delta":{"reasoning_content":"Simulação de diálogo interno"}}]},
            {"choices":[{"index":0,"delta":{"content":"Olá! "}}]},
            {"choices":[{"index":0,"delta":{"reasoning_content":"Raciocínio adicional","content":"Tudo bem?"}}]},
            {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]},
        ]
        class FakeResponse:
            status=200
            def __iter__(self):
                return iter([b"data: "+json.dumps(x,ensure_ascii=False).encode()+b"\n\n" for x in events]+[b"data: [DONE]\n"])
        class FakeConnection:
            def __init__(self,host,port,timeout):
                captured.update(host=host,port=port,timeout=timeout)
            def request(self,method,path,body,headers):
                captured.update(method=method,path=path,body=json.loads(body),headers=headers)
            def getresponse(self):return FakeResponse()
            def close(self):pass
        with patch("local_ai.http.client.HTTPConnection",FakeConnection):
            self.assertEqual(OfflineAI._chat_response(12345,"segredo",[{"role":"user","content":"oi"}]),"Olá! Tudo bem?")
        self.assertEqual(captured["host"],"127.0.0.1")
        self.assertEqual(captured["path"],"/v1/chat/completions")
        self.assertEqual(captured["body"],{"messages":[{"role":"user","content":"oi"}],"stream":True})
        self.assertIsNone(captured["timeout"])

    def test_engine_isolates_group_even_if_context_passed(self):
        from tempfile import TemporaryDirectory
        from threading import Event,Lock
        with TemporaryDirectory() as temp:
            root=Path(temp)
            engine=root/"engine.exe";engine.touch()
            instance=object.__new__(OfflineAI)
            instance.closed=False;instance.turn_lock=Lock();instance.engine=instance.baseline=engine
            instance.models=SimpleNamespace(resolve=lambda name:Path(name))
            profile=SimpleNamespace(device="",label=lambda:"teste")
            instance.performance=SimpleNamespace(resolve=lambda *a:profile)
            supplied=[]
            instance.generate=lambda model,messages,*args:supplied.append(messages) or "Oi!"
            reply=instance.reply("modelo.gguf",[{"role":"user","content":"Nome secreto"}],"oi",Event(),["memoria"],["Sessão antiga"],dialog_system="")
            self.assertEqual(reply,"Oi!")
            self.assertEqual(supplied,[[{"role":"user","content":"oi"}]])

    def test_server_uses_neutral_flags_and_cancel(self):
        from threading import Event,Lock
        from tempfile import TemporaryDirectory
        captured=[];stopped=[]
        class FakeProcess:
            returncode=None
            def poll(self):return None
        with TemporaryDirectory() as temp:
            root=Path(temp)
            model=root/"m.gguf";engine=root/"e.exe"
            instance=object.__new__(OfflineAI)
            instance.lock=Lock();instance.closed=False;instance.process=None
            instance.stop_process=lambda proc:stopped.append(proc)
            instance._health=lambda *a:True
            profile=SimpleNamespace(cli_args=lambda:[],label=lambda:"teste",environment=lambda:{})
            def fake_popen(args,**kwargs):
                captured.extend(args);return FakeProcess()
            messages=[{"role":"user","content":"oi"}]
            instance._chat_response=lambda port,key,rows:"Oi!" if rows==messages else ""
            with patch("local_ai.asset_root",lambda:root),patch("local_ai.subprocess.Popen",fake_popen):
                self.assertEqual(instance.generate(model,messages,Event(),root,profile,engine),"Oi!")
                self.assertIn("serve",captured)
                self.assertEqual(captured[captured.index("--predict")+1],"-1")
                self.assertEqual(captured[captured.index("--host")+1],"127.0.0.1")
                self.assertEqual(captured[captured.index("--reasoning-format")+1],"deepseek")
                for flag in ("--system-prompt-file","--temp","--top-p","--top-k","--reasoning","--reasoning-budget","--chat-template-kwargs"):
                    self.assertNotIn(flag,captured)
                self.assertIn("--no-context-shift",captured)
                cancel=Event()
                def interrupt(*a):
                    cancel.set()
                    return "Não publicar"
                instance._chat_response=interrupt
                self.assertEqual(instance.generate(model,messages,cancel,root,profile,engine),"")
            self.assertEqual(len(stopped),2)

    def test_incomplete_or_reasoning_only_is_not_forwarded(self):
        import json
        class FakeResponse:
            status=200
            def __iter__(self):
                return iter(lines)
        class FakeConnection:
            def __init__(self,*a,**kw):pass
            def request(self,*a,**kw):pass
            def getresponse(self):return FakeResponse()
            def close(self):pass
        for data,finish,done in [
            ({"reasoning_content":"Pensamento"},"stop",True),
            ({"content":"Texto incompleto"},"length",True),
            ({"content":"Texto incompleto"},None,False),
        ]:
            packet={"choices":[{"index":0,"delta":data,"finish_reason":finish}]}
            lines=[b"data: "+json.dumps(packet).encode()+b"\n"]
            if done:lines.append(b"data: [DONE]\n")
            with patch("local_ai.http.client.HTTPConnection",FakeConnection):
                with self.assertRaises(ValueError):
                    OfflineAI._chat_response(1234,"segredo",[{"role":"user","content":"oi"}])

    def test_configured_base_is_global_and_optional(self):
        self.assertEqual(base_instruction(self.owner.settings),"")
        editor=BehaviorSettingsDialog(self.owner,self.owner.settings)
        self.assertEqual(editor.editor.toPlainText(),"")
        editor.deleteLater()
        save_base_instruction(self.owner.settings,"  Seu nome é Astro. Responda em português.  ")
        again=BehaviorSettingsDialog(self.owner,self.owner.settings)
        self.assertEqual(again.editor.toPlainText(),"Seu nome é Astro. Responda em português.")
        again.deleteLater()
        self.d.mute.setChecked(True)
        self.d.start_or_continue();self.wait(self.complete)
        self.assertTrue(all(call[2]["base_instruction"]=="Seu nome é Astro. Responda em português." for call in self.owner.backend.calls))
        self.assertTrue(all(not call[2]["history"] and not call[2]["memories"] for call in self.owner.backend.calls))
        save_base_instruction(self.owner.settings,"   ")
        self.assertEqual(base_instruction(self.owner.settings),"")

    def test_engine_adds_only_explicit_system_in_clean_group(self):
        from threading import Event, Lock
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);engine=root/"engine.exe";engine.touch()
            instance=object.__new__(OfflineAI)
            instance.closed=False;instance.turn_lock=Lock();instance.engine=instance.baseline=engine
            instance.models=SimpleNamespace(resolve=lambda name:Path(name))
            profile=SimpleNamespace(device="",label=lambda:"teste")
            instance.performance=SimpleNamespace(resolve=lambda *a:profile)
            supplied=[]
            instance.generate=lambda model,messages,*args:supplied.append(messages) or "Oi!"
            instance.reply("modelo.gguf",[{"role":"user","content":"Nome antigo"}],"oi",Event(),["memoria"],["Sessão antiga"],dialog_system="",base_instruction="Seja breve.")
            self.assertEqual(supplied[0],[{"role":"system","content":"Seja breve."},{"role":"user","content":"oi"}])
            instance.reply("modelo.gguf",[],"oi",Event(),base_instruction="")
            self.assertEqual(supplied[1],[{"role":"user","content":"oi"}])
            instance.reply("modelo.gguf",[],"oi",Event(),["nota"],base_instruction="Seja breve.")
            self.assertEqual(supplied[2][0]["role"],"system")
            self.assertTrue(supplied[2][0]["content"].startswith("Seja breve.\n\n"))
            self.assertIn("nota",supplied[2][0]["content"])

    def test_main_window_flags_minimize_restore_and_base(self):
        folder=Path(self.tmp.name)
        fake=Backend()
        fake.configure=lambda *a:None
        fake.models.path=folder
        fake.available_models=lambda:["Qwen.gguf","Lumi.gguf"]
        fake.performance=SimpleNamespace(summary=lambda *a:"CPU")
        fake.close=lambda:None
        settings=QSettings(str(folder/"main-settings.ini"),QSettings.Format.IniFormat)
        db=MemoryStore(folder/"main.sqlite3")
        avatar=Avatar()
        chat=None
        try:
            with patch("mascote.packaged_model",lambda:fake),patch("mascote.QSettings",lambda *a:settings),patch("mascote.MemoryStore",lambda:db):
                chat=Conversation(avatar)
                avatar.show()
                chat.toggle()
                self.wait(lambda:not chat.refreshing)
                about=AboutDialog(chat)
                credits=" ".join(x.text() for x in about.findChildren(QLabel))
                self.assertIn("Ivanildo Rodrigues da Silva Junior",credits)
                self.assertIn("Vida 7 Pilares",credits)
                self.assertIn("MIT",credits)
                self.assertEqual(about.site_button.toolTip(),"https://vida7pilares.com/")
                about.deleteLater()
                self.assertTrue(avatar.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
                for window in (chat,self.d):
                    self.assertFalse(window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
                    self.assertTrue(window.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint)
                self.assertFalse(DIALOG_FLAGS & Qt.WindowType.WindowStaysOnTopHint)
                chat.showMinimized();self.app.processEvents()
                self.assertTrue(chat.isMinimized())
                chat.toggle();self.app.processEvents()
                self.assertFalse(chat.isMinimized())
                def edit(dialog):
                    dialog.editor.setPlainText("Você se chama Astro.")
                    return QDialog.DialogCode.Accepted
                with patch("mascote.foreground",edit):chat.behavior_options()
                self.assertEqual(base_instruction(settings),"Você se chama Astro.")
                chat.voice_button.setChecked(False)
                release=threading.Event()
                reply_before=fake.reply
                def streamed(model,history,question,cancel,memories,prior,progress,**kw):
                    kw["on_text"]("Resposta parcial")
                    while not release.wait(.01):
                        if cancel.is_set():return ""
                    return reply_before(model,history,question,cancel,memories,prior,progress,**kw)
                fake.reply=streamed
                chat.ask("oi")
                try:
                    self.wait(lambda:chat.preview.rendered=="Resposta parcial")
                    self.assertEqual(chat.state,"think")
                    self.assertEqual(len(db.messages(chat.session)),1)
                finally:release.set()
                self.wait(lambda:len(fake.calls)==1 and chat.state=="idle")
                self.assertFalse(chat.preview.isVisible())
                self.assertEqual(fake.calls[0][2]["base_instruction"],"Você se chama Astro.")
                chat.entry.setText("rascunho")
                before=len(db.messages(chat.session))
                release_calibration=threading.Event()
                def fake_calibrate(name,cancel,progress):
                    progress("Testando CPU · 4 threads…")
                    while not release_calibration.wait(.01):
                        if cancel.is_set():return None
                    return {"results":[1]}
                fake.calibrate=fake_calibrate
                fake.performance.details=lambda *a:"CPU · 10 t/s"
                chat.start_benchmark("Qwen.gguf")
                self.wait(lambda:chat.calibration_dialog.attempts==1)
                calibration=chat.calibration_dialog
                self.assertEqual(chat.avatar.swarm.appearance.layout,"calibracao")
                self.assertFalse(chat.entry.isEnabled())
                self.assertTrue(calibration.isVisible())
                chat.ask("não enviar")
                self.assertEqual(len(db.messages(chat.session)),before)
                release_calibration.set()
                self.wait(lambda:not calibration.active)
                self.assertTrue(calibration.isVisible())
                self.assertIn("CPU · 10 t/s",calibration.log.toPlainText())
                self.assertTrue(calibration.close_button.isEnabled())
                calibration.accept()
                self.assertIsNone(chat.calibration_dialog)
                self.assertEqual(chat.entry.text(),"rascunho")
                release_calibration.clear()
                chat.start_benchmark("Qwen.gguf")
                calibration=chat.calibration_dialog
                self.wait(lambda:calibration.attempts==1)
                calibration.reject()
                self.wait(lambda:not calibration.active)
                self.assertIn("cancelada",calibration.stage.text())
                calibration.reject()
                self.assertIsNone(chat.calibration_dialog)
                chat.open_linked();self.app.processEvents()
                linked=chat.linked_dialog
                self.assertIsNotNone(linked)
                self.assertFalse(chat.isVisible())
                self.assertFalse(avatar.isVisible())
                self.assertFalse(avatar.animation.isActive())
                self.assertTrue(linked.isVisible())
                self.assertFalse(linked.isModal())
                self.assertEqual(len(linked.mascots.mascots),len(linked.seats))
                self.assertGreaterEqual(len(linked.mascots.mascots),2)
                linked.showMinimized();self.app.processEvents()
                self.assertTrue(linked.isMinimized())
                self.assertFalse(avatar.isVisible())
                chat.toggle();self.app.processEvents()
                self.assertFalse(linked.isMinimized())
                self.assertFalse(chat.isVisible())
                linked.reject();self.wait(lambda:chat.linked_dialog is None)
                self.assertTrue(chat.isVisible())
                self.assertTrue(avatar.isVisible())
                self.assertTrue(avatar.animation.isActive())
                self.assertEqual(chat.entry.text(),"rascunho")
        finally:
            if chat is not None:
                chat.shutdown();chat.hide();chat.deleteLater()
            else:db.close()
            avatar.animation.stop();avatar.hide();avatar.deleteLater()

    def test_group_atomic_write(self):
        g=self.owner.store.create()
        self.assertRaises(ValueError,self.owner.store.record_group_turn,self.owner.session,999999,"q","a","IA")
        self.assertEqual(len(self.owner.store.messages(self.owner.session)),0)
        self.owner.store.record_group_turn(self.owner.session,g,"q","a","IA 1")
        self.assertEqual(len(self.owner.store.messages(self.owner.session)),2)
        self.assertEqual(len(self.owner.store.messages(g)),1)

if __name__=="__main__":unittest.main()
