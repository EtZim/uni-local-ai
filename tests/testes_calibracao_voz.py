"""Verificações de fala, diagnóstico e partículas de calibração."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from fala_texto import prose_only,adjacent_repetitions
from audio_local import speech_text
from particulas import Swarm
import numpy as np

class Tests(unittest.TestCase):
    def test_ignora_codigo_mantendo_prosa(self):
        for code in ('```python\nprint("teste")\n```', '~~~js\nconsole.log("teste")\n~~~',
                     '<script>console.log("teste")</script>', 'import os\nprint("teste")'):
            text="Aqui vai o exemplo.\n"+code+"\nPronto!"
            spoken=speech_text(text)
            self.assertIn("Aqui vai o exemplo.",spoken)
            self.assertIn("Pronto!",spoken)
            self.assertNotIn("teste",spoken)
            self.assertEqual(speech_text(code),"")
        self.assertEqual(speech_text("Olá.\n```py\nprint('x')"),"Olá.")
        self.assertEqual(speech_text("Tudo certo! 😊 [[UNI:feliz]]"),"Tudo certo!")
    def test_repeticoes_diagnostico_nao_edita(self):
        text="Gosto muito muito disso.\n```\nde de de\n```"
        self.assertEqual(adjacent_repetitions(text),1)
        self.assertIn("muito muito",speech_text(text))
        self.assertEqual(adjacent_repetitions("Não, não. Sim, sim."),0)
        self.assertEqual(adjacent_repetitions("de de de"),2)
    def test_mascote_calibracao_sem_recriar_particulas(self):
        swarm=Swarm(0)
        before=swarm.data.copy();data=swarm.data
        swarm.set_activity("calibrate",0)
        self.assertEqual(swarm.appearance.layout,"calibracao")
        np.testing.assert_array_equal(before,swarm.data)
        for i in range(1,45):swarm.advance(i/30,"calibrate")
        self.assertIs(swarm.data,data)
        self.assertGreater(np.linalg.norm(before-swarm.data),1)
        swarm.set_activity("idle",1.6)
        self.assertEqual(swarm.appearance.layout,"galaxia")
        self.assertIs(swarm.data,data)

if __name__=="__main__":unittest.main(verbosity=2)
