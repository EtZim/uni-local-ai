"""Uni, interface local de conversa com partículas flutuantes."""

from pathlib import Path
import queue
import sqlite3
import re
import sys
import threading
import time

from PySide6.QtCore import QPoint, QRectF, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QColor, QCursor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from audio_local import (EchoReference, TranscriptReview, VoiceInput, VoiceOutput,
                         VOICE_LIMITS, VOICE_SAMPLE, voice_profile, voice_choices, voice_defaults,
                         DEFAULT_PAUSE, PAUSE_CHOICES, KOKORO, speech_text, reviewed_or_original)
from memorias import MemoryStore
from modelos import cache_directory, ollama_directories, ollama_directory, scan_ollama
from servicos import AppError
from aparencia import extract_expressions
from particulas import Swarm
from brilho import SIDE, paint_swarm
from local_ai import EngineError, packaged_model
from interligacao import LinkedDialog
from arquivos import compose_message
from ui_extras import AttachmentBar, MetricsPanel, StreamPreview, save_response
from preferencias import base_instruction, save_base_instruction
from versao import VERSION, AUTHOR, AUTHOR_PROJECT, AUTHOR_WEBSITE, COPYRIGHT, PROJECT_LICENSE

AVATAR_FLAGS = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
CHAT_FLAGS = (Qt.WindowType.Window | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint |
              Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowCloseButtonHint)
DIALOG_FLAGS = (Qt.WindowType.Dialog | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint |
                Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowCloseButtonHint)
