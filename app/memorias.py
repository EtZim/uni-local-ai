"""Histórico e memórias do Uni em um banco SQLite local."""

import re
import sqlite3
import unicodedata

from audio_local import asset_root

COMMON_WORDS = frozenset(
    "agora ainda apenas aqui como com da das de dela dele do dos essa esse esta este eu "
    "isso mais meu minha muito nao para pelo pode porque por que ser seu sua tem uma voce "
    "qual quais quando onde sobre quanto quero sabe fale lembra favor hoje voce".split()
)


def useful_words(text):
    normalized = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(char for char in normalized if not unicodedata.combining(char))
    return {word for word in re.findall(r"[a-z0-9]{3,}", plain) if word not in COMMON_WORDS}


def auto_title(text):
    label = " ".join(text.split())
    return label if len(label) <= 45 else label[:44].rstrip() + "…"


class MemoryStore:
    def __init__(self, path=None):
        path = path if path is not None else asset_root() / "conversas.sqlite3"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL DEFAULT 'Nova conversa',
                updated TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now'))
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                text TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS session_messages ON messages(session_id, id);
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER REFERENCES sessions(id) ON DELETE CASCADE,
                text TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS message_links (
                message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                question_id INTEGER UNIQUE REFERENCES messages(id) ON DELETE SET NULL,
                note_id INTEGER UNIQUE REFERENCES notes(id) ON DELETE SET NULL
            );
            CREATE TABLE IF NOT EXISTS renamed_sessions (
                session_id INTEGER PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE
            );
        """)
        # A v15 gravava a resposta logo depois da pergunta. Identificar as
        # respostas antigas uma única vez. Um vínculo nulo continua nulo quando
        # se apaga a pergunta, mesmo ao abrir a conversa de novo.
        with self.db:
            self.db.execute("""
                INSERT INTO message_links(message_id,question_id)
                SELECT a.id, CASE WHEN q.role = 'user' THEN q.id END
                FROM messages a LEFT JOIN messages q ON q.id = (
                    SELECT id FROM messages
                    WHERE session_id=a.session_id AND id<a.id ORDER BY id DESC LIMIT 1
                )
                WHERE a.role='assistant' AND NOT EXISTS (
                    SELECT 1 FROM message_links WHERE message_id=a.id
                )""")

    def sessions(self):
        return self.db.execute(
            "SELECT id, title FROM sessions ORDER BY updated DESC, id DESC"
        ).fetchall()

    def create(self):
        with self.db:
            return self.db.execute("INSERT INTO sessions DEFAULT VALUES").lastrowid

    def rename(self, session, title):
        with self.db:
            self.db.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session))
            self.db.execute("INSERT OR IGNORE INTO renamed_sessions VALUES (?)", (session,))

    def delete(self, session):
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE id = ?", (session,))

    def messages(self, session):
        return self.db.execute(
            "SELECT id, role, text FROM messages WHERE session_id = ? ORDER BY id", (session,)
        ).fetchall()

    def recent_messages(self, session, limit=6):
        rows = self.db.execute(
            "SELECT id, role, text FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
            (session, max(1,min(50,int(limit))))).fetchall()
        return list(reversed(rows))

    def message(self, session, message_id):
        return self.db.execute("""
            SELECT m.id, m.role, m.text, a.id AS answer_id, n.id AS note_id,
                   n.session_id AS note_scope
            FROM messages m
            LEFT JOIN message_links own ON own.message_id=m.id
            LEFT JOIN notes n ON n.id=own.note_id
            LEFT JOIN message_links link ON link.question_id=m.id
            LEFT JOIN messages a ON a.id=link.message_id AND a.session_id=m.session_id
            WHERE m.session_id=? AND m.id=?""",(session,message_id)).fetchone()

    def _first_question(self, session):
        return self.db.execute(
            "SELECT id,text FROM messages WHERE session_id=? AND role='user' ORDER BY id LIMIT 1",
            (session,)).fetchone()

    def _set_auto_title(self, session, previous, title):
        self.db.execute("""
            UPDATE sessions SET title=? WHERE id=? AND title=? AND NOT EXISTS
            (SELECT 1 FROM renamed_sessions WHERE session_id=?)""",
            (title,session,previous,session))

    def _touch(self,session):
        self.db.execute(
            "UPDATE sessions SET updated=strftime('%Y-%m-%d %H:%M:%f', 'now') WHERE id=?",
            (session,))

    def add_message(self, session, role, text, *, reply_to=None, note=None):
        with self.db:
            if role == "user" and not self._first_question(session):
                self._set_auto_title(session,"Nova conversa",auto_title(text))
            if reply_to is not None:
                source = self.message(session,reply_to)
                if role!="assistant" or not source or source["role"]!="user":
                    raise ValueError("A pergunta não pertence a esta conversa.")
            message_id = self.db.execute(
                "INSERT INTO messages(session_id,role,text) VALUES (?,?,?)",
                (session,role,text)).lastrowid
            note_id = self._insert_note(*note) if note else None
            if role == "assistant" or note_id is not None:
                self.db.execute(
                    "INSERT INTO message_links(message_id,question_id,note_id) VALUES (?,?,?)",
                    (message_id,reply_to,note_id))
            self._touch(session)
            return message_id

    def _insert_exchange(self, session, question, answer):
        if not question.strip() or not answer.strip():
            raise ValueError("A troca precisa conter texto.")
        if not self.db.execute("SELECT 1 FROM sessions WHERE id=?", (session,)).fetchone():
            raise ValueError("A conversa não existe mais.")
        if not self._first_question(session):
            self._set_auto_title(session,"Nova conversa",auto_title(question))
        question_id = self.db.execute(
            "INSERT INTO messages(session_id,role,text) VALUES (?,'user',?)",
            (session,question)).lastrowid
        answer_id = self.db.execute(
            "INSERT INTO messages(session_id,role,text) VALUES (?,'assistant',?)",
            (session,answer)).lastrowid
        self.db.execute("INSERT INTO message_links(message_id,question_id) VALUES (?,?)",
                        (answer_id,question_id))
        self._touch(session)
        return question_id,answer_id

    def add_exchange(self, session, question, answer):
        """Grava uma troca completa, sem respostas órfãs."""
        with self.db:
            return self._insert_exchange(session,question,answer)

    def record_group_turn(self, session, group, question, answer, speaker):
        """Guarda a troca individual e a mesma resposta no histórico geral atomicamente."""
        if session==group:
            raise ValueError("O histórico geral não pode ser a sessão de um participante.")
        with self.db:
            if not self.db.execute("SELECT 1 FROM sessions WHERE id=?", (group,)).fetchone():
                raise ValueError("O histórico geral não existe mais.")
            ids=self._insert_exchange(session,question,answer)
            message_id=self.db.execute(
                "INSERT INTO messages(session_id,role,text) VALUES (?,'assistant',?)",
                (group,speaker+"\n"+answer)).lastrowid
            self.db.execute("INSERT INTO message_links(message_id,question_id) VALUES (?,NULL)",
                            (message_id,))
            self._touch(group)
            return ids,message_id

    def delete_group_message(self, group, message_id, exchange=None):
        """Remove os registros exatos; nunca altera turnos já encaminhados."""
        with self.db:
            row=self.message(group,message_id)
            if row is None:return
            if exchange:
                session,answer_id=exchange
                answer=self.message(session,answer_id)
                if session!=group and answer is not None and answer["role"]=="assistant":
                    self.db.execute("DELETE FROM messages WHERE session_id=? AND id=?",(session,answer_id))
                    self._touch(session)
            self.db.execute("DELETE FROM messages WHERE session_id=? AND id=?",(group,message_id))
            self._touch(group)

    def delete_message(self, session, message_id, *, answer_id=None, note_id=None):
        """Remove só os itens confirmados, da sessão correta, em uma transação."""
        with self.db:
            row = self.message(session,message_id)
            if row is None:
                return ()
            if ((answer_id is not None and answer_id != row["answer_id"]) or
                    (note_id is not None and note_id != row["note_id"])):
                raise ValueError("Os itens mudaram. Confira a mensagem e tente novamente.")
            first = self._first_question(session)
            if note_id is not None:
                self.db.execute("DELETE FROM notes WHERE id=? AND (session_id=? OR session_id IS NULL)",
                                (note_id,session))
            ids = (message_id,) if answer_id is None else (message_id,answer_id)
            self.db.executemany("DELETE FROM messages WHERE session_id=? AND id=?",
                                [(session,item) for item in ids])
            if first and first["id"] == message_id:
                following = self._first_question(session)
                title = auto_title(following["text"]) if following else "Nova conversa"
                self._set_auto_title(session,auto_title(first["text"]),title)
            self._touch(session)
            return ids

    def notes(self, session):
        return self.db.execute(
            "SELECT id, text FROM notes WHERE session_id IS ? ORDER BY id DESC", (session,)
        ).fetchall()

    def _insert_note(self, session, text):
        cursor = self.db.execute(
            """INSERT INTO notes(session_id, text)
               SELECT ?, ? WHERE NOT EXISTS (
                   SELECT 1 FROM notes WHERE session_id IS ? AND text = ?
               )""", (session,text,session,text))
        return cursor.lastrowid if cursor.rowcount else None

    def add_note(self, session, text):
        with self.db:
            return self._insert_note(session,text)

    def delete_note(self, note_id):
        with self.db:
            self.db.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    def context(self, session, question, *, before_id=None):
        rows = self.db.execute(
            """SELECT id, role, text FROM messages WHERE session_id = ?
               AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT 300""",
            (session,before_id,before_id),
        ).fetchall()
        recent = [{"role": row["role"], "content": row["text"]} for row in reversed(rows[:12])]
        words = useful_words(question)
        relevant = []
        if words:
            for row in rows[12:]:
                matches = len(words & useful_words(row["text"]))
                if matches:
                    relevant.append((matches, row["id"], row["role"], row["text"][:520]))
        related = sorted(sorted(relevant, reverse=True)[:4], key=lambda row: row[1])
        prior = [
            ("Usuário: " if role == "user" else "Modelo (resposta anterior): ") + text
            for _, _, role, text in related
        ]
        memories = [row["text"] for row in self.notes(session)[:8]]
        memories.extend(row["text"] for row in self.notes(None)[:8])
        return recent, memories, prior

    def close(self):
        self.db.close()
