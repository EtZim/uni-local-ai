"""Testes do histórico. Cada teste trabalha em um banco temporário."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from memorias import MemoryStore


class Mensagens(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.path = Path(pasta.name) / "teste.sqlite3"
        self.store = MemoryStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.s = self.store.create()

    def reabrir(self):
        self.store.close()
        self.store = MemoryStore(self.path)

    def ids(self):
        return [r["id"] for r in self.store.messages(self.s)]

    def par(self, texto="Olá"):
        q = self.store.add_message(self.s, "user", texto)
        a = self.store.add_message(self.s, "assistant", "Oi", reply_to=q)
        return q, a

    def test_repeticoes_e_conversas_independentes(self):
        q1, a1 = self.par()
        q2, a2 = self.par()
        outra = self.store.create()
        self.assertEqual(self.store.delete_message(outra, q2), ())
        with self.assertRaises(ValueError):
            self.store.delete_message(self.s, q2, answer_id=a1)
        self.assertEqual(self.ids(), [q1, a1, q2, a2])
        self.assertEqual(self.store.delete_message(self.s, q2, answer_id=a2), (q2, a2))
        self.assertEqual(self.ids(), [q1, a1])
        self.assertEqual(self.store.delete_message(self.s, q2), ())

    def test_apagar_so_resposta(self):
        q, a = self.par()
        self.store.delete_message(self.s, a)
        self.reabrir()
        self.assertEqual(self.ids(), [q])
        self.assertIsNone(self.store.message(self.s, q)["answer_id"])

    def test_historico_antigo_nao_reatribui_resposta(self):
        anterior = self.store.add_message(self.s, "user", "Sem resposta")
        q = self.store.add_message(self.s, "user", "Pergunta antiga")
        outra = self.store.create()
        x = self.store.add_message(outra, "user", "Outra pergunta")
        # As versões anteriores gravavam as mensagens sem a tabela de vínculos.
        with self.store.db:
            self.store.db.execute("DROP TABLE message_links")
            a = self.store.db.execute(
                "INSERT INTO messages(session_id,role,text) VALUES (?, 'assistant', 'Resposta')",
                (self.s,)).lastrowid
        self.reabrir()
        self.assertEqual(self.store.message(self.s, q)["answer_id"], a)
        self.assertIsNone(self.store.message(outra, x)["answer_id"])
        self.store.delete_message(self.s, q)
        self.reabrir()
        self.assertEqual(self.ids(), [anterior, a])
        self.assertIsNone(self.store.message(self.s, anterior)["answer_id"])

    def test_titulos_automaticos(self):
        q1, a1 = self.par("Meu início")
        q2, a2 = self.par("Outra pergunta")
        self.store.delete_message(self.s, q1, answer_id=a1)
        self.assertEqual(self.store.sessions()[0]["title"], "Outra pergunta")
        self.store.delete_message(self.s, q2, answer_id=a2)
        self.assertEqual(self.store.sessions()[0]["title"], "Nova conversa")

    def test_preservar_titulo_escolhido(self):
        q, a = self.par("Manual")
        self.store.rename(self.s, "Manual")
        self.reabrir()
        self.store.delete_message(self.s, q, answer_id=a)
        self.assertEqual(self.store.sessions()[0]["title"], "Manual")

    def test_memoria_so_com_confirmacao(self):
        for escopo in (self.s, None):
            texto = "Eu gosto de gatos"
            q = self.store.add_message(self.s, "user", "Lembre", note=(escopo, texto))
            nota = self.store.message(self.s, q)["note_id"]
            repetida = self.store.add_message(self.s, "user", "De novo", note=(escopo, texto))
            self.assertIsNone(self.store.message(self.s, repetida)["note_id"])
            with self.assertRaises(ValueError):
                self.store.delete_message(self.s, repetida, note_id=nota)
            self.store.delete_message(self.s, repetida)
            self.assertEqual(self.store.notes(escopo)[0]["id"], nota)
            self.store.delete_message(self.s, q, note_id=nota)
            self.assertFalse(self.store.notes(escopo))
            q = self.store.add_message(self.s, "user", "Lembre", note=(escopo, texto))
            self.store.delete_message(self.s, q)
            self.assertEqual(self.store.notes(escopo)[0]["text"], texto)

    def test_contexto_apos_exclusao(self):
        q, a = self.par("jabuticabeira no quintal")
        for n in range(7):
            self.par(f"Exemplo {n}")
        atual = self.store.add_message(self.s, "user", "jabuticabeira atual")
        def contexto():
            return self.store.context(self.s, "jabuticabeira", before_id=atual)
        recente, _, antigo = contexto()
        self.assertIn("jabuticabeira no quintal", str(antigo))
        self.assertNotIn("jabuticabeira atual", str(recente))
        self.store.delete_message(self.s, q, answer_id=a)
        self.assertNotIn("jabuticabeira", str(contexto()))
        self.store.delete_message(self.s, atual)
        self.reabrir()
        self.assertNotIn("jabuticabeira", str(self.store.context(self.s, "jabuticabeira")))


if __name__ == "__main__":
    unittest.main()