ACCENTS = {
    "idle": "#69e6ef",
    "record": "#ff8ea5",
    "listen": "#8df4d5",
    "review": "#f5ce87",
    "think": "#bba3ff",
    "speak": "#79f0c0",
}
STYLE = """
QWidget { color: #e8effb; font-family: 'Segoe UI'; font-size: 13px; }
QWidget#conversationWindow { background: #101726; }
QWidget#surface { background: #101726; border: 1px solid #2c4058; border-radius: 22px; }
QWidget#controls { background: #172234; border: 1px solid #26364c; border-radius: 13px; }
QLabel#title { font-size: 25px; color: #f3f7ff; font-weight: 700; }
QLabel#detail { color: #a8b9d1; }
QLabel#dialogTitle { color: #f3f7ff; font-size: 20px; font-weight: 700; }
QLabel#fieldLabel { color: #b7c8e1; font-weight: 600; }
QLabel#status { color: #a8c3d6; }
QDialog { background: #101726; }
QPlainTextEdit { background: #0b131f; border: 1px solid #30455f; border-radius: 8px; color: #e8effb; padding: 8px; selection-background-color: #31516c; }
QPlainTextEdit:focus { border-color: #73dae0; }
QListWidget { background: #0b121e; border: 1px solid #26364c; border-radius: 9px; }
QListWidget::item { padding: 9px; }
QListWidget::item:selected { background: #263f59; }
QLabel#live { background: #152839; color: #c5f2ec; padding: 7px 10px; border-radius: 9px; }
QMenu { background: #172334; color: #e8effb; border: 1px solid #344962; }
QMenu::item:selected { background: #263f59; }
QWidget#chatBody { background: #0b131f; border-radius: 13px; }
QScrollArea { background: #0b131f; border: 1px solid #26364c; border-radius: 13px; }
QLabel#answer, QLabel#question { padding: 9px 12px; border-radius: 11px; }
QLabel#answer { background: #18263a; color: #e8effb; }
QLabel#question { background: #224259; color: #f0f8ff; }
QPushButton, QComboBox, QLineEdit {
    background: #1b2940; border: 1px solid #30455f; border-radius: 8px;
    color: #e8effb; min-height: 32px; padding: 0 9px;
}
QPushButton:hover, QComboBox:hover { background: #29405a; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border: 1px solid #73dae0; }
QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled { color: #8396af; }
QLineEdit#composer { background: #121e2f; padding: 0 12px; }
QPushButton#primary { background: #78e4dc; border-color: #78e4dc; color: #092732; font-weight: 700; padding: 0 18px; }
QPushButton#primary:hover { background: #a1f2ec; }
QPushButton#primary:disabled { background: #263d4f; border-color: #355569; color: #9cb9c9; }
QPushButton#quiet { background: transparent; }
QPushButton#quiet:hover { background: #263a51; }
QPushButton#messageAction {
    background: transparent; color: #abbfd5; border: 1px solid #34465c;
    border-radius: 6px; font-size: 11px; min-height: 22px; padding: 0 9px;
}
QPushButton#messageAction:hover { background: #263a51; color: #f3f7ff; }
QSlider::groove:horizontal { height: 5px; background: #34455c; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #78e4dc; border-radius: 2px; }
QSlider::handle:horizontal { width: 15px; margin: -5px 0; border-radius: 7px; background: #d0f4ef; }

QPushButton#cancelAction { color: #ffb6bd; background: #352432; border-color: #754356; font-weight: 600; }
QPushButton#cancelAction:hover, QPushButton#cancelAction:focus { background: #532d3c; border-color: #ec97aa; }
QPushButton#deleteAction { color: #e3acb6; background: transparent; border: 1px solid #5c3e50;
    font-size: 11px; min-height: 22px; padding: 0 9px; border-radius: 6px; }
QPushButton#deleteAction:hover, QPushButton#deleteAction:focus { background: #412b3a; color: #ffccdb; }
QPushButton#danger { color: #200916; background: #f59aa8; border-color: #f59aa8; font-weight: 700; }
QPushButton#danger:hover { background: #ffc6cb; }
QCheckBox { spacing: 9px; padding: 2px 0; }
QPushButton#closeApp { background: transparent; color: #c7d5e7; }
QPushButton#closeApp:hover { background: #412b3a; border-color: #705064; color: #ffccdb; }
QPushButton#mic { background: #131e2e; padding: 0; }
QPushButton#mic:checked { background: #192c37; border-color: #48616d; }
QPushButton#mic:hover { background: #26394c; }
QComboBox::drop-down { border: 0; width: 19px; }
QComboBox::down-arrow { image: none; }
QComboBox QAbstractItemView { background: #1b2940; selection-background-color: #31516c; color: #f2f6ff; }
QComboBox QLineEdit { border: 0; }
QScrollBar:vertical { background: #0b131f; width: 8px; margin: 4px 0; }
QScrollBar::handle:vertical { background: #435a73; border-radius: 4px; min-height: 22px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""


def foreground(dialog):
    if isinstance(dialog, QMessageBox):
        dialog.setOption(QMessageBox.Option.DontUseNativeDialog)
    dialog.setWindowModality(Qt.WindowModality.WindowModal)
    dialog.setWindowFlags(DIALOG_FLAGS)
    QTimer.singleShot(0, dialog.raise_)
    QTimer.singleShot(0, dialog.activateWindow)
    return dialog.exec()


def select_path(parent, title, folder, directory=False):
    chooser = QFileDialog(parent)
    chooser.setOption(QFileDialog.Option.DontUseNativeDialog)
    chooser.setWindowTitle(title)
    chooser.setDirectory(str(folder))
    chooser.setFileMode(QFileDialog.FileMode.Directory if directory else QFileDialog.FileMode.ExistingFile)
    if directory:
        chooser.setOption(QFileDialog.Option.ShowDirsOnly)
    else:
        chooser.setNameFilters(["Modelo GGUF (*.gguf)", "Todos os arquivos (*)"])
    if foreground(chooser) == QDialog.DialogCode.Accepted:
        files = chooser.selectedFiles()
        return files[0] if files else ""
    return ""


def confirm(parent, title, message):
    choices = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
    question = QMessageBox(QMessageBox.Icon.Question, title, message, choices, parent)
    question.button(QMessageBox.StandardButton.Yes).setText("Apagar")
    question.button(QMessageBox.StandardButton.Cancel).setText("Cancelar")
    question.setDefaultButton(QMessageBox.StandardButton.Cancel)
    foreground(question)
    return question.clickedButton() is question.button(QMessageBox.StandardButton.Yes)


class DragHeader(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.chat = window
        self.offset = None
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip("Arraste a barra para mover a conversa")

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.chat.follow_avatar = False
        self.offset = event.globalPosition().toPoint() - self.chat.frameGeometry().topLeft()
        handle = self.chat.windowHandle()
        if handle is not None and handle.startSystemMove():
            self.offset = None
        event.accept()

    def mouseMoveEvent(self, event):
        if self.offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.chat.move(event.globalPosition().toPoint() - self.offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.offset = None
        super().mouseReleaseEvent(event)


class Avatar(QWidget):
    tapped = Signal()
    dragged = Signal()
    exit_requested = Signal()

    def __init__(self):
        super().__init__(None, AVATAR_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Uni")
        self.setAccessibleName("Partículas flutuantes do Uni")
        self.setToolTip("Clique para abrir a conversa. Arraste para mover. Botão direito para abrir o menu.")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFixedSize(SIDE, SIDE)
        self.state = "idle"
        self.audio = EchoReference()
        self.swarm = Swarm(time.monotonic())
        self.press_position = None
        self.drag_offset = QPoint()
        self.moved = False
        self.frame_cost = .002
        self.animation = QTimer(self)
        self.animation.setTimerType(Qt.TimerType.PreciseTimer)
        self.animation.timeout.connect(self.update)
        self.animation.start(33)

    def reset_pulse(self):
        # A envoltória decai naturalmente, inclusive quando uma fala é interrompida.
        self.update()

    def paintEvent(self, _event):
        now = time.monotonic()
        level = self.audio.voice_level(now) if self.state=="speak" else 0.
        mic = self.audio.input_level(now) if self.state=="record" else 0.
        self.swarm.advance(now,self.state,level,mic)
        painter = QPainter(self)
        try:
            # A área central quase transparente também aceita cliques entre as estrelas.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0,0,0,1))
            painter.drawEllipse(QRectF(25,25,SIDE-50,SIDE-50))
            paint_swarm(painter,self.swarm)
        finally:
            painter.end()
        # Reduzir apenas a taxa de atualização quando a máquina estiver ocupada.
        self.frame_cost = .94*self.frame_cost+.06*(time.monotonic()-now)
        active = self.swarm.age<1.6 or self.state in ("speak","record")
        interval = 66 if self.state=="calibrate" else (23 if active else 33)
        if self.frame_cost>.009:
            interval = max(interval,min(65,round(3200*self.frame_cost)))
        if abs(interval-self.animation.interval())>=4:
            self.animation.setInterval(interval)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.press_position = event.globalPosition().toPoint()
            self.drag_offset = self.press_position - self.pos()
            self.moved = False

    def mouseMoveEvent(self, event):
        if self.press_position is None:
            return
        cursor = event.globalPosition().toPoint()
        if (cursor - self.press_position).manhattanLength() >= QApplication.startDragDistance():
            self.moved = True
        if self.moved:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            screen = QApplication.screenAt(cursor) or QApplication.primaryScreen()
            area = screen.availableGeometry()
            target = cursor - self.drag_offset
            x = min(max(target.x(), area.left()), area.right() - self.width() + 1)
            y = min(max(target.y(), area.top()), area.bottom() - self.height() + 1)
            self.move(x, y)
            self.dragged.emit()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.press_position is not None and not self.moved:
                self.tapped.emit()
            self.press_position = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction("Abrir conversa", self.tapped.emit)
        menu.addSeparator()
        menu.addAction("Sair do Uni", self.exit_requested.emit)
        menu.exec(event.globalPos())

    def closeEvent(self, event):
        self.exit_requested.emit()
        event.accept()


def label(text, name=None):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        widget.setObjectName(name)
    return widget


class ModelPicker(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#aebedd"), 1.5))
        x, y = self.width() - 13, self.height() // 2
        painter.drawLine(x - 4, y - 2, x, y + 2)
        painter.drawLine(x, y + 2, x + 4, y - 2)


class MicrophoneButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("mic")
        self.setCheckable(True)
        self.setFixedSize(42, 42)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = "#84d7ca" if self.isChecked() else "#a9b9cf"
        color = QColor(ink if self.isEnabled() else "#62738b")
        p.setPen(QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(18, 10, 6, 13), 3, 3)
        p.drawArc(QRectF(15, 13, 12, 14), 180 * 16, 180 * 16)
        p.drawLine(21, 27, 21, 31)
        p.drawLine(18, 31, 24, 31)
        if not self.isChecked():
            p.drawLine(12, 30, 29, 13)


class OllamaImportDialog(QDialog):
    def __init__(self, parent, remembered):
        super().__init__(parent)
        self.setWindowTitle("Modelos baixados no Ollama")
        self.resize(540, 375)
        self.setStyleSheet(STYLE)
        self.folder = ollama_directory()
        self.selected_model = None
        self.found = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(label("Modelos do Ollama", "dialogTitle"))
        layout.addWidget(label("Pasta do cache", "fieldLabel"))
        path_row = QHBoxLayout()
        self.path = ModelPicker()
        self.path.setEditable(True)
        self.path.setAccessibleName("Pasta do cache do Ollama")
        places = [remembered] if remembered else []
        places.extend(str(folder) for folder in ollama_directories())
        self.path.addItems(list(dict.fromkeys(places)))
        self.path.setCurrentText(remembered or str(self.folder))
        self.path.activated.connect(self.reload)
        self.path.lineEdit().returnPressed.connect(self.reload)
        path_row.addWidget(self.path, 1)
        browse = QPushButton("Escolher pasta")
        browse.clicked.connect(self.pick_folder)
        path_row.addWidget(browse)
        layout.addLayout(path_row)

        self.models = QListWidget()
        self.models.setAccessibleName("Modelos encontrados no cache")
        self.models.currentRowChanged.connect(self.update_copy)
        self.models.itemDoubleClicked.connect(self.use_selection)
        layout.addWidget(self.models, 1)
        self.help = label("", "status")
        self.help.setWordWrap(True)
        layout.addWidget(self.help)
        footer = QHBoxLayout()
        show = QPushButton("Abrir pasta")
        show.setObjectName("quiet")
        show.clicked.connect(self.open_folder)
        footer.addWidget(show)
        footer.addStretch()
        close = QPushButton("Voltar")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        self.copy = QPushButton("Copiar para Modelos-IA")
        self.copy.setObjectName("primary")
        self.copy.clicked.connect(self.use_selection)
        footer.addWidget(self.copy)
        layout.addLayout(footer)
        self.reload()

    def pick_folder(self):
        folder = select_path(self, "Pasta de modelos do Ollama", self.folder, directory=True)
        if folder:
            self.path.setCurrentText(folder)
            self.reload()

    def reload(self, _value=None):
        text = self.path.currentText().strip()
        self.folder = cache_directory(text) if text else ollama_directory()
        self.path.setCurrentText(str(self.folder))
        self.path.setToolTip(str(self.folder))
        self.found = scan_ollama(self.folder)
        self.models.clear()
        first = -1
        for index, model in enumerate(self.found):
            item = QListWidgetItem(f"{model.label}   ·   {model.kind}")
            if model.source:
                item.setToolTip(str(model.source))
                if first == -1:
                    first = index
            else:
                item.setForeground(QColor("#9caec4"))
            self.models.addItem(item)
        self.models.setCurrentRow(first)
        if first >= 0:
            status = "Selecione um GGUF. A cópia fica na pasta Modelos-IA do Uni."
        elif self.found:
            status = "O cache tem modelos, mas nenhum GGUF importável nesta pasta."
        else:
            status = "Nenhum modelo encontrado aqui. Se o Ollama usa outro disco, escolha a pasta que contém blobs e manifests."
        self.help.setText(status)
        self.update_copy()

    def open_folder(self):
        if not self.folder.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))):
            self.help.setText(f"Pasta do cache: {self.folder}")

    def update_copy(self, _index=None):
        row = self.models.currentRow()
        self.copy.setEnabled(0 <= row < len(self.found) and self.found[row].source is not None)

    def use_selection(self, _item=None):
        row = self.models.currentRow()
        if 0 <= row < len(self.found) and self.found[row].source:
            self.selected_model = self.found[row]
            self.accept()


class NotesDialog(QDialog):
    def __init__(self, parent, store, session):
        super().__init__(parent)
        self.store, self.session = store, session
        self.setWindowTitle("Memórias do Uni")
        self.setStyleSheet(STYLE)
        self.resize(415, 325)
        layout = QVBoxLayout(self)
        self.scope = QComboBox()
        self.scope.addItem("Desta conversa", session)
        self.scope.addItem("De todas as conversas", None)
        self.scope.currentIndexChanged.connect(self.reload)
        layout.addWidget(self.scope)
        self.items = QListWidget()
        self.items.setAccessibleName("Memórias salvas")
        layout.addWidget(self.items)
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("O que o Uni deve lembrar?")
        self.entry.setMaxLength(450)
        self.entry.returnPressed.connect(self.add)
        layout.addWidget(self.entry)
        buttons = QHBoxLayout()
        save = QPushButton("Guardar")
        save.clicked.connect(self.add)
        remove = QPushButton("Apagar selecionada")
        remove.clicked.connect(self.remove)
        close = QPushButton("Fechar")
        close.clicked.connect(self.accept)
        for button in (save, remove, close):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.reload()

    def reload(self, _index=None):
        self.items.clear()
        for note in self.store.notes(self.scope.currentData()):
            item = QListWidgetItem(note["text"])
            item.setData(Qt.ItemDataRole.UserRole, note["id"])
            item.setToolTip(note["text"])
            self.items.addItem(item)

    def add(self):
        text = self.entry.text().strip()
        if text:
            self.store.add_note(self.scope.currentData(), text)
            self.entry.clear()
            self.reload()

    def remove(self):
        item = self.items.currentItem()
        if item is not None and confirm(self, "Apagar memória", "Apagar a memória selecionada?"):
            self.store.delete_note(item.data(Qt.ItemDataRole.UserRole))
            self.reload()


def load_profile(settings, speaker):
    default = voice_defaults(speaker)
    values = {}
    for key in VOICE_LIMITS:
        value = getattr(default,key)
        if speaker == "faber":
            value = settings.value("voice/"+key, value)
        values[key] = settings.value("voice15/"+speaker+"/"+key, value)
    return voice_profile(speaker, **values)


def store_profile(settings, profile):
    settings.setValue("voice15/selected", profile.speaker)
    for key in VOICE_LIMITS:
        settings.setValue("voice15/"+profile.speaker+"/"+key, getattr(profile,key))
    settings.sync()


class VoiceSettingsDialog(QDialog):
    def __init__(self, parent, profile):
        super().__init__(parent)
        self.setWindowTitle("Vozes e ajustes")
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(444)
        self.sliders, self.values, self.formatters = {}, {}, {}
        self.drafts = {profile.speaker: profile}
        self.selected = profile.speaker
        self.install_cancel = threading.Event()
        self.installer = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll_install)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,16,20,18)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.addWidget(label("Escolha a voz", "dialogTitle"))
        heading.addStretch()
        heading.addWidget(label("Português do Brasil", "detail"))
        layout.addLayout(heading)
        self.voices = ModelPicker()
        self.voices.setAccessibleName("Voz em português do Brasil")
        for key, title in parent.speakers.items():
            self.voices.addItem(title,key)
        self.voices.setCurrentIndex(self.voices.findData(self.selected))
        layout.addWidget(self.voices)
        self.note = label("", "status")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.download = QPushButton("Baixar as três vozes Kokoro (132 MB)")
        self.download.clicked.connect(self.install)
        layout.addWidget(self.download)
        layout.addSpacing(3)
        layout.addWidget(label("Frase de teste", "fieldLabel"))
        self.sample = QLineEdit()
        self.sample.setAccessibleName("Escreva uma frase para comparar as vozes")
        self.sample.setMaxLength(220)
        self.sample.setClearButtonEnabled(True)
        self.sample.setPlaceholderText(VOICE_SAMPLE)
        layout.addWidget(self.sample)
        preview_row = QHBoxLayout()
        self.preview = QPushButton("Ouvir amostra")
        self.preview.setObjectName("primary")
        self.preview.setDefault(True)
        self.preview.clicked.connect(self.test_voice)
        preview_row.addWidget(self.preview, 1)
        reset = QPushButton("Restaurar ajustes")
        reset.clicked.connect(self.restore_defaults)
        preview_row.addWidget(reset,1)
        layout.addLayout(preview_row)
        layout.addSpacing(5)
        definitions = (
            ("speed", "Velocidade", lambda v: f"{v}%"),
            ("pitch", "Tom", lambda v: f"{v / 10:+.1f} semitons".replace(".", ",")),
            ("timbre", "Timbre", lambda v: "Encorpado" if v < -5 else
             "Claro" if v > 5 else "Equilibrado"),
            ("volume", "Volume", lambda v: f"{v}%"),
        )
        for key, title, formatter in definitions:
            heading = QHBoxLayout()
            heading.addWidget(label(title, "fieldLabel"))
            heading.addStretch()
            value = label("", "detail")
            heading.addWidget(value)
            layout.addLayout(heading)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(title)
            slider.setRange(*VOICE_LIMITS[key])
            slider.setSingleStep(1)
            slider.setValue(getattr(profile, key))
            slider.valueChanged.connect(lambda _v, k=key: self.refresh_value(k))
            self.sliders[key], self.values[key], self.formatters[key] = slider, value, formatter
            self.refresh_value(key)
            layout.addWidget(slider)

        layout.addSpacing(5)
        actions = QHBoxLayout()
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.save = QPushButton("Usar esta voz")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(self.save)
        layout.addLayout(actions)
        self.voices.currentIndexChanged.connect(self.select_voice)
        self.finished.connect(lambda _: self.install_cancel.set())
        self.describe()

    def describe(self):
        neural = self.selected in KOKORO
        missing = neural and not self.parent().voice_output.has_kokoro()
        self.download.setVisible(missing)
        self.save.setEnabled(not missing)
        if missing:
            self.note.setText("A amostra já está disponível. Para ler outras frases, baixe o pacote.")
        elif neural:
            self.note.setText("Voz local. A geração de frases novas pode levar alguns segundos.")
        elif self.selected == "faber":
            self.note.setText("Voz original do Uni. Os ajustes são salvos por voz.")
        else:
            self.note.setText("Voz instalada no Windows. Funciona sem conexão.")
        QTimer.singleShot(0, self.adjustSize)

    def stop_preview(self):
        parent = self.parent()
        if parent.reading_button is self.preview:
            parent.cancel_turn()
            parent.set_status(parent.ready_message())

    def apply_profile(self, profile):
        for key, slider in self.sliders.items():
            slider.setValue(getattr(profile,key))

    def select_voice(self, _index):
        self.stop_preview()
        self.drafts[self.selected] = self.current_profile()
        self.selected = self.voices.currentData()
        profile = self.drafts.get(self.selected) or load_profile(self.parent().settings,self.selected)
        self.apply_profile(profile)
        self.describe()

    def install(self):
        if self.installer is not None:
            return
        self.stop_preview()
        self.download.setEnabled(False)
        self.preview.setEnabled(False)
        self.voices.setEnabled(False)
        self.note.setText("Baixando e verificando o pacote. Pode levar alguns minutos.")
        output = self.parent().voice_output
        result = self.installer = queue.SimpleQueue()
        cancel = self.install_cancel
        def work():
            try:
                output.install_kokoro(cancel)
                result.put("")
            except Exception as error:
                result.put(str(error)[:180])
        threading.Thread(target=work, daemon=True).start()
        self.timer.start(180)

    def poll_install(self):
        try:
            error = self.installer.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        self.installer = None
        self.download.setEnabled(True)
        self.preview.setEnabled(True)
        self.voices.setEnabled(True)
        self.describe()
        if error:
            self.note.setText("Não foi possível baixar as vozes. Verifique a conexão.")
            self.note.setToolTip(error)

    def refresh_value(self, key):
        self.values[key].setText(self.formatters[key](self.sliders[key].value()))

    def current_profile(self):
        return voice_profile(self.selected, **{k:s.value() for k,s in self.sliders.items()})

    def restore_defaults(self):
        self.stop_preview()
        self.apply_profile(voice_defaults(self.selected))
        self.describe()

    def test_voice(self):
        parent = self.parent()
        if parent.state == "think" or parent.user_speaking or parent.voice_drafts:
            self.note.setText("Aguarde a resposta ou termine de falar.")
            return
        text = self.sample.text().strip() or VOICE_SAMPLE
        profile = self.current_profile()
        if self.selected in KOKORO and not parent.voice_output.has_kokoro():
            if not parent.voice_output.sample(text,profile):
                self.note.setText("Para testar seu texto ou ajustes, baixe as vozes Kokoro.")
                return
        if not speech_text(text):
            self.note.setText("Digite uma frase com palavras para testar a voz.")
            return
        self.describe()
        parent.read_message(text, self.preview, profile, normal_label="Ouvir amostra", demo=True)


class DeleteMessageDialog(QDialog):
    """Confirma o alcance da exclusão antes de alterar o histórico."""
    def __init__(self, parent, message):
        super().__init__(parent)
        self.setWindowTitle("Excluir mensagem")
        self.setStyleSheet(STYLE)
        self.setFixedWidth(396)
        view = QVBoxLayout(self)
        view.setContentsMargins(20,18,20,18)
        view.setSpacing(12)
        title = "Excluir sua mensagem?" if message["role"] == "user" else "Excluir esta resposta?"
        view.addWidget(label(title,"dialogTitle"))
        text = " ".join(message["text"].split())
        quote = label(text if len(text)<=126 else text[:125]+"…", "live")
        quote.setWordWrap(True)
        view.addWidget(quote)
        detail = label("A exclusão do histórico é permanente.", "detail")
        detail.setWordWrap(True)
        view.addWidget(detail)
        self.answer = self.note = None
        if message["answer_id"] is not None:
            self.answer = QCheckBox("Excluir também a resposta da IA")
            view.addWidget(self.answer)
        if message["note_id"] is not None:
            scope = "global" if message["note_scope"] is None else "desta conversa"
            self.note = QCheckBox(f"Excluir também a memória {scope}")
            view.addWidget(self.note)
        if re.match(r"(?i)(?:(?:uni|nimbo)[, ]+)?(?:lembre|memorize|guarde)\b",text) and self.note is None:
            hint = label("Memórias salvas separadamente continuam em Memórias do Uni.", "detail")
            hint.setWordWrap(True)
            view.addWidget(hint)
        buttons = QHBoxLayout()
        back = QPushButton("Cancelar")
        back.clicked.connect(self.reject)
        back.setDefault(True)
        back.setFocus()
        remove = QPushButton("Excluir")
        remove.setObjectName("danger")
        remove.setAutoDefault(False)
        remove.clicked.connect(self.accept)
        buttons.addWidget(back)
        buttons.addWidget(remove)
        view.addLayout(buttons)


class PerformanceDialog(QDialog):
    """Configuração e resultados locais de desempenho do modelo selecionado."""
    def __init__(self, parent, performance, model):
        super().__init__(parent)
        self.setWindowTitle("Desempenho do Uni")
        self.setStyleSheet(STYLE)
        self.setFixedWidth(448)
        self.testing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18,17,18,17)
        layout.setSpacing(10)
        layout.addWidget(label("Desempenho", "dialogTitle"))
        hardware = label(f"{performance.physical} núcleos físicos · {performance.logical} threads lógicas", "detail")
        hardware.setWordWrap(True)
        layout.addWidget(hardware)
        name = label(model.name,"live")
        name.setWordWrap(True)
        layout.addWidget(name)
        layout.addWidget(label("Modo de processamento","fieldLabel"))
        self.mode = QComboBox()
        for title,key in (("Automático (recomendado)","auto"),("Somente CPU","cpu"),
                          ("Priorizar GPU (Vulkan)","gpu"),("Híbrido (CPU + GPU)","hybrid")):
            self.mode.addItem(title,key)
        self.mode.setCurrentIndex(max(0,self.mode.findData(performance.mode)))
        layout.addWidget(self.mode)
        layout.addWidget(label("Threads da CPU","fieldLabel"))
        self.threads = QComboBox()
        self.threads.addItem("Automático — padrão ou perfil calibrado",0)
        for n in range(1,performance.logical+1):
            self.threads.addItem(f"{n} de {performance.logical} threads"+(" · máximo" if n==performance.logical else ""),n)
        self.threads.setCurrentIndex(max(0,self.threads.findData(performance.manual)))
        layout.addWidget(self.threads)
        self.outcome = label("", "detail")
        self.outcome.setWordWrap(True)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(142)
        scroll.setMaximumHeight(208)
        content = QWidget()
        details = QVBoxLayout(content)
        details.setContentsMargins(8,8,8,8)
        details.addWidget(self.outcome)
        details.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)
        def update():
            report = performance.report(model)
            if report:
                self.outcome.setText(performance.details(model, self.mode.currentData(), self.threads.currentData()))
            else:
                self.outcome.setText("Calibração opcional. Você pode conversar imediatamente sem testar. "
                                     "No modo automático, o Uni usa a CPU até haver uma medição salva. "
                                     "Se escolher GPU ou híbrido, usa uma estimativa sem medir velocidade. "
                                     "Calibrar agora compara os perfis disponíveis e pode demorar alguns minutos.")
        self.mode.currentIndexChanged.connect(update)
        self.threads.currentIndexChanged.connect(update)
        update()
        test = QPushButton("Calibrar agora (opcional)")
        test.setToolTip("Comparar a CPU e as GPUs AMD, NVIDIA e Intel compatíveis com Vulkan, sem usar a conversa")
        test.clicked.connect(self.run_test)
        layout.addWidget(test)
        buttons = QHBoxLayout()
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        apply = QPushButton("Aplicar")
        apply.setObjectName("primary")
        apply.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(apply)
        layout.addLayout(buttons)

    def run_test(self):
        # A medição salva os resultados. O modo escolhido é preservado;
        # em automático a melhor configuração medida é aplicada.
        self.testing = True
        self.accept()


class CalibrationDialog(QDialog):
    stop_requested = Signal()

    def __init__(self,parent,name):
        super().__init__(parent,DIALOG_FLAGS)
        self.setWindowTitle("Uni · Calibração de desempenho")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setStyleSheet(STYLE + """
            QLabel#calibrationStage { color:#ffe5ad; font-size:16px; font-weight:600;
                background:#30281d; border:1px solid #8b673c; border-radius:9px; padding:12px; }
            QProgressBar { background:#18263a; border:1px solid #30455f; border-radius:5px;
                height:10px; text-align:center; }
            QProgressBar::chunk { background:#ffb447; border-radius:4px; }
        """)
        self.resize(560,510)
        self.setMinimumSize(360,395)
        self.active=True
        self.stopping=False
        self.started=time.monotonic()
        self.attempts=0
        outer=QVBoxLayout(self);outer.setContentsMargins(18,18,18,18);outer.setSpacing(10)
        outer.addWidget(label("Calibrando desempenho","dialogTitle"))
        model=label(Path(name).name,"live");model.setWordWrap(True);outer.addWidget(model)
        note=label("Teste separado da conversa. Mede perfis de CPU e GPU, sem usar suas mensagens.","detail")
        note.setWordWrap(True);outer.addWidget(note)
        self.stage=label("Preparando o teste…","calibrationStage")
        self.stage.setWordWrap(True);outer.addWidget(self.stage)
        self.bar=QProgressBar();self.bar.setRange(0,0);self.bar.setTextVisible(False);outer.addWidget(self.bar)
        self.elapsed=label("Tempo decorrido: 0 s · Tentativas iniciadas: 0","detail")
        outer.addWidget(self.elapsed)
        outer.addWidget(label("Medições e resultados","fieldLabel"))
        self.log=QPlainTextEdit();self.log.setReadOnly(True);outer.addWidget(self.log,1)
        buttons=QHBoxLayout()
        self.stop=QPushButton("Cancelar calibração");self.stop.setObjectName("cancelAction")
        self.stop.clicked.connect(self.request_stop)
        self.close_button=QPushButton("Voltar à conversa");self.close_button.setObjectName("primary")
        self.close_button.setEnabled(False);self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.stop);buttons.addStretch();buttons.addWidget(self.close_button);outer.addLayout(buttons)
        self.clock=QTimer(self);self.clock.timeout.connect(self.tick);self.clock.start(500)

    def tick(self):
        seconds=int(time.monotonic()-self.started)
        self.elapsed.setText(f"Tempo decorrido: {seconds//60} min {seconds%60:02d} s · Tentativas iniciadas: {self.attempts}")

    def progress(self,message):
        self.log.appendPlainText(str(message))
        if str(message).startswith("Testando "):self.attempts+=1
        if not self.stopping:self.stage.setText(str(message))
        self.tick()

    def request_stop(self):
        if self.active and not self.stopping:
            self.stopping=True
            self.stop.setEnabled(False)
            self.stage.setText("Cancelando… aguardando o motor encerrar com segurança.")
            self.stop_requested.emit()

    def finish(self,title,details=""):
        self.active=False;self.clock.stop();self.tick()
        self.stage.setText(title)
        self.bar.setRange(0,1);self.bar.setValue(1 if title.startswith("Calibração concluída") else 0)
        if details:self.log.appendPlainText("\n"+details)
        self.stop.hide();self.close_button.setEnabled(True)
        self.close_button.setFocus()

    def reject(self):
        if self.active:self.request_stop()
        else:super().reject()

    def closeEvent(self,event):
        if self.active:
            self.request_stop();event.ignore()
        else:super().closeEvent(event)


class AboutDialog(QDialog):
    """Créditos da interface, sem alterar a identidade do modelo de linguagem."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Uni · Sobre")
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(350)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18,18,18,18)
        outer.addWidget(label(f"Uni · {VERSION}", "dialogTitle"))
        purpose = label("Interface de inteligência artificial local. Modelos, motor e vozes são componentes independentes.", "detail")
        purpose.setWordWrap(True)
        outer.addWidget(purpose)
        outer.addWidget(label("Criador do Uni", "fieldLabel"))
        author = label(AUTHOR, "live")
        author.setWordWrap(True)
        outer.addWidget(author)
        credit = label(f"Criador também do {AUTHOR_PROJECT}", "detail")
        credit.setWordWrap(True)
        outer.addWidget(credit)
        self.site_button = QPushButton("vida7pilares.com")
        self.site_button.setToolTip(AUTHOR_WEBSITE)
        self.site_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(AUTHOR_WEBSITE)))
        outer.addWidget(self.site_button)
        notice = label(f"{COPYRIGHT}\nCódigo do Uni sob licença {PROJECT_LICENSE}. Dependências e modelos possuem suas próprias licenças.", "detail")
        notice.setWordWrap(True)
        outer.addWidget(notice)
        close = QPushButton("Fechar")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        outer.addWidget(close)


