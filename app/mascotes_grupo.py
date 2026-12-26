"""Um conjunto persistente de partículas por participante, virtualizado pela lista."""
from dataclasses import dataclass
import time

from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QStyledItemDelegate, QStyle

from particulas import Swarm
from brilho import SIDE, paint_swarm

UID_ROLE = Qt.ItemDataRole.UserRole
STATE_TEXT = {
    "idle": "Em repouso",
    "think": "Pensando…",
    "speak": "Falando",
    "ready": "Resposta pronta",
}
STATE_COLOR = {"idle":"#8597b0","think":"#c9b4ff","speak":"#79f0c0","ready":"#ffd48e"}
ACTIVITY = {"idle":"idle","think":"think","speak":"speak","ready":"review"}


@dataclass
class Mascot:
    swarm: Swarm
    state: str = "idle"

    def set_state(self, state, now):
        if state == self.state:
            return
        if self.state == "speak":
            self.swarm.clear_expression()
        self.state = state
        self.swarm.set_activity(ACTIVITY[state], now)


class MascotRoster:
    """As posições e expressões não são recriadas quando a lista é atualizada."""
    def __init__(self, audio):
        self.audio = audio
        self.mascots = {}

    def reconcile(self, uids):
        keep = set(uids)
        for uid in list(self.mascots):
            if uid not in keep:
                del self.mascots[uid]
        now = time.monotonic()
        for uid in uids:
            if uid not in self.mascots:
                swarm = Swarm(now, count=240)
                swarm.clock = (uid * .71) % 7
                self.mascots[uid] = Mascot(swarm)

    def update(self, speaking=None, thinking=None, ready=None):
        now = time.monotonic()
        for uid, mascot in self.mascots.items():
            mascot.set_state("speak" if uid == speaking else
                             "ready" if uid == ready else
                             "think" if uid == thinking else "idle", now)

    def express(self, uid, expressions):
        if expressions and uid in self.mascots:
            self.mascots[uid].swarm.express(expressions, time.monotonic())

    def level(self, now):
        return self.audio.voice_level(now) if self.audio is not None else 0.


class RosterDelegate(QStyledItemDelegate):
    """Só desenha os itens visíveis, mesmo quando o grupo tem muitos modelos."""
    def __init__(self, parent, mascots):
        super().__init__(parent)
        self.mascots = mascots

    def sizeHint(self, option, index):
        return QSize(250, 104)

    def paint(self, painter, option, index):
        uid = index.data(UID_ROLE)
        mascot = self.mascots.mascots.get(uid)
        if mascot is None:
            super().paint(painter, option, index)
            return
        now = time.monotonic()
        r = QRectF(option.rect).adjusted(4, 3, -4, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        try:
            painter.setClipRect(option.rect)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor("#4d6481" if selected else "#293b50"))
            painter.setBrush(QColor("#1c3048" if selected else "#111d2c"))
            painter.drawRoundedRect(r, 9, 9)
            side = min(96.,r.height()-2.)
            voice = self.mascots.level(now) if mascot.state == "speak" else 0.
            mascot.swarm.advance(now, ACTIVITY[mascot.state], voice)
            painter.save()
            painter.translate(r.left()+2, r.center().y()-side/2)
            painter.scale(side/SIDE,side/SIDE)
            paint_swarm(painter, mascot.swarm)
            painter.restore()
            x = r.left()+side+4
            w = max(0, int(r.right()-x-7))
            lines = str(index.data(Qt.ItemDataRole.DisplayRole) or "").split("\n")
            name = lines[0] if lines else ""
            model = lines[1] if len(lines)>1 else ""
            voice_name = lines[2] if len(lines)>2 else ""
            def draw(text, y, color, size, bold=False):
                font=QFont(option.font)
                font.setPointSize(size);font.setBold(bold)
                painter.setFont(font);painter.setPen(QColor(color))
                elided=painter.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,w)
                painter.drawText(QRectF(x,r.top()+y,w,21),
                                 Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,elided)
            draw(name,6,"#edf4ff",10,True)
            draw(STATE_TEXT[mascot.state],27,STATE_COLOR[mascot.state],9,True)
            draw(model,48,"#abbed5",8)
            draw(voice_name,67,"#94abc1",8)
        finally:
            painter.restore()


from PySide6.QtWidgets import QDialog, QListView, QVBoxLayout, QAbstractItemView


class FloatingStage(QDialog):
    """Painel de mascotes solto e movível, com a mesma lista e mesmas partículas."""
    def __init__(self, parent, model, mascots):
        # Painel opcional movível e minimizável, sem sobrepor todos os programas.
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.WindowTitleHint |
                         Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinimizeButtonHint |
                         Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle("Uni · Mascotes do grupo")
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(540, 280)
        self.setMinimumSize(275, 138)
        layout=QVBoxLayout(self);layout.setContentsMargins(7,7,7,7)
        self.view=QListView(self)
        self.view.setModel(model)
        self.view.setItemDelegate(RosterDelegate(self.view,mascots))
        self.view.setViewMode(QListView.ViewMode.IconMode)
        self.view.setFlow(QListView.Flow.LeftToRight)
        self.view.setWrapping(True)
        self.view.setResizeMode(QListView.ResizeMode.Adjust)
        self.view.setMovement(QListView.Movement.Static)
        self.view.setGridSize(QSize(255,108))
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setUniformItemSizes(True)
        layout.addWidget(self.view)
        self.setStyleSheet("QDialog {background:#101726;} QListView {background:#0b121e;border:0;}")
