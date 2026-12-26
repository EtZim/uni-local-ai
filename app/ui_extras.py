"""Componentes compartilhados pelos chats, sem acesso automático ao disco."""
from pathlib import Path
from PySide6.QtCore import Qt, QSaveFile, QIODevice
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,
    QFileDialog,QMessageBox,QInputDialog,QProgressBar,QDialog,QPlainTextEdit)
from arquivos import read_attachment, compose_message, file_candidates
from diagnostico import context_line, details_text
from aparencia import extract_expressions

class StreamPreview(QWidget):
    """Visualização temporária, não escrita no histórico nem enviada à voz."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.raw="";self.rendered=""
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3)
        self.caption=QLabel();self.caption.setTextFormat(Qt.TextFormat.PlainText);self.caption.setObjectName("fieldLabel")
        self.editor=QPlainTextEdit();self.editor.setReadOnly(True)
        self.editor.setPlaceholderText("Aguardando texto do modelo…")
        self.editor.setMinimumHeight(66);self.editor.setMaximumHeight(118)
        layout.addWidget(self.caption);layout.addWidget(self.editor)
        self.hide()
    def reset(self):
        self.raw="";self.rendered="";self.editor.clear();self.hide()
    def feed(self,chunk,name="IA"):
        if chunk is None:self.reset();return
        if not isinstance(chunk,str) or not chunk:return
        self.raw+=chunk
        # Não piscar comandos de expressão incompletos a cada token.
        raw=self.raw
        start=raw.rfind("[[")
        if start>=0 and "]]" not in raw[start:]:
            tail=raw[start+2:].lstrip().casefold()
            if any(key.startswith(tail) or tail.startswith(key) for key in ("uni","/uni","expressão","expressao","expression","emotion","emoção","emocao")):
                raw=raw[:start]
        _,text=extract_expressions(raw)
        if not text:return
        self.caption.setText(name+" · Gerando resposta")
        scroll=self.editor.verticalScrollBar()
        end=scroll.value()>=scroll.maximum()-2
        pos=scroll.value()
        if text.startswith(self.rendered):
            cursor=QTextCursor(self.editor.document());cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(text[len(self.rendered):])
        elif text!=self.rendered:self.editor.setPlainText(text)
        self.rendered=text
        self.show()
        scroll.setValue(scroll.maximum() if end else min(pos,scroll.maximum()))
    def complete(self,name,text):
        if text:
            self.raw=text;self.rendered=text;self.editor.setPlainText(text);self.show()
            self.caption.setText(name+" · Resposta pronta, aguardando a fala anterior")
            self.editor.verticalScrollBar().setValue(self.editor.verticalScrollBar().maximum())

class AttachmentBar(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.items=[]
        row=QHBoxLayout(self);row.setContentsMargins(0,0,0,0);row.setSpacing(6)
        self.add=QPushButton("Anexar arquivo");self.add.clicked.connect(self.choose)
        self.caption=QLabel("Nenhum anexo");self.caption.setMinimumWidth(40)
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.clear_button=QPushButton("Remover");self.clear_button.clicked.connect(self.clear)
        row.addWidget(self.add);row.addWidget(self.caption,1);row.addWidget(self.clear_button)
        self.refresh()
    def refresh(self):
        names=", ".join(a.name for a in self.items)
        self.caption.setText((names[:48]+("…" if len(names)>48 else "")) if names else "Nenhum anexo")
        self.caption.setToolTip(names+"\n"+str(sum(len(a.text) for a in self.items))+" caracteres" if names else "")
        self.clear_button.setVisible(bool(self.items))
    def set_items(self,items):
        compose_message("",items)
        self.items=list(items);self.refresh()
    def clear(self):
        self.set_items([])
    def choose(self):
        files,_=QFileDialog.getOpenFileNames(self,"Escolha arquivos de texto", "",
            "Documentos e código (*.txt *.md *.csv *.json *.docx *.pdf *.py *.js *.html *.css *.xml *.gml *.log);;Todos os arquivos (*)")
        if not files:return
        try:self.set_items(self.items+[read_attachment(p) for p in files])
        except Exception as exc:QMessageBox.warning(self,"Anexo não carregado",str(exc)[:300])

class MetricsPanel(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.data={};self.dialog=None
        box=QVBoxLayout(self);box.setContentsMargins(0,0,0,0);box.setSpacing(3)
        row=QHBoxLayout();self.context=QLabel();self.context.setWordWrap(True)
        self.context.setObjectName("detail");row.addWidget(self.context,1)
        self.button=QPushButton("Contexto / métricas");self.button.setObjectName("messageAction")
        self.button.clicked.connect(self.show_details);row.addWidget(self.button)
        box.addLayout(row)
        self.bar=QProgressBar();self.bar.setTextVisible(False);self.bar.setFixedHeight(5)
        self.bar.setStyleSheet("QProgressBar{background:#26384d;border:0;border-radius:2px} QProgressBar::chunk{background:#78e4dc;border-radius:2px}")
        box.addWidget(self.bar)
        self.status=QLabel();self.status.setObjectName("detail");self.status.setWordWrap(True);box.addWidget(self.status)
        self.update_data({})
    def update_data(self,data):
        self.data=dict(data);self.context.setText(context_line(data))
        cap=data.get("context") or 1;p=data.get("prompt_tokens");g=data.get("generated_tokens")
        self.bar.setRange(0,cap);self.bar.setValue(min(cap,int(p+(g or 0))) if p is not None else 0)
        parts=[data.get("stage","Aguardando uma mensagem")]
        if isinstance(data.get("elapsed"),(int,float)):parts.append(f'{data["elapsed"]:.1f} s')
        if isinstance(data.get("tokens_per_second"),(int,float)):parts.append(f'{data["tokens_per_second"]:.2f} t/s')
        self.status.setText(" · ".join(parts))
        if self.dialog is not None:self.details.setText(details_text(data))
    def show_details(self):
        if self.dialog is None:
            self.dialog=QDialog(self.window());self.dialog.setWindowTitle("Informações do modelo")
            self.dialog.setMinimumWidth(370)
            layout=QVBoxLayout(self.dialog);self.details=QLabel()
            self.details.setTextFormat(Qt.TextFormat.PlainText);self.details.setWordWrap(True)
            self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(self.details)
            close=QPushButton("Fechar");close.clicked.connect(self.dialog.close);layout.addWidget(close)
        self.details.setText(details_text(self.data));self.dialog.show();self.dialog.raise_();self.dialog.activateWindow()

def save_response(parent,text):
    candidates=file_candidates(text)
    selected=candidates[0]
    if len(candidates)>1:
        names=[c[0] for c in candidates]
        choice,ok=QInputDialog.getItem(parent,"Salvar arquivo","Conteúdo para salvar:",names,1,False)
        if not ok:return None
        selected=candidates[names.index(choice)]
    _,name,content=selected
    path,_=QFileDialog.getSaveFileName(parent,"Salvar arquivo",name,"Todos os arquivos (*)")
    if not path:return None
    file=QSaveFile(path)
    try:
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):raise OSError(file.errorString())
        raw=content.encode("utf-8")
        if file.write(raw)!=len(raw) or not file.commit():raise OSError(file.errorString())
    except Exception as exc:
        file.cancelWriting();QMessageBox.warning(parent,"Não foi possível salvar",str(exc));return None
    return Path(path)
