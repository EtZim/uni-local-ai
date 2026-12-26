"""Conversas interligadas: mensagens diretas, mascotes individuais e fala em sequência."""
from dataclasses import asdict, dataclass, field, replace
from collections import deque
from html import escape
import json
from pathlib import Path
import queue
import threading
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSpinBox, QTextBrowser, QVBoxLayout, QWidget, QSplitter, QApplication, QMessageBox,
)
from aparencia import extract_expressions
from audio_local import (DEFAULT_VOICE, KOKORO, VOICE_LIMITS, VoiceProfile,
                         reviewed_or_original, speech_text, voice_defaults, voice_profile)
from servicos import AppError
from preferencias import base_instruction
from arquivos import compose_message, MAX_CHARS
from ui_extras import AttachmentBar, MetricsPanel, StreamPreview, save_response
from mascotes_grupo import MascotRoster, RosterDelegate, FloatingStage, UID_ROLE
GROUP_WINDOW_FLAGS = (Qt.WindowType.Window | Qt.WindowType.WindowTitleHint |
                      Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinimizeButtonHint |
                      Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowCloseButtonHint)
EDITOR_WINDOW_FLAGS = (Qt.WindowType.Dialog | Qt.WindowType.WindowTitleHint |
                       Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinimizeButtonHint |
                       Qt.WindowType.WindowCloseButtonHint)

STYLE_GROUP = """
QGroupBox { border: 1px solid #30455f; border-radius: 10px; margin-top: 10px;
    padding: 8px; color: #c8d8ee; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 11px; padding: 0 4px; }
QTextBrowser, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    background: #0b131f; border: 1px solid #30455f; border-radius: 8px;
    color: #e8effb; padding: 6px; selection-background-color: #31516c;
}
QPlainTextEdit:focus, QSpinBox:focus { border-color: #73dae0; }
QListWidget::item { padding: 8px 7px; }
QSplitter::handle { background: #25364b; width: 3px; }
"""
COLORS = ("#92c3ff","#d5aeff","#f6c788","#f1a8c4","#9ae5bf","#a1d9e5")
HUMAN_COLOR = "#78e4dc"


@dataclass(frozen=True)
class Seat:
    uid: int
    name: str
    session: int
    model: str
    speak: bool = True
    voice: VoiceProfile = DEFAULT_VOICE

    @property
    def label(self):
        return f"IA {self.uid}"

    @property
    def display(self):
        return f"{self.name} ({self.label})" if self.name != self.label else self.label


@dataclass
class GroupRun:
    """Roteamento privado ao aplicativo, sem identidade ou histórico de grupo."""
    participants: tuple
    first_message: str
    remaining: int | None
    group_session: int
    next_index: int=0
    total: int=0
    human_inbox: deque=field(default_factory=deque)
    next_message: str=field(init=False)

    def __post_init__(self):
        if not self.participants:
            raise ValueError("Adicione pelo menos uma IA.")
        ids=[p.session for p in self.participants]
        if 0 in ids or len(set(ids))!=len(ids) or self.group_session in ids:
            raise ValueError("Cada participante precisa de uma sessão distinta.")
        if not 0<=self.next_index<len(self.participants):
            raise ValueError("Escolha o primeiro participante.")
        self.first_message=self.first_message.strip()
        if not self.first_message or len(self.first_message)>MAX_CHARS+10000:
            raise ValueError("Escreva uma mensagem válida, incluindo anexos dentro do limite.")
        self.next_message=self.first_message
        if self.remaining is not None and self.remaining<1:
            raise ValueError("Escolha pelo menos uma rodada.")

    def turn(self):
        if self.remaining==0:
            raise ValueError("Não é o turno de uma IA.")
        index=self.next_index
        question=self.next_message
        if self.human_inbox:
            uid,question=self.human_inbox[0]
            if uid:
                index=next((i for i,s in enumerate(self.participants) if s.uid==uid),index)
        return index,self.participants[index],question

    def accept(self,index,question,text):
        expected,seat,incoming=self.turn()
        if index!=expected or question!=incoming or not text.strip():
            raise ValueError("Resposta fora do turno.")
        if self.human_inbox:
            self.human_inbox.popleft()
        # Nenhum nome, papel ou instrução é inserido na mensagem seguinte.
        self.next_message=text
        self.next_index=(index+1)%len(self.participants)
        if self.remaining is not None:self.remaining-=1
        self.total+=1

    def accept_human(self,uid,text):
        if text.strip():self.human_inbox.append((uid,text.strip()))


def label(text, style=None):
    out=QLabel(text)
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setWordWrap(True)
    if style:
        out.setObjectName(style)
    return out