class BehaviorSettingsDialog(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Uni · Configurações")
        self.setStyleSheet(STYLE)
        self.resize(500, 340)
        self.setMinimumSize(370, 270)
        outer=QVBoxLayout(self)
        outer.addWidget(label("Base inicial dos modelos", "dialogTitle"))
        detail=label("Instruções de comportamento usadas em todas as conversas, inclusive nas interligadas. Deixe em branco para não enviar nenhuma instrução.", "detail")
        detail.setWordWrap(True)
        outer.addWidget(detail)
        self.editor=QPlainTextEdit()
        self.editor.setAccessibleName("Base inicial dos modelos")
        self.editor.setPlaceholderText("Exemplo: Responda em português. Seu nome é Uni.")
        self.editor.setPlainText(base_instruction(settings))
        outer.addWidget(self.editor, 1)
        note=label("O modelo pode usar emoticons espontaneamente. Nenhum nome ou comando de expressão é adicionado automaticamente.", "detail")
        note.setWordWrap(True)
        outer.addWidget(note)
        buttons=QHBoxLayout()
        about=QPushButton("Sobre o Uni")
        about.clicked.connect(lambda: foreground(AboutDialog(self)))
        clear=QPushButton("Limpar");clear.clicked.connect(self.editor.clear)
        cancel=QPushButton("Cancelar");cancel.clicked.connect(self.reject)
        save=QPushButton("Salvar");save.setObjectName("primary");save.clicked.connect(self.accept)
        buttons.addWidget(about);buttons.addWidget(clear);buttons.addStretch();buttons.addWidget(cancel);buttons.addWidget(save)
        outer.addLayout(buttons)


class Conversation(QWidget):
    def __init__(self, avatar):
        super().__init__(None, CHAT_FLAGS)
        self.setWindowTitle(f"Uni · Conversa · {VERSION}")
        self.setObjectName("conversationWindow")
        self.setFixedSize(468, min(660, self.screen().availableGeometry().height()-48) if self.screen() else 660)
        self.setStyleSheet(STYLE)

        self.avatar = avatar
        self.follow_avatar = True
        self.backend = packaged_model()
        self.voice_input = VoiceInput(avatar.audio)
        self.voice_output = VoiceOutput(avatar.audio)
        self.transcript_review = TranscriptReview()
        self.results = queue.SimpleQueue()
        self.settings = QSettings("Uni", "Desktop")
        self.backend.configure(self.settings.value("perf17/mode", "auto", type=str),
                               self.settings.value("perf17/threads", 0, type=int))
        self.benchmarking = False
        self.calibration_dialog = None
        self.linked_dialog = None
        self.shutting_down = False
        self.appearance_model = None
        self.store = MemoryStore()
        self.session = None
        self.state = "idle"
        self.refreshing = False
        self.importing_model = False
        self.capture_mode = "off"
        self.capture_id = 0
        self.capture_cancel = None
        self.message_rows = {}
        self.pending_id = self.speech_id = self.visual_id = None
        self.drop_utterance = False
        self.keep_scroll = None
        self.turn_id = 0
        self.turn_cancel = None
        self.user_speaking = False
        self.voice_sequence = 0
        self.voice_drafts = {}
        self.review_error = ""
        self.engine_error = None
        self.review_cancel = threading.Event()
        self.speakers = voice_choices()
        speaker = self.settings.value("voice15/selected", "faber", type=str)
        if speaker not in self.speakers or (speaker in KOKORO and not self.voice_output.has_kokoro()):
            speaker = "faber"
        self.voice_profile = load_profile(self.settings, speaker)
        pause = self.settings.value("voice15/pause", DEFAULT_PAUSE, type=int)
        self.voice_input.pause_ms = pause if pause in PAUSE_CHOICES else DEFAULT_PAUSE
        self.reading_button = None
        self.reading_label = "Ouvir"
        self.improve_transcript = self.settings.value("improveTranscript", True, type=bool)
        self.build_ui()
        rows = self.store.sessions()
        if rows:
            selected = self.settings.value("sessionId", rows[0]["id"], type=int)
            self.open_session(selected if any(row["id"] == selected for row in rows) else rows[0]["id"])
        else:
            self.open_session(self.store.create())
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.handle_results)
        self.poll.start(45)
        self.refresh_models()

    def build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        surface = QWidget()
        surface.setObjectName("surface")
        outer.addWidget(surface)

        layout = QVBoxLayout(surface)
        layout.setContentsMargins(17, 14, 17, 16)
        layout.setSpacing(10)
        self.drag_header = DragHeader(self)
        header = QHBoxLayout(self.drag_header)
        header.setContentsMargins(0, 0, 0, 0)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(label("Uni", "title"))
        titles.addWidget(label("Conversa local", "detail"))
        header.addLayout(titles, 1)
        self.settings_button = QPushButton("Configurações")
        self.settings_button.setToolTip("Editar as instruções iniciais dos modelos")
        self.settings_button.clicked.connect(self.behavior_options)
        header.addWidget(self.settings_button)
        self.close_button = QPushButton("Sair")
        self.close_button.setObjectName("closeApp")
        self.close_button.setToolTip("Sair do Uni e encerrar o motor local")
        self.close_button.clicked.connect(QApplication.instance().quit)
        header.addWidget(self.close_button)
        layout.addWidget(self.drag_header)

        controls = QWidget()
        controls.setObjectName("controls")
        configuration = QVBoxLayout(controls)
        configuration.setContentsMargins(10, 9, 10, 9)
        configuration.setSpacing(7)
        layout.addWidget(controls)

        model_row = QHBoxLayout()
        model_caption = label("Modelo", "fieldLabel")
        model_caption.setFixedWidth(58)
        model_row.addWidget(model_caption)
        self.models = ModelPicker()
        self.models.setAccessibleName("Modelo GGUF local")
        self.models.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.models.setMinimumContentsLength(10)
        self.models.setPlaceholderText("Selecione um modelo")
        self.models.currentIndexChanged.connect(self.model_changed)
        model_row.addWidget(self.models, 1)
        self.refresh_button = QPushButton("Atualizar")
        self.refresh_button.clicked.connect(self.refresh_models)
        model_row.addWidget(self.refresh_button)
        self.model_tools = QPushButton("Modelos")
        self.model_tools.setToolTip("Abrir a pasta ou importar modelos GGUF")
        self.model_tools.clicked.connect(self.model_options)
        model_row.addWidget(self.model_tools)
        configuration.addLayout(model_row)

        sessions_row = QHBoxLayout()
        conversation_caption = label("Conversa", "fieldLabel")
        conversation_caption.setFixedWidth(58)
        sessions_row.addWidget(conversation_caption)
        self.sessions = ModelPicker()
        self.sessions.setAccessibleName("Sessões salvas")
        self.sessions.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.sessions.setMinimumContentsLength(12)
        self.sessions.currentIndexChanged.connect(self.session_changed)
        sessions_row.addWidget(self.sessions, 1)
        self.new_button = QPushButton("Nova")
        self.new_button.clicked.connect(self.new_session)
        sessions_row.addWidget(self.new_button)
        self.session_button = QPushButton("⋯")
        self.session_button.setFixedWidth(39)
        self.session_button.setAccessibleName("Opções da conversa")
        self.session_button.setToolTip("Memórias, nome e exclusão da conversa")
        self.session_button.clicked.connect(self.session_options)
        sessions_row.addWidget(self.session_button)
        configuration.addLayout(sessions_row)

        performance_row = QHBoxLayout()
        self.performance_label = label("Ajuste automático", "detail")
        self.performance_label.setWordWrap(True)
        self.performance_label.setMinimumWidth(100)
        performance_row.addWidget(self.performance_label,1)
        self.performance_button = QPushButton("Desempenho")
        self.performance_button.setToolTip("Configurar CPU, GPU e testar a velocidade do modelo")
        self.performance_button.clicked.connect(self.performance_options)
        performance_row.addWidget(self.performance_button)
        self.linked_button = QPushButton("Interligar")
        self.linked_button.setToolTip("Conectar duas conversas e escolher um modelo para cada IA")
        self.linked_button.clicked.connect(self.open_linked)
        performance_row.addWidget(self.linked_button)
        configuration.addLayout(performance_row)

        self.chat = QScrollArea()
        self.chat.setWidgetResizable(True)
        self.chat.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("chatBody")
        self.messages = QVBoxLayout(body)
        self.messages.setContentsMargins(10, 10, 10, 10)
        self.messages.setSpacing(8)
        self.messages.addStretch()
        self.chat.setWidget(body)
        self.chat.verticalScrollBar().rangeChanged.connect(
            lambda _minimum, maximum: self.chat.verticalScrollBar().setValue(
                maximum if self.keep_scroll is None else self.keep_scroll)
        )
        layout.addWidget(self.chat, 1)
        self.preview=StreamPreview(self)
        layout.addWidget(self.preview)
        self.metrics=MetricsPanel(self)
        layout.addWidget(self.metrics)
        self.live = label("Sua fala aparece aqui", "live")
        self.live.setWordWrap(True)
        self.live.setMinimumHeight(34)
        self.live.setAccessibleName("Transcrição ao vivo")
        layout.addWidget(self.live)

        self.attachments=AttachmentBar(self)
        layout.addWidget(self.attachments)
        composer = QHBoxLayout()
        composer.setSpacing(8)
        self.mic_button = MicrophoneButton()
        self.mic_button.clicked.connect(self.toggle_microphone)
        composer.addWidget(self.mic_button)
        self.entry = QLineEdit()
        self.entry.setObjectName("composer")
        self.entry.setPlaceholderText("Digite uma mensagem")
        self.entry.setMaxLength(2000)
        self.entry.setMinimumHeight(42)
        self.entry.returnPressed.connect(self.send_text)
        composer.addWidget(self.entry, 1)
        self.stop_button = QPushButton("Cancelar envio")
        self.stop_button.setObjectName("cancelAction")
        self.stop_button.setMinimumHeight(42)
        self.stop_button.clicked.connect(self.stop_action)
        self.stop_button.hide()
        self.stop_shortcut = QShortcut(QKeySequence("Esc"),self)
        self.stop_shortcut.activated.connect(self.stop_action)
        self.stop_shortcut.setEnabled(False)
        composer.addWidget(self.stop_button)
        self.send_button = QPushButton("Enviar")
        self.send_button.setObjectName("primary")
        self.send_button.setMinimumHeight(42)
        self.send_button.clicked.connect(self.send_text)
        composer.addWidget(self.send_button)
        layout.addLayout(composer)

        footer = QHBoxLayout()
        self.status = label("", "status")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(32)
        footer.addWidget(self.status, 1)
        self.engine_details = QPushButton("Detalhes")
        self.engine_details.setObjectName("quiet")
        self.engine_details.setToolTip("Ver a mensagem do motor local")
        self.engine_details.clicked.connect(self.show_engine_error)
        self.engine_details.hide()
        footer.addWidget(self.engine_details)
        ready_voice = self.voice_profile.speaker.startswith("win:") or (
            self.voice_output.has_kokoro() if self.voice_profile.speaker in KOKORO else self.voice_output.has_piper())
        self.voice_button = QPushButton("Voz ligada" if ready_voice else "Voz desligada")
        self.voice_button.setObjectName("quiet")
        self.voice_button.setCheckable(True)
        self.voice_button.setChecked(ready_voice)
        self.voice_button.toggled.connect(self.toggle_voice)
        footer.addWidget(self.voice_button)
        self.audio_button = QPushButton("Áudio")
        self.audio_button.setObjectName("quiet")
        self.audio_button.clicked.connect(self.audio_options)
        footer.addWidget(self.audio_button)
        layout.addLayout(footer)

    def add_message(self, text, kind, actions=True, message_id=None):
        bubble = label(text, kind)
        bubble.setWordWrap(True)
        bubble.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        metrics = self.fontMetrics()
        text_width = max((metrics.horizontalAdvance(line) for line in text.splitlines()), default=0)
        width = max(210 if actions else 78, min(340, text_width + 27))
        bubble.setFixedWidth(width)
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        panel = QWidget()
        panel.setFixedWidth(width)
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        column.addWidget(bubble)
        if actions:
            buttons = QHBoxLayout()
            buttons.setContentsMargins(0, 0, 0, 0)
            buttons.setSpacing(5)
            copy_button = QPushButton("Copiar")
            copy_button.setObjectName("messageAction")
            copy_button.setToolTip("Copiar o texto completo")
            copy_button.clicked.connect(lambda _=False: self.copy_message(text, copy_button))
            speak_button = QPushButton("Ouvir")
            speak_button.setObjectName("messageAction")
            speak_button.setToolTip("Ler esta mensagem em voz alta")
            speak_button.clicked.connect(lambda _=False: self.read_message(text, speak_button, react=(kind == "answer")))
            speak_button.setProperty("messageId",message_id)
            remove_button = QPushButton("Excluir")
            remove_button.setObjectName("deleteAction")
            remove_button.setToolTip("Excluir esta mensagem do histórico")
            remove_button.setAccessibleName("Excluir pergunta" if kind=="question" else "Excluir resposta")
            remove_button.clicked.connect(lambda _=False,key=message_id: self.request_delete(key))
            save_button=QPushButton("Salvar")
            save_button.setObjectName("messageAction")
            save_button.clicked.connect(lambda _=False:self.save_text_file(text))
            width = max(width,sum(b.sizeHint().width() for b in (copy_button,speak_button,remove_button,save_button))+22)
            bubble.setFixedWidth(width)
            panel.setFixedWidth(width)
            if kind == "question":
                buttons.addStretch()
            buttons.addWidget(copy_button)
            buttons.addWidget(speak_button)
            buttons.addWidget(remove_button)
            buttons.addWidget(save_button)
            if kind != "question":
                buttons.addStretch()
            column.addLayout(buttons)
        if kind == "question":
            line.addStretch()
        line.addWidget(panel)
        if kind != "question":
            line.addStretch()
        self.messages.insertWidget(self.messages.count() - 1, row)
        if message_id is not None:
            self.message_rows[message_id] = row

    def save_text_file(self,text):
        saved=save_response(self,text)
        if saved:self.set_status("Arquivo salvo: "+saved.name)

    def welcome_if_empty(self):
        if not self.message_rows and self.welcome is None:
            self.add_message("Escolha um modelo em Modelos. Depois, fale pelo microfone ou digite.",
                             "answer", actions=False)
            self.welcome = self.messages.itemAt(0).widget()

    def remove_saved(self, message_id, **options):
        try:
            removed = self.store.delete_message(self.session, message_id, **options)
        except (sqlite3.Error, ValueError):
            self.set_status("Não consegui excluir. Confira a conversa e tente novamente.")
            return False
        if not removed:
            self.set_status("A mensagem já não está nesta conversa.")
            return False
        if self.speech_id in removed:
            self.cancel_turn()
        if self.visual_id in removed:
            self.avatar.swarm.clear_expression()
            self.visual_id = None
        # Remover só as linhas correspondentes. Não reiniciar o microfone,
        # o campo de digitação ou o restante da conversa.
        scroll = self.chat.verticalScrollBar()
        current = scroll.value()
        if current < scroll.maximum():
            above = sum(self.message_rows[i].height()+self.messages.spacing()
                        for i in removed if i in self.message_rows and
                        self.message_rows[i].geometry().bottom() < current)
            self.keep_scroll = max(0,current-above)
            QTimer.singleShot(0, self.restore_scroll)
        for key in removed:
            row = self.message_rows.pop(key, None)
            if row is not None:
                self.messages.removeWidget(row)
                row.hide()
                row.deleteLater()
        self.welcome_if_empty()
        self.sync_sessions()
        return True

    def restore_scroll(self):
        if self.keep_scroll is not None:
            self.chat.verticalScrollBar().setValue(self.keep_scroll)
            self.keep_scroll = None

    def request_delete(self, message_id):
        session = self.session
        message = self.store.message(session,message_id)
        if message is None:
            return
        if self.state == "think" and self.pending_id == message_id:
            self.undo_send()
            return
        dialog = DeleteMessageDialog(self,message)
        accepted = foreground(dialog) == QDialog.DialogCode.Accepted
        answer = message["answer_id"] if dialog.answer and dialog.answer.isChecked() else None
        note = message["note_id"] if dialog.note and dialog.note.isChecked() else None
        dialog.deleteLater()
        if not accepted or session != self.session:
            return
        if not self.remove_saved(message_id,answer_id=answer,note_id=note):
            return
        # Uma pergunta em andamento já pode ter recebido o trecho excluído.
        # Refazer apenas essa geração com o contexto atualizado e sem duplicá-la.
        if self.state == "think" and self.pending_id is not None:
            pending = self.store.message(session,self.pending_id)
            self.cancel_turn()
            if pending:
                self.generate_answer(pending["id"],pending["text"])
                return
        self.set_status("Mensagem e resposta excluídas." if answer is not None
                        else "Mensagem excluída.")

    def undo_send(self):
        if self.state != "think" or self.pending_id is None:
            return
        key = self.pending_id
        message = self.store.message(self.session,key)
        self.cancel_turn()
        if message is None or not self.remove_saved(key):
            self.update_controls()
            return
        if not self.entry.text().strip() and len(message["text"])<=self.entry.maxLength():
            self.entry.setText(message["text"])
            self.entry.setFocus()
            self.entry.selectAll()
            self.set_status("Envio cancelado. Edite o texto para reenviar.")
        elif self.entry.text().strip():
            self.set_status("Envio cancelado. Seu rascunho foi mantido.")
        else:
            self.set_status("Envio cancelado. A transcrição saiu do histórico.")

    def stop_action(self):
        if self.user_speaking or self.voice_drafts:
            # Manter a escuta. O fim da frase atual e respostas tardias do
            # revisor não podem criar outra mensagem após o descarte.
            self.drop_utterance = self.user_speaking
            self.user_speaking = False
            self.review_cancel.set()
            self.review_cancel = threading.Event()
            self.voice_drafts.clear()
            self.review_error = ""
            self.live.setText("Sua fala aparece aqui")
            self.set_status("Fala descartada. Aguarde uma pausa para falar de novo.")
        elif self.benchmarking:
            if self.calibration_dialog:self.calibration_dialog.request_stop()
        elif self.state == "think":
            self.undo_send()
        elif self.state == "speak":
            self.cancel_turn()
            self.set_status(self.ready_message())

    def copy_message(self, text, button):
        QApplication.clipboard().setText(text)
        button.setText("Copiado")
        timer = button.findChild(QTimer, "copyFeedback")
        if timer is None:
            timer = QTimer(button)
            timer.setObjectName("copyFeedback")
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: button.setText("Copiar"))
        timer.start(1300)

    def read_message(self, text, button=None, profile=None, normal_label="Ouvir", react=False, demo=False):
        if self.state == "speak" and button is not None and self.reading_button is button:
            self.cancel_turn()
            self.set_status(self.ready_message())
            return
        # Não cancelar uma resposta ainda em geração ou uma fala do usuário.
        if self.state in ("think","calibrate") or self.user_speaking or self.voice_drafts:
            self.set_status("Aguarde a resposta ou termine de falar para ouvir uma mensagem.")
            return
        self.cancel_turn()
        source_id = button.property("messageId") if button is not None else None
        expressions = extract_expressions(text)[0] if react else ()
        if expressions:
            self.visual_id = source_id
        if not speech_text(text):
            self.set_status(self.ready_message())
            if expressions:
                self.avatar.swarm.express(expressions, time.monotonic())
            return
        self.turn_cancel = threading.Event()
        self.reading_button = button
        self.speech_id = source_id
        self.reading_label = normal_label
        if button is not None:
            button.setText("Parar")
        self.play_reply(text, profile, demo=demo)
        if expressions:
            self.avatar.swarm.express(expressions, time.monotonic())

    def anchor(self):
        if not self.follow_avatar:
            return
        screen = QApplication.screenAt(self.avatar.geometry().center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        avatar = self.avatar.geometry()
        left = avatar.left() - self.width() + 7
        if left < area.left() + 8:
            left = avatar.right() - 7
        left = min(max(left, area.left() + 8), max(area.left(), area.right() - self.width() - 7))
        top = min(max(avatar.bottom() - self.height() + 1, area.top() + 8),
                  max(area.top(), area.bottom() - self.height() - 7))
        self.move(left, top)

    def toggle(self):
        # O mascote restaura a janela ativa do Uni, inclusive se estiver minimizada.
        target = self.calibration_dialog or self.linked_dialog or self
        if target is self and self.follow_avatar:
            self.anchor()
            self.follow_avatar = False
        if target.isMinimized():
            target.showNormal()
        elif not target.isVisible():
            target.show()
        target.raise_()
        target.activateWindow()
        if target is self:
            self.entry.setFocus()

    def behavior_options(self):
        dialog = BehaviorSettingsDialog(self, self.settings)
        if foreground(dialog) == QDialog.DialogCode.Accepted:
            save_base_instruction(self.settings, dialog.editor.toPlainText())
            if self.state == "idle":
                self.set_status("Base inicial salva." if base_instruction(self.settings) else "Base inicial desativada.")
        dialog.deleteLater()

    def background(self, action, function, *args, tag=None, **kwargs):
        def run():
            try:
                self.results.put((action, tag, function(*args, **kwargs), None))
            except Exception as error:
                self.results.put((action, tag, None, error))

        threading.Thread(target=run, daemon=True, name=f"nimbo-{action}").start()

    def set_status(self, text):
        self.status.setText(text)
        self.status.setToolTip(text)
        self.update_controls()

    def set_engine_error(self, error):
        self.engine_error = error
        self.engine_details.setVisible(error is not None)

    def show_engine_error(self):
        error = self.engine_error
        if error is None:
            return
        dialog = QMessageBox(QMessageBox.Icon.Warning, "Motor local do Uni", str(error),
                             QMessageBox.StandardButton.Ok, self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setDetailedText(error.details)
        copy = dialog.addButton("Copiar detalhes", QMessageBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(error.details))
        foreground(dialog)

    def ready_message(self):
        if self.capture_mode == "listen":
            return "Microfone ativo. Pode falar a qualquer momento."
        if self.models.currentData():
            return "Pronto para conversar."
        return "Abra Modelos para importar um GGUF de conversa."

    def update_controls(self):
        busy = self.state != "idle" or self.user_speaking
        capture = self.capture_mode != "off"
        ready = not self.refreshing and not self.importing_model and bool(self.models.currentData())
        self.models.setEnabled(not busy and ready)
        self.refresh_button.setEnabled(not busy and not self.refreshing and not self.importing_model)
        self.model_tools.setEnabled(not busy and not self.importing_model)
        self.performance_button.setEnabled(not busy and ready and not self.voice_drafts)
        self.linked_button.setEnabled(not busy and ready and not self.voice_drafts)
        if not busy:
            self.show_performance()
        chat_available=not self.benchmarking and self.calibration_dialog is None
        self.entry.setEnabled(ready and chat_available)
        self.attachments.setEnabled(ready and chat_available)
        self.send_button.setEnabled(ready and not self.user_speaking and chat_available)
        self.mic_button.setEnabled((capture or ready) and chat_available)
        if self.user_speaking or self.voice_drafts:
            action,tip = "Descartar fala","Não enviar esta fala"
        elif self.benchmarking:
            action,tip = "Parar teste","Interromper a medição de desempenho"
        elif self.state == "think" and self.pending_id is not None:
            action,tip = "Cancelar envio","Retirar a pergunta e cancelar a resposta"
        elif self.state == "speak":
            action,tip = "Parar voz","Interromper a leitura mantendo a mensagem"
        else:
            action,tip = "",""
        self.stop_button.setVisible(bool(action))
        self.stop_shortcut.setEnabled(bool(action))
        if action:
            self.stop_button.setText(action)
            self.stop_button.setToolTip(tip+" (Esc)")

        can_switch = not self.user_speaking and not self.voice_drafts and chat_available
        self.sessions.setEnabled(can_switch)
        self.new_button.setEnabled(can_switch)
        self.session_button.setEnabled(can_switch)
        mic_text = "Desativar microfone" if capture else "Ativar microfone"
        self.mic_button.setChecked(capture)
        self.mic_button.setAccessibleName(mic_text)
        self.mic_button.setToolTip(mic_text)
        self.live.setVisible(capture)
        if self.linked_dialog is not None:
            return
        if self.user_speaking:
            self.avatar.state = "record"
        elif self.state != "idle":
            self.avatar.state = self.state
        elif self.voice_drafts:
            self.avatar.state = "review"
        else:
            self.avatar.state = "listen" if capture else "idle"
        self.avatar.swarm.set_activity(self.avatar.state, time.monotonic())

    def model_changed(self, _index):
        name = self.models.currentData()
        self.models.setToolTip(name or "")
        if name:
            self.settings.setValue("portableModel",name)
            if self.session is not None:
                self.settings.setValue(f"sessionModels/{self.session}",name)
        if name != self.appearance_model:
            self.appearance_model = name
            self.avatar.swarm.clear_expression()
        self.update_controls()

    def refresh_models(self):
        self.refreshing = True
        self.set_status("Verificando o modelo local…")
        self.background("models", self.backend.available_models)

    def receive_models(self, names, imported=None):
        saved = imported or self.settings.value(f"sessionModels/{self.session}", "", type=str) or self.settings.value("portableModel", "", type=str)
        self.models.blockSignals(True)
        self.models.clear()
        for name in names:
            self.models.addItem(Path(name).stem, name)
            self.models.setItemData(self.models.count() - 1, name, Qt.ItemDataRole.ToolTipRole)
        index = self.models.findData(saved)
        if index < 0:
            index = next((i for i, name in enumerate(names) if "lumi" in name.lower()), 0)
        self.models.setCurrentIndex(index if names else -1)
        self.models.blockSignals(False)
        self.model_changed(self.models.currentIndex())
        message = f"{imported} está em Modelos-IA." if imported else self.ready_message()
        self.set_status(message)

    def show_performance(self):
        try:
            name = self.models.currentData()
            model = self.backend.models.path / name if name else None
            caption = self.backend.performance.summary(model) if model else "Selecione um modelo"
        except (OSError, ValueError, TypeError):
            caption = "Ajuste automático"
        self.performance_label.setText(caption)
        self.performance_label.setToolTip(caption)

    def performance_options(self):
        name = self.models.currentData()
        if not name or self.state != "idle" or self.user_speaking or self.voice_drafts:
            return
        try:
            model = self.backend.models.resolve(name)
        except AppError as error:
            self.set_status(str(error))
            return
        dialog = PerformanceDialog(self,self.backend.performance,model)
        accepted = foreground(dialog) == QDialog.DialogCode.Accepted
        mode, threads, testing = dialog.mode.currentData(), dialog.threads.currentData(), dialog.testing
        dialog.deleteLater()
        if accepted:
            self.backend.configure(mode,threads)
            self.settings.setValue("perf17/mode",mode)
            self.settings.setValue("perf17/threads",threads)
            if testing and self.state=="idle" and not self.user_speaking and not self.voice_drafts:
                self.start_benchmark(name)
            elif self.state=="idle":
                self.set_status(self.ready_message())

    def open_linked(self):
        if (self.state!="idle" or self.user_speaking or self.voice_drafts or
                self.refreshing or self.importing_model or not self.models.currentData()
                or self.linked_dialog is not None):
            return
        resume_mic = self.capture_mode!="off"
        draft = self.entry.text()
        draft_items=list(self.attachments.items)
        if resume_mic:
            self.stop_capture()
        try:
            dialog = LinkedDialog(self,STYLE)
        except (AppError,OSError,ValueError) as error:
            self.set_status(str(error))
            if resume_mic:
                self.start_capture()
            return
        self.linked_dialog = dialog
        dialog.finished.connect(lambda _code: self._linked_finished(dialog, draft, resume_mic, draft_items))
        # Cada participante tem o próprio mascote no grupo. Ocultar somente
        # o mascote padrão, sem perder seu estado de áudio nem a sessão.
        self.hide()
        self.avatar.hide()
        self.avatar.animation.stop()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _linked_finished(self, dialog, draft, resume_mic, draft_items=()):
        if self.linked_dialog is not dialog:
            return
        self.linked_dialog = None
        dialog.abort()
        dialog.deleteLater()
        if not self.shutting_down:
            self.open_session(self.session)
            self.entry.setText(draft)
            self.attachments.set_items(draft_items)
            self.avatar.show()
            self.avatar.animation.start(33)
            if resume_mic:
                self.start_capture()
            self.toggle()

    def start_benchmark(self,name):
        if self.calibration_dialog is not None or self.state!="idle" or self.user_speaking or self.voice_drafts:return
        resume_mic=self.capture_mode!="off"
        if resume_mic:self.stop_capture()
        self.cancel_turn()
        self.benchmarking = True
        self.turn_cancel = threading.Event()
        self.state = "calibrate"
        self.set_engine_error(None)
        dialog=CalibrationDialog(self,name)
        self.calibration_dialog=dialog
        self.calibration_model=name
        def stop():
            if self.benchmarking and self.turn_cancel is not None:
                self.turn_cancel.set()
                self.set_status("Cancelando a calibração…")
        dialog.stop_requested.connect(stop)
        def closed(_):
            if self.calibration_dialog is dialog:
                self.calibration_dialog=None
                dialog.deleteLater()
                self.update_controls()
                if resume_mic and not self.shutting_down:self.start_capture()
        dialog.finished.connect(closed)
        self.set_status("Calibração de desempenho em andamento.")
        self.show()
        dialog.show();dialog.raise_();dialog.activateWindow()
        tag = self.turn_id
        self.background("benchmark",self.backend.calibrate,name,self.turn_cancel,
                        lambda message: self.results.put(("performance-progress",tag,message,None)),tag=tag)

    def model_options(self):
        menu = QMenu(self)
        browse = menu.addAction("Abrir pasta Modelos-IA")
        file_option = menu.addAction("Importar arquivo GGUF…")
        ollama_option = menu.addAction("Copiar modelo já baixado no Ollama…")
        choice = menu.exec(self.model_tools.mapToGlobal(QPoint(0, self.model_tools.height())))
        if choice is browse:
            folder = self.backend.models.path
            try:
                folder.mkdir(exist_ok=True)
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                    self.set_status(str(folder))
            except OSError as error:
                self.set_status(f"A pasta de modelos não abriu: {error}")
        elif choice is file_option:
            filename = select_path(self, "Importar um modelo", Path.home())
            if filename:
                self.import_model(filename)
        elif choice is ollama_option:
            dialog = OllamaImportDialog(self, self.settings.value("portableOllamaCache", "", type=str))
            accepted = foreground(dialog) == QDialog.DialogCode.Accepted
            self.settings.setValue("portableOllamaCache", str(dialog.folder))
            if accepted and dialog.selected_model is not None:
                self.import_model(dialog.selected_model.source, dialog.selected_model.filename)

    def import_model(self, filename, name=None):
        self.importing_model = True
        self.set_status("Copiando o modelo para Modelos-IA. Isso pode levar alguns segundos…")
        self.background("import-model", self.backend.models.import_file, filename, name)

    def sync_sessions(self):
        self.sessions.blockSignals(True)
        self.sessions.clear()
        for row in self.store.sessions():
            self.sessions.addItem(row["title"], row["id"])
            self.sessions.setItemData(self.sessions.count() - 1, row["title"], Qt.ItemDataRole.ToolTipRole)
        self.sessions.setCurrentIndex(self.sessions.findData(self.session))
        self.sessions.setToolTip(self.sessions.currentText())
        self.sessions.blockSignals(False)

    def open_session(self, session):
        self.cancel_turn()
        resume_mic = self.capture_mode != "off"
        if resume_mic:
            self.stop_capture()
        self.review_cancel.set()
        self.review_cancel = threading.Event()
        self.voice_drafts.clear()
        self.review_error = ""
        self.avatar.swarm.clear_expression()
        self.session = session
        self.keep_scroll = None
        self.message_rows.clear()
        self.settings.setValue("sessionId", session)
        remembered_model = self.settings.value(f"sessionModels/{session}","",type=str)
        index = self.models.findData(remembered_model)
        if remembered_model and index >= 0:
            self.models.setCurrentIndex(index)
        elif self.models.currentData():
            self.settings.setValue(f"sessionModels/{session}",self.models.currentData())
        self.sync_sessions()
        self.entry.clear()
        self.attachments.clear()
        self.metrics.update_data({})
        self.live.setText("Sua fala aparece aqui")
        while self.messages.count() > 1:
            bubble = self.messages.takeAt(0).widget()
            bubble.hide()
            bubble.deleteLater()
        self.welcome = None
        for row in self.store.messages(session):
            self.add_message(row["text"], "question" if row["role"] == "user" else "answer",
                             message_id=row["id"])
        self.welcome_if_empty()
        self.set_status(self.ready_message())
        if resume_mic:
            self.start_capture()

    def session_changed(self, _index):
        session = self.sessions.currentData()
        if session is not None and session != self.session:
            self.open_session(session)

    def new_session(self):
        self.open_session(self.store.create())

    def session_options(self):
        menu = QMenu(self)
        notes = menu.addAction("Memórias do Uni")
        rename = menu.addAction("Renomear conversa")
        remove = menu.addAction("Excluir conversa")
        action = menu.exec(self.session_button.mapToGlobal(QPoint(0, self.session_button.height())))
        if action is notes:
            foreground(NotesDialog(self, self.store, self.session))
        elif action is rename:
            prompt = QInputDialog(self)
            prompt.setWindowTitle("Renomear conversa")
            prompt.setLabelText("Nome da conversa")
            prompt.setTextValue(self.sessions.currentText())
            accepted = foreground(prompt) == QDialog.DialogCode.Accepted
            title = prompt.textValue()
            if accepted and title.strip():
                self.store.rename(self.session, title.strip()[:72])
                self.sync_sessions()
        elif action is remove and confirm(self, "Excluir conversa", "Excluir esta conversa e as memórias dela?"):
            self.store.delete(self.session)
            remaining = self.store.sessions()
            self.open_session(remaining[0]["id"] if remaining else self.store.create())

    def audio_options(self):
        menu = QMenu(self)
        adjust = menu.addAction("Vozes e ajustes…")
        preview = menu.addAction("Ouvir a voz do Uni")
        menu.addSeparator()
        pause = menu.addMenu("Pausa antes de enviar")
        choices = {}
        for ms in PAUSE_CHOICES:
            title = (f"{ms/1000:g} s").replace(".",",")
            action = pause.addAction(title + ("   ·   padrão" if ms == DEFAULT_PAUSE else ""))
            action.setCheckable(True)
            action.setChecked(ms == self.voice_input.pause_ms)
            choices[action] = ms
        improve = menu.addAction("Melhorar a transcrição com Whisper")
        improve.setCheckable(True)
        improve.setChecked(self.improve_transcript)
        choice = menu.exec(self.audio_button.mapToGlobal(QPoint(0, self.audio_button.height())))
        if choice in choices:
            self.change_pause(choices[choice])
        elif choice is adjust:
            dialog = VoiceSettingsDialog(self, self.voice_profile)
            accepted = foreground(dialog) == QDialog.DialogCode.Accepted
            if self.reading_button is dialog.preview:
                self.cancel_turn()
                self.set_status(self.ready_message())
            if accepted:
                self.voice_profile = dialog.current_profile()
                store_profile(self.settings, self.voice_profile)
                if self.state == "idle":
                    name = self.speakers[self.voice_profile.speaker].split("  ·")[0]
                    self.set_status(f"Voz selecionada • {name}")
            dialog.deleteLater()
        elif choice is preview:
            self.read_message(VOICE_SAMPLE, demo=True)
        elif choice is improve:
            self.improve_transcript = improve.isChecked()
            self.settings.setValue("improveTranscript", self.improve_transcript)
            self.set_status("A revisão automática está ligada." if self.improve_transcript
                            else "A transcrição rápida está ligada.")

    def change_pause(self, ms):
        if ms in PAUSE_CHOICES:
            self.voice_input.pause_ms = ms
            self.settings.setValue("voice15/pause",ms)
            self.settings.sync()
            seconds = f"{ms/1000:g}".replace(".",",")
            self.set_status(f"Vou aguardar {seconds} s de pausa antes de enviar.")

    def toggle_microphone(self):
        if self.capture_mode != "off":
            self.stop_capture()
            self.set_status("Microfone desligado.")
            self.flush_voice()
        else:
            self.start_capture()

    def start_capture(self):
        self.capture_mode = "setup"
        self.capture_cancel = threading.Event()
        self.capture_id += 1
        tag = self.capture_id

        def emit(event, value):
            self.results.put(("audio", tag, (event, value), None))

        self.set_status("Preparando o microfone e a transcrição ao vivo…")
        self.background("input-ended", self.voice_input.run, self.capture_cancel, emit, tag=tag)

    def stop_capture(self):
        if self.capture_cancel is not None:
            self.capture_cancel.set()
        self.capture_cancel = None
        self.capture_id += 1
        self.drop_utterance = False
        self.capture_mode = "off"
        self.user_speaking = False
        self.live.setText("Sua fala aparece aqui")
        self.update_controls()

    def audio_event(self, event, value):
        if self.drop_utterance and event in ("speaking","partial","final"):
            if event == "final":
                self.drop_utterance = False
                if self.state == "idle":
                    self.set_status(self.ready_message())
            return
        if event == "loading":
            self.set_status(value)
        elif event == "ready":
            self.capture_mode = "listen"
            self.set_status(self.ready_message())
        elif event == "speaking" and str(value or "").strip():
            self.cancel_turn()
            self.user_speaking = True
            self.live.setText(value if len(value) <= 168 else "…" + value[-167:])
            self.set_status("Fala reconhecida. Pode continuar.")
            self.avatar.swarm.heard(value, time.monotonic())
        elif event == "partial" and self.user_speaking and str(value or "").strip():
            self.live.setText(value if len(value) <= 168 else "…" + value[-167:])
            self.avatar.swarm.heard(value, time.monotonic())
        elif event == "final":
            self.user_speaking = False
            self.queue_transcript(*value)
        elif event == "error":
            self.stop_capture()
            self.set_status(str(value))

    def queue_transcript(self, text, audio):
        if not text:
            self.live.setText("Sua fala aparece aqui")
            self.update_controls()
            return
        self.voice_sequence += 1
        sequence = self.voice_sequence
        revise = self.improve_transcript and len(audio) >= 16000
        self.voice_drafts[sequence] = (text, None if revise else text)
        if revise:
            self.live.setText(text or "Revisando a fala…")
            self.set_status("Revisando a fala no computador…")
            self.background("revision", self.transcript_review.revise, audio, self.review_cancel, tag=sequence)
        self.flush_voice()

    def flush_voice(self):
        self.update_controls()
        if self.user_speaking or not self.voice_drafts or any(
            result is None for _, result in self.voice_drafts.values()
        ):
            return
        text = " ".join(result for _, result in self.voice_drafts.values() if result).strip()
        self.voice_drafts.clear()
        self.live.setText("Sua fala aparece aqui")
        review_error, self.review_error = self.review_error, ""
        if not text:
            self.set_status("Não identifiquei palavras nessa fala. Tente novamente.")
        elif not self.models.currentData():
            self.entry.setText(" ".join(part for part in (self.entry.text().strip(), text) if part))
            self.entry.setFocus()
            self.set_status("Selecione um modelo para enviar a transcrição que ficou no campo.")
        else:
            self.ask(text)
            if review_error:
                self.status.setToolTip("A transcrição rápida foi enviada. " + review_error)

    def toggle_voice(self, enabled):
        self.voice_button.setText("Voz ligada" if enabled else "Voz desligada")
        if not enabled and self.state == "speak":
            self.cancel_turn()
            self.set_status(self.ready_message())

    def send_text(self):
        if self.calibration_dialog is not None or not self.models.currentData() or self.user_speaking:
            return
        text = self.entry.text().strip()
        if text or self.attachments.items:
            self.entry.clear()
            self.ask(text)

    def cancel_turn(self, finished=False):
        if hasattr(self,"preview"):self.preview.reset()
        if self.state=="think" and hasattr(self,"metrics") and self.metrics.data.get("stage") not in ("Concluído","Cancelado","Interrompido"):
            self.metrics.update_data(dict(self.metrics.data,stage="Cancelado"))
        if self.turn_cancel is not None:
            self.turn_cancel.set()
        self.turn_cancel = None
        self.turn_id += 1
        self.pending_id = self.speech_id = self.visual_id = None
        self.state = "idle"
        self.benchmarking = False
        if self.reading_button is not None:
            self.reading_button.setText(self.reading_label)
            self.reading_button = None
        if finished:
            self.avatar.swarm.finish_speech(time.monotonic())
        else:
            self.avatar.swarm.clear_expression()
        self.avatar.reset_pulse()

    def record_message(self, role, text, **options):
        message_id = self.store.add_message(self.session, role, text, **options)
        if self.welcome is not None:
            self.messages.removeWidget(self.welcome)
            self.welcome.hide()
            self.welcome.deleteLater()
            self.welcome = None
        self.add_message(text, "question" if role == "user" else "answer",message_id=message_id)
        self.sync_sessions()
        return message_id

    def ask(self, question):
        if self.calibration_dialog is not None:return
        has_files=bool(self.attachments.items)
        try:question=compose_message(question,self.attachments.items)
        except ValueError as exc:self.set_status(str(exc));return
        self.attachments.clear()
        self.cancel_turn()
        note = re.fullmatch(
            r"(?:(?:uni|nimbo)[, ]+)?(?:lembre(?:-se)?|memorize|guarde)"
            r"(?:\s+(em todas as conversas))?\s+(?:de\s+)?que\s+(.+)",
            question, flags=re.IGNORECASE | re.S,
        )
        if note and not has_files:
            scope = None if note.group(1) else self.session
            source = self.record_message("user",question,note=(scope,note.group(2).strip()[:450]))
            message = "Guardei essa memória para todas as conversas." if scope is None else (
                "Guardei essa memória para esta conversa."
            )
            answer_id = self.record_message("assistant",message,reply_to=source)
            self.set_status(self.ready_message())
            if self.voice_button.isChecked():
                self.speech_id = answer_id
                self.turn_cancel = threading.Event()
                self.play_reply(message)
            return
        question_id = self.record_message("user", question)
        self.generate_answer(question_id,question)

    def generate_answer(self,question_id,question):
        search_start=time.monotonic()
        recent,memories,prior = self.store.context(self.session,question,before_id=question_id)
        search_info={"history_count":len(recent),"memory_count":len(memories),"related_count":len(prior),"search_seconds":time.monotonic()-search_start}
        self.pending_id = question_id
        self.turn_cancel = threading.Event()
        self.state = "think"
        self.set_engine_error(None)
        self.set_status("Preparando a resposta…")
        self.preview.reset()
        self.metrics.update_data(dict(search_info,model=self.models.currentData(),stage="Preparando"))
        tag = self.turn_id
        self.background(
            "reply", self.backend.reply, self.models.currentData(), recent, question,
            self.turn_cancel, memories, prior,
            lambda message: self.results.put(("performance-progress",tag,message,None)), tag=tag,
            base_instruction=base_instruction(self.settings),
            telemetry=lambda data:self.results.put(("telemetry",tag,dict(search_info,**data),None)),
            on_text=lambda chunk:self.results.put(("stream",tag,chunk,None)),
        )

    def handle_results(self):
        while True:
            try:
                action, tag, value, error = self.results.get_nowait()
            except queue.Empty:
                return
            if action in ("audio", "input-ended") and tag != self.capture_id:
                continue
            if action in ("reply", "speech", "benchmark", "performance-progress", "telemetry", "stream") and tag != self.turn_id:
                continue
            if action == "stream":
                if self.state=="think" and self.pending_id is not None:self.preview.feed(value,"IA")
                continue
            if action == "telemetry":
                self.metrics.update_data(value)
                continue
            if action == "performance-progress":
                if self.benchmarking and self.calibration_dialog:
                    self.calibration_dialog.progress(value)
                    continue
                self.set_status(value)
                active = value.removeprefix("Preparando a resposta · ")
                if active != value:
                    self.performance_label.setText(active)
                continue
            if action == "benchmark":
                cancelled=self.turn_cancel is not None and self.turn_cancel.is_set()
                dialog=self.calibration_dialog
                self.cancel_turn()
                if value and not error:
                    status="Calibração concluída. Resultados salvos."
                elif cancelled:
                    status="Calibração cancelada. Perfis anteriores mantidos."
                elif error:
                    status=str(error) if isinstance(error,AppError) else "A calibração falhou."
                    if isinstance(error,EngineError):self.set_engine_error(error)
                else:
                    status="Não foi possível obter medições. Pode conversar sem calibrar."
                details=""
                if value and not error:
                    try:details=self.backend.performance.details(self.backend.models.resolve(self.calibration_model))
                    except Exception:pass
                if dialog:dialog.finish(status,details)
                self.set_status(status)
                continue
            if action == "revision":
                if tag not in self.voice_drafts:
                    continue
                original, _ = self.voice_drafts[tag]
                self.voice_drafts[tag] = (original, reviewed_or_original(original, value))
                if error is not None:
                    detail = str(error).splitlines()
                    self.review_error = detail[0] if detail else "O Whisper não pôde revisar a fala."
                self.flush_voice()
                continue
            if action == "models":
                self.refreshing = False
            if action == "import-model":
                self.importing_model = False
                if error is None:
                    self.settings.setValue("portableModel", value)
                    self.refreshing = True
                    self.set_status(f"{value} está em Modelos-IA.")
                    self.background("models", self.backend.available_models, tag=value)
                    continue
            if error is not None:
                if action == "speech" and self.reading_button is not None:
                    dialog = self.reading_button.window()
                    if isinstance(dialog,VoiceSettingsDialog):
                        dialog.note.setText(str(error)[:160])
                if action in ("reply", "speech"):
                    self.cancel_turn()
                if action == "input-ended":
                    self.stop_capture()
                if isinstance(error, EngineError):
                    self.set_engine_error(error)
                self.set_status(str(error) if isinstance(error, AppError) else "Algo falhou. Tente novamente.")
            elif action == "models":
                self.receive_models(value, tag)
            elif action == "audio":
                self.audio_event(*value)
            elif action == "reply":
                self.receive_reply(value)
            elif action == "speech":
                self.cancel_turn(finished=True)
                self.set_status(self.ready_message())

    def play_reply(self, text, profile=None, demo=False):
        self.state = "speak"
        self.set_status("Reproduzindo a amostra…" if demo else "Uni está falando…")
        self.background("speech", self.voice_output.speak, text, self.turn_cancel,
                        profile if profile is not None else self.voice_profile, demo, tag=self.turn_id)

    def receive_reply(self, answer):
        self.preview.reset()
        # Apenas a saída do modelo pode iniciar uma expressão. Não interpretar a pergunta,
        # o histórico carregado ou os rascunhos do microfone como comandos do mascote.
        source,self.pending_id = self.pending_id,None
        if source is not None and self.store.message(self.session,source) is None:
            self.cancel_turn()
            self.set_status(self.ready_message())
            return
        expressions, text = extract_expressions(answer)
        answer_id = self.record_message("assistant",text,reply_to=source) if text else None
        if self.voice_button.isChecked() and speech_text(text):
            self.speech_id = answer_id
            self.play_reply(text)
        else:
            self.cancel_turn()
            self.set_status(self.ready_message() if text or expressions else
                            "O modelo não enviou uma resposta legível. Tente novamente.")
        self.visual_id = answer_id or source
        if expressions:
            self.avatar.swarm.express(expressions, time.monotonic())
        elif text and self.state != "speak":
            self.avatar.swarm.text_reply(time.monotonic())

    def shutdown(self):
        self.shutting_down = True
        if self.calibration_dialog is not None:
            self.calibration_dialog.request_stop()
            self.calibration_dialog.finish("Calibração encerrada.")
            self.calibration_dialog.reject()
        if self.linked_dialog is not None:
            self.linked_dialog.abort()
        self.stop_capture()
        self.cancel_turn()
        self.review_cancel.set()
        self.backend.close()
        self.store.close()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Uni")
    app.setQuitOnLastWindowClosed(False)
    avatar = Avatar()
    conversation = Conversation(avatar)
    avatar.tapped.connect(conversation.toggle)
    avatar.exit_requested.connect(app.quit)
    app.aboutToQuit.connect(conversation.shutdown)

    screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
    area = screen.availableGeometry()
    avatar.move(area.right() - avatar.width() - 12, area.bottom() - avatar.height() - 12)
    avatar.show()
    conversation.toggle()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