class SeatEditor(QDialog):
    def __init__(self,parent,seat,available,sessions,speakers,style,*,session_locked=False):
        super().__init__(parent)
        self.setWindowTitle("Configurar "+seat.label)
        self.setStyleSheet(style+STYLE_GROUP)
        self.setMinimumWidth(450)
        self.original=seat
        self.speakers=speakers
        outer=QVBoxLayout(self)
        outer.addWidget(label("Participante · "+seat.label,"dialogTitle"))
        form=QFormLayout()
        self.name=QLineEdit(seat.name);self.name.setMaxLength(40)
        form.addRow("Nome de exibição",self.name)
        self.session=QComboBox()
        self.session.addItem("Criar nova conversa",0)
        for row in sessions:
            self.session.addItem(row["title"],row["id"])
        self.session.setCurrentIndex(max(0,self.session.findData(seat.session)))
        self.session.setEnabled(not session_locked)
        form.addRow("Conversa",self.session)
        self.model=QComboBox()
        for title,value in available:
            self.model.addItem(title,value)
            self.model.setItemData(self.model.count()-1,value,Qt.ItemDataRole.ToolTipRole)
        self.model.setCurrentIndex(max(0,self.model.findData(seat.model)))
        self.model.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model.setMinimumContentsLength(16)
        form.addRow("Modelo local",self.model)
        outer.addLayout(form)
        audio=QGroupBox("Voz deste participante")
        vf=QFormLayout(audio)
        self.speak=QCheckBox("Ler respostas em áudio");self.speak.setChecked(seat.speak)
        vf.addRow(self.speak)
        self.voice=QComboBox()
        for key,title in speakers.items():
            self.voice.addItem(title,key)
        self.voice.setCurrentIndex(max(0,self.voice.findData(seat.voice.speaker)))
        vf.addRow("Voz",self.voice)
        self.adjust={}
        for key,title,suffix in (("speed","Velocidade"," %"),("pitch","Tom"," (0,1 semitom)"),("timbre","Timbre"," (0,1 dB)"),("volume","Volume"," %")):
            spin=QSpinBox();spin.setRange(*VOICE_LIMITS[key]);spin.setValue(getattr(seat.voice,key));spin.setSuffix(suffix)
            self.adjust[key]=spin
            vf.addRow(title,spin)
        self.voice.currentIndexChanged.connect(self.voice_changed)
        outer.addWidget(audio)
        buttons=QHBoxLayout()
        cancel=QPushButton("Cancelar");cancel.clicked.connect(self.reject)
        save=QPushButton("Salvar");save.setObjectName("primary");save.clicked.connect(self.accept)
        buttons.addWidget(cancel);buttons.addWidget(save)
        outer.addLayout(buttons)

    def voice_changed(self,_):
        d=voice_defaults(self.voice.currentData())
        for key,spin in self.adjust.items():
            spin.setValue(getattr(d,key))

    def value(self):
        name=self.name.text().strip() or self.original.label
        if name.casefold() in ("você","usuario","usuário"):
            raise ValueError("Escolha um nome diferente de Você.")
        profile=voice_profile(self.voice.currentData(),**{k:v.value() for k,v in self.adjust.items()})
        return replace(self.original,name=name,session=self.session.currentData(),model=self.model.currentData(),
                       speak=self.speak.isChecked(),voice=profile)


class LinkedDialog(QDialog):
    def __init__(self,owner,style):
        # Janela independente, normal e minimizável, nunca sempre no topo.
        super().__init__(None, GROUP_WINDOW_FLAGS)
        self.owner=owner
        self.backend,self.store,self.settings=owner.backend,owner.store,owner.settings
        self.style=style
        self.setWindowTitle("Uni · Conversas interligadas")
        self.setStyleSheet(style+STYLE_GROUP)
        self.resize(980,700);self.setMinimumSize(680,540)
        if self.screen():
            area=self.screen().availableGeometry()
            self.resize(min(980,area.width()-32),min(700,area.height()-48))
        self.setModal(False)
        self.available=[(owner.models.itemText(i),owner.models.itemData(i))
                        for i in range(owner.models.count()) if owner.models.itemData(i)]
        if not self.available:
            raise AppError("Importe um modelo GGUF antes de interligar conversas.")
        self.speakers=dict(getattr(owner,"speakers",{"faber":"Faber · Piper"}))
        if not getattr(owner.voice_output,"has_kokoro",lambda:False)():
            self.speakers={k:v for k,v in self.speakers.items() if k not in KOKORO}
        if not self.speakers:
            self.speakers={"faber":"Faber · Piper"}
        self.run_state=None
        self.running=False
        self.detach=False
        self.closing=False
        self.aborted=False
        self.ticket=0
        self.results=queue.SimpleQueue()
        self.current_turn=None
        self.gen_job=None
        self.speech_job=None
        self.gen_prefetch=False
        self.ready=None
        self.speaking_seat=None
        self.pending_human=deque()
        self.gen_progress=""
        self.pause_reason=""
        self.input_state="idle"
        self.mascots=MascotRoster(getattr(owner.avatar,"audio",None))
        self.stage=None
        self.input_epoch=0
        self.mic_cancel=None
        self.review_cancel=None
        self.changed_sessions=set()
        self.group_rows={}
        self.metrics_by_uid={}
        self.manual_read_id=None
        self.seats=self._load_seats()
        self.next_uid=max((s.uid for s in self.seats),default=0)+1
        self._build()
        self.timer=QTimer(self);self.timer.timeout.connect(self._poll);self.timer.start(45)
        self._refresh_list();self._controls()

    def _default_seat(self,uid,session=0,model=None):
        choice=self.available[(uid-1)%len(self.available)][1]
        profile=getattr(self.owner,"voice_profile",DEFAULT_VOICE)
        if not isinstance(profile,VoiceProfile) or profile.speaker not in self.speakers:
            profile=voice_defaults(next(iter(self.speakers)))
        return Seat(uid,f"IA {uid}",session,model or choice,True,profile)

    def _load_seats(self):
        try:
            rows=json.loads(self.settings.value("group/seats","[]",type=str))
        except (ValueError,TypeError):
            rows=[]
        valid_models={v for _,v in self.available}
        valid_sessions={r["id"] for r in self.store.sessions()}
        result=[];seen=set()
        if isinstance(rows,list):
            for item in rows:
                try:
                    uid=int(item["uid"])
                    if uid<1 or uid in seen:
                        continue
                    voice=item.get("voice",{})
                    speaker=voice.get("speaker","faber")
                    if speaker not in self.speakers:
                        speaker=next(iter(self.speakers))
                    profile=voice_profile(speaker,**{k:voice[k] for k in VOICE_LIMITS if k in voice})
                    model=item.get("model")
                    session=item.get("session",0)
                    name=str(item.get("name") or f"IA {uid}")[:40]
                    result.append(Seat(uid,name,session if session in valid_sessions else 0,
                        model if model in valid_models else self.available[0][1],
                        bool(item.get("speak",True)),profile))
                    seen.add(uid)
                except (ValueError,TypeError,KeyError,AttributeError):
                    continue
        if result:
            return result
        a=self.settings.value("linked/sessionA",self.owner.session or 0,type=int)
        b=self.settings.value("linked/sessionB",0,type=int)
        a=a if a in valid_sessions else 0
        b=b if b in valid_sessions and b!=a else 0
        ma=self.settings.value("linked/modelA",self.owner.models.currentData() or "",type=str)
        mb=self.settings.value("linked/modelB","",type=str)
        return [self._default_seat(1,a,ma if ma in valid_models else None),
                self._default_seat(2,b,mb if mb in valid_models else next((v for _,v in self.available if v!=ma),None))]

    def _save_seats(self):
        self.settings.setValue("group/seats",json.dumps([asdict(s) for s in self.seats],ensure_ascii=False))
        self.settings.sync()

    def _build(self):
        outer=QVBoxLayout(self);outer.setContentsMargins(16,14,16,14);outer.setSpacing(8)
        outer.addWidget(label("Conversas interligadas","dialogTitle"))
        split=QSplitter(Qt.Orientation.Horizontal)
        sidebar=QWidget();left=QVBoxLayout(sidebar);left.setContentsMargins(0,0,8,0)
        left.addWidget(label("Participantes · ordem de fala","fieldLabel"))
        self.roster=QListWidget();self.roster.setAlternatingRowColors(False)
        self.roster.setSpacing(2)
        self.roster.setUniformItemSizes(True)
        self.roster.setItemDelegate(RosterDelegate(self.roster,self.mascots))
        self.roster.currentRowChanged.connect(self._roster_selected)
        self.roster.itemDoubleClicked.connect(lambda _:self.edit_seat())
        left.addWidget(self.roster,1)
        addrow=QHBoxLayout()
        self.add_button=QPushButton("+ IA");self.add_button.clicked.connect(self.add_seat)
        self.edit_button=QPushButton("Configurar");self.edit_button.clicked.connect(self.edit_seat)
        self.remove_button=QPushButton("Remover");self.remove_button.clicked.connect(self.remove_seat)
        for b in (self.add_button,self.edit_button,self.remove_button):addrow.addWidget(b)
        left.addLayout(addrow)
        order=QHBoxLayout()
        self.up=QPushButton("↑");self.up.setToolTip("Mover antes na ordem");self.up.clicked.connect(lambda:self.move_seat(-1))
        self.down=QPushButton("↓");self.down.setToolTip("Mover depois na ordem");self.down.clicked.connect(lambda:self.move_seat(1))
        order.addWidget(self.up);order.addWidget(self.down);order.addStretch(1)
        left.addLayout(order)
        self.pipeline=QCheckBox("Antecipar próxima resposta")
        self.pipeline.setChecked(self.settings.value("group/overlap",True,type=bool))
        self.pipeline.setToolTip("A próxima IA lê a mensagem e pensa enquanto a anterior fala. Desative se o computador ficar lento.")
        self.pipeline.toggled.connect(self._pipeline_changed)
        left.addWidget(self.pipeline)
        self.float_button=QPushButton("Mascotes flutuantes")
        self.float_button.setCheckable(True)
        self.float_button.toggled.connect(self._toggle_stage)
        left.addWidget(self.float_button)
        self.mute=QCheckBox("Silenciar todas as IAs")
        self.mute.toggled.connect(self._mute_changed);left.addWidget(self.mute)
        self.metrics_picker=QComboBox()
        self.metrics_picker.currentIndexChanged.connect(self._refresh_metrics)
        left.addWidget(self.metrics_picker)
        self.metrics=MetricsPanel(self)
        left.addWidget(self.metrics)
        sidebar.setMinimumWidth(280)
        right=QWidget();main=QVBoxLayout(right);main.setContentsMargins(8,0,0,0)
        self.transcript=QTextBrowser();self.transcript.setOpenLinks(False);self.transcript.setOpenExternalLinks(False)
        self.transcript.anchorClicked.connect(self._message_action)
        self.transcript.setPlaceholderText("Envie uma mensagem para iniciar a conversa.")
        main.addWidget(self.transcript,1)
        self.preview=StreamPreview(self)
        main.addWidget(self.preview)
        human=QGroupBox("Sua mensagem")
        hl=QVBoxLayout(human);hl.setContentsMargins(8,8,8,8)
        target=QHBoxLayout()
        target.addWidget(label("Enviar para","fieldLabel"))
        self.recipient=QComboBox()
        self.recipient.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.recipient.setMinimumContentsLength(16)
        target.addWidget(self.recipient,1)
        hl.addLayout(target)
        hrow=QHBoxLayout()
        self.human_text=QLineEdit();self.human_text.setMaxLength(2000);self.human_text.setPlaceholderText("Digite sua primeira mensagem")
        self.human_text.returnPressed.connect(self.send_human)
        self.mic_button=QPushButton("Falar");self.mic_button.clicked.connect(self.toggle_mic)
        self.human_send=QPushButton("Enviar");self.human_send.setObjectName("primary");self.human_send.clicked.connect(self.send_human)
        self.human_skip=QPushButton("Limpar");self.human_skip.clicked.connect(self.skip_human)
        for w in (self.human_text,self.mic_button,self.human_send,self.human_skip):hrow.addWidget(w,1 if w==self.human_text else 0)
        hl.addLayout(hrow)
        self.attachments=AttachmentBar(self)
        hl.addWidget(self.attachments)
        opts=QHBoxLayout()
        self.auto_mic=QCheckBox("Microfone contínuo")
        self.auto_mic.setChecked(False)
        self.auto_mic.toggled.connect(self._auto_mic_changed)
        self.auto_send=QCheckBox("Enviar fala ao terminar");self.auto_send.setChecked(True)
        opts.addWidget(self.auto_mic);opts.addWidget(self.auto_send);opts.addStretch()
        hl.addLayout(opts)
        self.live=label("Escolha quem recebe sua mensagem. As respostas seguem para a próxima IA.","detail");hl.addWidget(self.live)
        main.addWidget(human)
        split.addWidget(sidebar);split.addWidget(right);split.setStretchFactor(0,0);split.setStretchFactor(1,1)
        split.setSizes([320,630]);outer.addWidget(split,1)
        self.status=label("Escolha o destinatário e envie uma mensagem.","live");outer.addWidget(self.status)
        buttons=QHBoxLayout()
        buttons.addWidget(label("Rodadas","fieldLabel"))
        self.rounds=QSpinBox();self.rounds.setRange(1,1000);self.rounds.setValue(2);buttons.addWidget(self.rounds)
        self.continuous=QCheckBox("Sem limite");self.continuous.toggled.connect(lambda _:self._controls());buttons.addWidget(self.continuous)
        buttons.addStretch()
        self.start_button=QPushButton("Iniciar");self.start_button.setObjectName("primary");self.start_button.clicked.connect(self.start_or_continue)
        self.pause_button=QPushButton("Pausar");self.pause_button.clicked.connect(self.pause)
        self.skip_audio=QPushButton("Pular áudio");self.skip_audio.clicked.connect(self.skip_speech)
        self.end_button=QPushButton("Encerrar");self.end_button.setObjectName("cancelAction");self.end_button.clicked.connect(self.end_link)
        self.close_button=QPushButton("Fechar");self.close_button.clicked.connect(self.reject)
        for b in (self.start_button,self.pause_button,self.skip_audio,self.end_button,self.close_button):buttons.addWidget(b)
        outer.addLayout(buttons)

    def _status(self,text):
        self.status.setText(text);self.status.setToolTip(text)

    @property
    def phase(self):
        if self.speech_job:return "speaking"
        if self.gen_job:return "generating"
        if self.ready:return "ready"
        return "idle"

    def _activity(self,state):
        # Os estados de cada IA são refletidos exclusivamente em seus mascotes;
        # o mascote padrão está oculto durante a ligação.
        self.input_state=state
        self._sync_visuals()

    def _sync_visuals(self):
        speaking=self.speaking_seat.uid if self.speech_job and self.speaking_seat else None
        thinking=self.current_turn[1].uid if self.gen_job and self.current_turn and not self.gen_job[1].is_set() else None
        ready=self.ready[0][1].uid if self.ready else None
        self.mascots.update(speaking,thinking,ready)
        if hasattr(self,"roster") and self.isVisible() and not self.isMinimized():
            self.roster.viewport().update()
        if self.stage is not None and self.stage.isVisible() and not self.stage.isMinimized():
            self.stage.view.viewport().update()

    def _toggle_stage(self,enabled):
        if enabled:
            if self.stage is None:
                self.stage=FloatingStage(self,self.roster.model(),self.mascots)
                self.stage.finished.connect(self._stage_closed)
            self.stage.show()
            self.stage.raise_()
        elif self.stage is not None:self.stage.hide()

    def _stage_closed(self,*_):
        self.float_button.blockSignals(True)
        self.float_button.setChecked(False)
        self.float_button.blockSignals(False)

    def _pipeline_changed(self,enabled):
        self.settings.setValue("group/overlap",enabled)
        if enabled and self.running:self._next()
        # If disabled during a speculative inference, don't interrupt a valid reply.

    def _auto_mic_changed(self,enabled):
        if enabled and self._is_human() and not self.mic_cancel and not self.review_cancel:self.start_mic()
        elif not enabled and self.mic_cancel:self.toggle_mic()

    def _message_html(self,message_id,record):
        who,text,color,group,seat,exchange=record
        links=" &nbsp; ".join(f'<a style="color:#9dd6e9;text-decoration:none" href="uni:{action}:{message_id}">[{title}]</a>'
                            for action,title in (("copy","Copiar"),("listen","Parar" if self.manual_read_id==message_id else "Ouvir"),("delete","Excluir"),("save","Salvar")))
        return ('<p style="color:'+color+';font-weight:600;margin:9px 0 1px">'+escape(who)+'</p>'
            '<p style="color:#e8effb;margin:0 0 4px">'+escape(text).replace("\n","<br>")+'</p>'
            '<p style="margin:0 0 10px">'+links+'</p>')

    def _append(self,who,text,color,message_id=None,seat=None,exchange=None):
        if message_id is None:return
        record=(who,text,color,self.run_state.group_session,seat,exchange)
        self.group_rows[message_id]=record
        self.transcript.append(self._message_html(message_id,record))
        b=self.transcript.verticalScrollBar();b.setValue(b.maximum())

    def _redraw_messages(self):
        b=self.transcript.verticalScrollBar();position=b.value()
        self.transcript.setHtml("".join(self._message_html(k,v) for k,v in self.group_rows.items()))
        b.setValue(min(position,b.maximum()))

    def _message_action(self,url):
        try:scheme,action,key=url.toString().split(":");key=int(key)
        except (ValueError,AttributeError):return
        if scheme!="uni" or key not in self.group_rows:return
        who,text,color,group,seat,exchange=self.group_rows[key]
        if action=="copy":
            QApplication.clipboard().setText(text);self.live.setText("Mensagem copiada.")
        elif action=="save":
            saved=save_response(self,text)
            if saved:self.live.setText("Arquivo salvo: "+saved.name)
        elif action=="delete":
            if QMessageBox.question(self,"Excluir mensagem","Excluir do histórico geral e, se for uma resposta, da sessão da IA que a gerou? As mensagens já encaminhadas não serão desfeitas.",
                        QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            try:self.store.delete_group_message(group,key,exchange)
            except Exception as exc:self.live.setText(str(exc)[:180]);return
            if self.manual_read_id==key:self.skip_speech()
            self.group_rows.pop(key,None);self._redraw_messages()
            self.live.setText("Mensagem excluída do histórico.")
        elif action=="listen":
            if self.manual_read_id==key:self.skip_speech();return
            if self.running or self.phase!="idle":
                self.live.setText("Pause a ligação para ouvir uma mensagem do histórico.");return
            if not speech_text(text):return
            self.manual_read_id=key;self.speaking_seat=seat
            profile=seat.voice if seat else getattr(self.owner,"voice_profile",None)
            self._submit("speech",lambda cancel,_p:self.owner.voice_output.speak(text,cancel,profile))
            self._redraw_messages();self._sync_visuals()

    def _refresh_metrics(self,*_):
        if not hasattr(self,"metrics"):return
        key=self.metrics_picker.currentData()
        if key==0:
            key=self.current_turn[1].uid if self.current_turn else next(reversed(self.metrics_by_uid),None)
        self.metrics.update_data(self.metrics_by_uid.get(key,{}))

    def _refresh_list(self,select=None):
        ix=self.roster.currentRow() if select is None else select
        self.roster.blockSignals(True);self.roster.clear()
        self.mascots.reconcile([s.uid for s in self.seats])
        for i,seat in enumerate(self.seats):
            voice=self.speakers.get(seat.voice.speaker,seat.voice.speaker)
            summary=seat.display+"\n"+Path(seat.model).stem+"\n"+("Voz: "+voice if seat.speak else "Sem voz")
            item=QListWidgetItem(summary);item.setData(UID_ROLE,seat.uid)
            item.setToolTip(summary)
            self.roster.addItem(item)
        if self.seats:self.roster.setCurrentRow(max(0,min(ix,len(self.seats)-1)))
        self.roster.blockSignals(False);self._refresh_recipients();self._controls();self._sync_visuals()
        old=self.metrics_picker.currentData();self.metrics_picker.blockSignals(True);self.metrics_picker.clear()
        self.metrics_picker.addItem("Métricas: IA ativa / última",0)
        for seat in self.seats:self.metrics_picker.addItem("Métricas: "+seat.display,seat.uid)
        self.metrics_picker.setCurrentIndex(max(0,self.metrics_picker.findData(old)));self.metrics_picker.blockSignals(False);self._refresh_metrics()

    def _roster_selected(self,index):
        if not self.run_state and hasattr(self,"recipient") and 0<=index<len(self.seats):
            target=self.recipient.findData(self.seats[index].uid)
            if target>=0:self.recipient.setCurrentIndex(target)
        self._controls()

    def _refresh_recipients(self,*,next_default=False):
        old=0 if next_default else self.recipient.currentData()
        self.recipient.blockSignals(True)
        self.recipient.clear()
        if self.run_state:self.recipient.addItem("Próxima IA da sequência",0)
        for seat in self.seats:self.recipient.addItem(seat.display,seat.uid)
        idx=self.recipient.findData(old)
        if idx<0 and self.run_state:idx=0
        if idx<0 and 0<=self.roster.currentRow()<len(self.seats):
            idx=self.recipient.findData(self.seats[self.roster.currentRow()].uid)
        self.recipient.setCurrentIndex(max(0,idx))
        self.recipient.blockSignals(False)

    def _is_human(self):
        return bool(self.seats and not self.detach and not self.closing and not self.aborted)

    def _controls(self):
        if not hasattr(self,"start_button"):
            return
        locked=self.run_state is not None
        active=self.phase!="idle"
        human=self._is_human()
        available=not active and not self.running and not self.closing
        editing=available and not locked
        selected=0<=self.roster.currentRow()<len(self.seats)
        self.add_button.setEnabled(editing)
        self.edit_button.setEnabled(available and selected)
        self.remove_button.setEnabled(editing and selected)
        self.up.setEnabled(editing and selected and self.roster.currentRow()>0)
        self.down.setEnabled(editing and selected and self.roster.currentRow()<len(self.seats)-1)
        self.rounds.setEnabled(available and not self.continuous.isChecked() and (not locked or self.run_state.remaining==0))
        self.continuous.setEnabled(available and (not locked or self.run_state.remaining==0))
        self.start_button.setText("Continuar" if locked else "Iniciar")
        self.start_button.setEnabled(available and bool(self.seats))
        self.pause_button.setEnabled(self.running and not self.closing)
        self.skip_audio.setEnabled(self.phase=="speaking" and not self.closing)
        self.end_button.setEnabled(locked and not self.detach and not self.closing)
        self.close_button.setEnabled(not self.closing)
        self.recipient.setEnabled(human)
        self.attachments.setEnabled(human)
        for w in (self.human_text,self.human_send,self.human_skip,self.mic_button):w.setEnabled(human)
        self.human_text.setPlaceholderText("Digite ou fale; as IAs continuam" if locked else "Digite ou fale sua primeira mensagem")
        self.mic_button.setText("Parar mic" if self.mic_cancel else "Falar")
        self.mic_button.setEnabled(human and self.review_cancel is None)

    def add_seat(self):
        if self.run_state is not None or self.running or self.phase!="idle":
            return
        s=self._default_seat(self.next_uid);self.next_uid+=1
        self.seats.append(s);self._save_seats();self._refresh_list(len(self.seats)-1)
        self.edit_seat()

    def edit_seat(self):
        ix=self.roster.currentRow()
        if self.running or self.phase!="idle" or not 0<=ix<len(self.seats):
            return
        dialog=SeatEditor(self,self.seats[ix],self.available,self.store.sessions(),self.speakers,self.style,session_locked=self.run_state is not None)
        dialog.setWindowFlags(EDITOR_WINDOW_FLAGS)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            try:
                s=dialog.value()
                if any(x.uid!=s.uid and x.name.casefold()==s.name.casefold() for x in self.seats):
                    raise ValueError("Use um nome distinto para cada participante.")
                if s.session and any(x.uid!=s.uid and x.session==s.session for x in self.seats):
                    raise ValueError("Cada participante precisa de uma conversa distinta.")
                self.backend.models.resolve(s.model)
                self.seats[ix]=s
                if self.run_state:
                    parts=list(self.run_state.participants);parts[ix]=s;self.run_state.participants=tuple(parts)
                    self.settings.setValue(f"sessionModels/{s.session}",s.model)
                self._save_seats();self._refresh_list(ix)
            except Exception as exc:self._status(str(exc)[:220])
        dialog.deleteLater()

    def remove_seat(self):
        ix=self.roster.currentRow()
        if self.run_state is None and not self.running and 0<=ix<len(self.seats):
            self.seats.pop(ix);self._save_seats();self._refresh_list(ix)

    def move_seat(self,delta):
        ix=self.roster.currentRow();other=ix+delta
        if self.run_state is None and 0<=ix<len(self.seats) and 0<=other<len(self.seats):
            self.seats[ix],self.seats[other]=self.seats[other],self.seats[ix]
            self._save_seats();self._refresh_list(other)

    def _quota(self):
        return None if self.continuous.isChecked() else self.rounds.value()*len(self.seats)

    def _new_run(self,text,uid):
        if not self.seats:raise ValueError("Adicione ao menos uma IA.")
        if not text.strip():raise ValueError("Digite ou fale a primeira mensagem.")
        start=next((i for i,s in enumerate(self.seats) if s.uid==uid),0)
        ids=[s.session for s in self.seats if s.session]
        if len(ids)!=len(set(ids)):raise ValueError("Cada participante precisa de uma conversa distinta.")
        if len({s.name.casefold() for s in self.seats})!=len(self.seats):
            raise ValueError("Os nomes precisam ser distintos.")
        for s in self.seats:self.backend.models.resolve(s.model)
        actual=[]
        for s in self.seats:
            session=s.session or self.store.create()
            if not s.session:self.store.rename(session,f"Ligação · {s.name} · {text[:30]}")
            self.changed_sessions.add(session)
            actual.append(replace(s,session=session))
            self.settings.setValue(f"sessionModels/{session}",s.model)
        group=self.store.create();self.store.rename(group,"Ligação · "+text[:60])
        self.first_group_id=self.store.add_message(group,"user",text)
        self.changed_sessions.add(group);self.seats=actual;self._save_seats()
        return GroupRun(tuple(actual),text,self._quota(),group,next_index=start)

    def start_or_continue(self):
        if self.running or self.phase!="idle" or self.closing or self.detach:return
        try:
            if not self.run_state:
                text=compose_message(self.human_text.text(),self.attachments.items)
                if not text:
                    self._status("Digite ou fale a primeira mensagem.");self.human_text.setFocus();return
                uid=self.recipient.currentData()
                self.run_state=self._new_run(text,uid)
                self._append("Você → "+self.run_state.participants[self.run_state.next_index].display,text,HUMAN_COLOR,self.first_group_id)
                self.human_text.clear();self.attachments.clear();self._refresh_recipients(next_default=True)
            if self.run_state.remaining==0:self.run_state.remaining=self._quota()
            self.running=True;self.detach=False;self.pause_reason="";self._next()
            if self.auto_mic.isChecked() and self.running and not self.mic_cancel and not self.review_cancel:self.start_mic()
        except Exception as exc:
            self.running=False;self._status(str(exc)[:220])
        self._refresh_list()

    def request_floor(self):
        if not self._is_human():return
        self.human_text.setFocus()
        self.live.setText("Escreva ou fale quando quiser. Nenhuma pausa é necessária.")

    def send_human(self):
        if not self._is_human():return
        try:text=compose_message(self.human_text.text(),self.attachments.items)
        except ValueError as exc:self.live.setText(str(exc));return
        if not text:return
        if not self.run_state:
            self.start_or_continue();return
        if len(self.pending_human)+len(self.run_state.human_inbox)>=8:
            self.live.setText("Aguarde as mensagens da fila serem respondidas.");return
        self.pending_human.append((self.recipient.currentData() or 0,text))
        self.human_text.clear();self.attachments.clear()
        # Uma contribuição humana substitui a entrada antecipada, sem cortar o áudio atual.
        if self.speech_job or self.gen_prefetch:self._discard_generation()
        self.live.setText("Sua mensagem entra após a fala atual." if self.phase!="idle" else "Sua mensagem foi enviada.")
        if not self.running and self.phase=="idle":self.start_or_continue()
        else:self._next()
        self._controls()

    def skip_human(self):
        self.human_text.clear();self.attachments.clear()
        self.pending_human.clear()
        self.live.setText("Rascunho e mensagens ainda não encaminhadas limpos.")
        self._next()

    def _flush_human(self):
        while self.pending_human:
            uid,text=self.pending_human[0]
            message_id=self.store.add_message(self.run_state.group_session,"user",text)
            self.run_state.accept_human(uid,text)
            self.pending_human.popleft()
            who=next((s.display for s in self.seats if s.uid==uid),"próxima IA")
            self._append("Você → "+who,text,HUMAN_COLOR,message_id)

    def toggle_mic(self):
        if self.mic_cancel:
            self.auto_mic.blockSignals(True);self.auto_mic.setChecked(False);self.auto_mic.blockSignals(False)
            self._stop_input();self.live.setText("Microfone desligado.");self._controls()
        else:self.start_mic()

    def start_mic(self):
        if not self._is_human() or self.mic_cancel or self.review_cancel:return
        if not hasattr(self.owner,"voice_input"):
            self.live.setText("Microfone indisponível. Digite sua mensagem.");return
        self.input_epoch+=1;tag=self.input_epoch
        event=self.mic_cancel=threading.Event()
        self.live.setText("Preparando microfone…");self._activity("listen");self._controls()
        def worker():
            try:self.owner.voice_input.run(event,lambda kind,value:self.results.put(("mic",tag,kind,value,event)))
            except Exception as exc:self.results.put(("mic",tag,"error",exc,event))
            finally:self.results.put(("mic",tag,"ended",None,event))
        threading.Thread(target=worker,daemon=True,name="uni-group-mic").start()

    def _stop_input(self):
        self.input_epoch+=1
        if self.mic_cancel:self.mic_cancel.set()
        if self.review_cancel:self.review_cancel.set()
        self.mic_cancel=self.review_cancel=None
        self._activity("idle")

    def _mic_result(self,tag,kind,value,event):
        if tag!=self.input_epoch or not self._is_human() or event.is_set():return
        if kind=="loading":self.live.setText(str(value))
        elif kind=="ready":self.live.setText("Ouvindo sua fala…")
        elif kind in ("speaking","partial"):
            self.live.setText(str(value or "")[-260:] or "Ouvindo…");self._activity("record")
        elif kind=="final":
            text,pcm=value
            self._stop_input()
            if not text.strip():
                self.live.setText("Não identifiquei palavras. Tente novamente.");self._controls();self._resume_mic();return
            if getattr(self.owner,"improve_transcript",False) and hasattr(self.owner,"transcript_review") and len(pcm)>=16000:
                tag=self.input_epoch;cancel=self.review_cancel=threading.Event()
                self.live.setText("Revisando sua fala…");self._activity("review")
                def review():
                    try:revised=self.owner.transcript_review.revise(pcm,cancel)
                    except Exception:revised=""
                    self.results.put(("review",tag,text,revised,cancel))
                threading.Thread(target=review,daemon=True,name="uni-group-review").start()
            else:self._accept_transcript(text)
        elif kind in ("error","ended"):
            self._stop_input();self.live.setText(str(value)[:180] if kind=="error" else "Microfone desligado.")
        self._controls()

    def _accept_transcript(self,text):
        if not self._is_human():return
        self.human_text.setText(" ".join(x for x in (self.human_text.text().strip(),text.strip()) if x)[:2000])
        self.live.setText("Sua fala foi transcrita.");self._activity("idle")
        if self.auto_send.isChecked():self.send_human()
        self._resume_mic()

    def _resume_mic(self):
        if self.auto_mic.isChecked() and self._is_human() and not self.mic_cancel and not self.review_cancel:
            self.start_mic()

    def _mute_changed(self,enabled):
        if enabled:self.skip_speech()

    def skip_speech(self):
        if self.speech_job:self.speech_job[1].set()

    def _discard_generation(self):
        self.preview.reset()
        self.ready=None
        if self.gen_job:self.gen_job[1].set()
        else:self.gen_prefetch=False
        self._sync_visuals()

    def _cancel_lanes(self):
        self._discard_generation()
        if self.speech_job:self.speech_job[1].set()

    def pause(self):
        self.running=False;self.pause_reason="Pausado. Você pode configurar participantes ou continuar."
        self._stop_input();self._cancel_lanes();self._next();self._controls()

    def end_link(self):
        self.running=False;self.detach=True;self._stop_input();self._cancel_lanes()
        self._next();self._controls()

    def _submit(self,lane,fn):
        self.ticket+=1;ticket=self.ticket
        event=threading.Event()
        job=(ticket,event)
        if lane=="gen":self.gen_job=job
        else:self.speech_job=job
        def worker():
            try:
                value=fn(event,lambda msg:self.results.put(("progress",ticket,msg,None,event)))
                self.results.put(("done",ticket,value,None,event))
            except Exception as exc:self.results.put(("done",ticket,None,exc,event))
        threading.Thread(target=worker,daemon=True,name="uni-group-"+lane).start()
        self._controls()

    def _start_generation(self,prefetch):
        index,seat,question=self.run_state.turn()
        # Nenhum contexto automático; somente a instrução que o usuário salvar.
        self.current_turn=index,seat,question
        self.gen_prefetch=prefetch
        self.gen_progress=""
        self.preview.reset()
        self.metrics_by_uid[seat.uid]={"model":seat.model,"stage":"Preparando"};self._refresh_metrics()
        instruction=base_instruction(self.settings)
        def generate(cancel,progress):
            return self.backend.reply(seat.model,[],question,cancel,(),(),progress,dialog_system="",
                                      base_instruction=instruction,telemetry=progress,on_text=lambda chunk:progress(("stream",chunk)))
        self._submit("gen",generate)

    def _publish_ready(self):
        self.preview.reset()
        turn,expressions,text,prefetched=self.ready
        self.ready=None;self.gen_prefetch=False
        index,seat,question=turn
        ids,message_id=self.store.record_group_turn(seat.session,self.run_state.group_session,question,text,
                                      seat.display+" · "+Path(seat.model).stem)
        self.changed_sessions.add(seat.session)
        # A participação humana é uma mensagem na fila, nunca uma barreira de rodada.
        self.run_state.accept(index,question,text)
        self._append(seat.display+" · "+Path(seat.model).stem,text,COLORS[index%len(COLORS)],message_id,seat,(seat.session,ids[1]))
        if self.running and seat.speak and not self.mute.isChecked() and speech_text(text):
            self.speaking_seat=seat
            self._submit("speech",lambda cancel,_p:self.owner.voice_output.speak(text,cancel,seat.voice))
            self._sync_visuals()
            self.mascots.express(seat.uid,expressions)
        elif expressions:
            self.mascots.express(seat.uid,expressions)

    def _show_status(self):
        if self.closing or self.detach:
            self._status("Encerrando grupo…");return
        if not self.running:
            if self.pause_reason:self._status(self.pause_reason)
            return
        parts=[]
        if self.speech_job and self.speaking_seat:
            parts.append(self.speaking_seat.display+" falando")
        if self.gen_job and self.current_turn and not self.gen_job[1].is_set():
            parts.append(self.current_turn[1].display+" pensando"+(" · "+self.gen_progress if self.gen_progress else "…"))
        if self.ready:
            parts.append(self.ready[0][1].display+" com resposta pronta")
        if self.pending_human:
            parts.append("Sua mensagem na fila")
        if parts:self._status("  |  ".join(parts))

    def _next(self):
        """Duas vias independentes, mas apenas UMA inferência e UMA voz por vez.
        A antecipação é limitada a uma resposta e só é publicada após a fala anterior.
        """
        try:
            if self.aborted or not self.run_state:return
            if self.closing or self.detach:
                if not self.gen_job and not self.speech_job:self._settled()
                else:self._show_status()
                return
            if not self.running:
                if not self.gen_job and not self.speech_job:self._flush_human()
                self._show_status();return

            if self.speech_job:
                if self.pending_human:
                    if self.gen_job or self.ready:self._discard_generation()
                elif self.pipeline.isChecked() and not self.gen_job and not self.ready and self.run_state.remaining!=0:
                    self._start_generation(True)
                self._show_status();return

            # Waiting for a cancellation acknowledgement avoids concurrent model loads.
            if self.gen_job:self._show_status();return

            # A normal reply started before the human input may finish its turn.
            # A speculative, unpublished reply is discarded if a human sent new text.
            if self.ready and self.pending_human and self.ready[3]:
                self._discard_generation()
            if self.ready:
                self._publish_ready()
                if self.speech_job:
                    self._next()
                    return
            self._flush_human()
            if self.run_state.remaining==0:
                self.running=False
                self.pause_reason=f"Rodada concluída · {self.run_state.total} respostas. Continue ou encerre."
                if self.run_state.human_inbox:self.pause_reason+=f" {len(self.run_state.human_inbox)} mensagem(ns) na fila."
                self._stop_input()
                self._show_status();return
            self._start_generation(False)
            self._show_status()
        except Exception as exc:
            self.running=False;self.pause_reason="Falha no turno: "+str(exc)[:190]
            self._discard_generation();self._stop_input();self._show_status()
        finally:
            self._sync_visuals();self._controls()

    def _poll(self):
        while True:
            try:kind,ticket,value,error,event=self.results.get_nowait()
            except queue.Empty:break
            if self.aborted:continue
            if kind=="mic":
                self._mic_result(ticket,value,error,event);continue
            if kind=="review":
                if ticket==self.input_epoch and not event.is_set() and self._is_human():
                    self.review_cancel=None;self._accept_transcript(reviewed_or_original(value,error))
                self._controls();continue
            if self.gen_job and ticket==self.gen_job[0]:
                if kind=="progress":
                    if isinstance(value,tuple) and len(value)==2 and value[0]=="stream":
                        if self.current_turn and not event.is_set() and self.running:self.preview.feed(value[1],self.current_turn[1].display)
                    elif isinstance(value,dict) and self.current_turn:
                        uid=self.current_turn[1].uid
                        self.metrics_by_uid[uid]=dict(value,history_count=0,memory_count=0,related_count=0);self._refresh_metrics()
                    elif not event.is_set():self.gen_progress=str(value)[:110];self._show_status()
                    continue
                turn=self.current_turn;prefetch=self.gen_prefetch
                self.gen_job=None;self.current_turn=None;self.gen_prefetch=False;self.gen_progress=""
                if not event.is_set() and self.running and not self.closing and not self.detach:
                    try:
                        if error:raise error
                        expressions,text=extract_expressions(value or "")
                        if not text.strip():raise AppError("O modelo retornou texto vazio. Continue para tentar novamente.")
                        self.ready=(turn,expressions,text,prefetch)
                        self.gen_prefetch=prefetch
                        if self.speech_job:self.preview.complete(turn[1].display,text)
                    except Exception as exc:
                        self.preview.reset()
                        self.running=False;self.pause_reason="Falhou: "+str(exc)[:190];self._stop_input()
                else:self.preview.reset()
                self._next()
            elif self.speech_job and ticket==self.speech_job[0] and kind=="done":
                self.speech_job=None;self.speaking_seat=None
                if self.manual_read_id is not None:
                    self.manual_read_id=None;self._redraw_messages();self._controls()
                if error and not event.is_set() and not self.closing and not self.detach:
                    self.running=False
                    self.pause_reason="Falha na voz. Configure a voz ou silencie as IAs e continue: "+str(error)[:100]
                    self._discard_generation();self._stop_input()
                self._next()
        self._sync_visuals()

    def _settled(self):
        if self.gen_job or self.speech_job:return
        if self.run_state:
            try:self._flush_human()
            except Exception as exc:
                self.closing=False;self.detach=False;self.running=False
                self._status("Não foi possível salvar a fila: "+str(exc)[:120]);self._controls();return
        self._stop_input();self.current_turn=None;self.speaking_seat=None;self.ready=None
        if self.detach or self.closing:
            self.run_state=None;self.detach=False;self._status("Ligação encerrada. Histórico do grupo e das sessões salvo.")
        self._refresh_list()
        if self.closing:
            if self.stage is not None:self.stage.hide()
            self.timer.stop();super().done(QDialog.DialogCode.Rejected)

    def abort(self):
        self.aborted=True;self.running=False
        self._cancel_lanes();self._stop_input();self.timer.stop()
        if self.stage is not None:self.stage.hide()

    def reject(self):
        if self.closing:return
        self.closing=True;self.running=False;self._stop_input();self._cancel_lanes()
        if self.run_state:self._next()
        else:self._settled()
        self._controls()

    def closeEvent(self,event):
        event.ignore();self.reject()
