"""Testes locais sem microfone, saída de áudio, modelo de conversa ou dados pessoais."""
from pathlib import Path
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
os.environ["UNI_HOME"] = str(ROOT)
import numpy as np
from aparencia import Appearance, CUES, EMOJI, ASCII, extract_expressions
from audio_local import Dictation, EchoReference, speech_text
from particulas import Swarm
from servicos import chat_messages


class TesteDoUni(unittest.TestCase):
    def test_microfone_em_espera_e_galaxia(self):
        idle, waiting = Swarm(0), Swarm(0)
        for i in range(1,100):
            idle.advance(i/30)
            waiting.advance(i/30, "listen", mic=1)
            self.assertIs(waiting.layout, waiting.galaxy)
            np.testing.assert_array_equal(idle.display(), waiting.display())
        self.assertEqual(waiting.mic, 0.)
        self.assertEqual(waiting.listen, 0.)

    def test_confirmacao_do_reconhecedor(self):
        class Decoder:
            heard = False
            def AcceptWaveform(self, pcm):
                return False
            def PartialResult(self):
                return '{"partial":"boa tarde"}' if self.heard else '{"partial":""}'
            def FinalResult(self):
                return '{"text":"boa tarde"}' if self.heard else '{"text":""}'
        events = []
        decoder = Decoder()
        capture = Dictation(lambda: decoder, lambda e,v: events.append(e))
        for i in range(75):
            capture.accept(b"\0"*960, True, True)
        self.assertEqual(events, [])
        decoder.heard = True
        for i in range(16):
            capture.accept(b"\0"*960, True, True)
        self.assertEqual(events[0],"speaking")
        self.assertIn("partial",events)
        for i in range(35):
            capture.accept(b"\0"*960, False, False)
        self.assertNotIn("final", events)
        for i in range(42):
            capture.accept(b"\0"*960, False, False)
        self.assertEqual(events[-1], "final")

    def test_escuta_por_palavra_e_nivel(self):
        silent,loud = Swarm(0.),Swarm(0.)
        for sim in (silent,loud):
            sim.set_activity("record",0)
            sim.heard("Oi",0)
        for i in range(1,18):
            silent.advance(i/30,"record",mic=.0)
            loud.advance(i/30,"record",mic=.85)
        self.assertEqual(loud.appearance.layout,"escuta")
        self.assertGreater(np.std(loud.display()[:,1]), np.std(silent.display()[:,1])*1.45)
        loud.heard("Oi, tudo bem?", .6)
        self.assertEqual(loud.word_time,.6)
        loud.heard("Oi, tudo bem?", .62)
        self.assertEqual(loud.word_time,.6)
        loud.advance(.64, "listen")
        self.assertEqual(loud.appearance.layout,"galaxia")
        self.assertEqual(loud.current_word,"")

    def test_fala_breve(self):
        sim=Swarm(0.)
        sim.set_activity("record",.1)
        sim.heard("Sim",.1)
        sim.advance(.12,"review")
        sim.advance(.4,"think")
        self.assertEqual(sim.appearance.layout,"escuta")
        sim.advance(.65,"think")
        self.assertEqual(sim.appearance.layout,"atomo")
        sim.advance(.66,"speak")
        sim.express((Appearance("sorriso"),),.66)
        sim.finish_speech(.68)
        sim.advance(.7,"idle")
        self.assertEqual(sim.appearance.layout,"sorriso")
        sim.advance(2.2,"idle")
        self.assertEqual(sim.appearance.layout,"galaxia")

    def test_transicoes_de_atividade(self):
        sim = Swarm(0.)
        particles, velocity = sim.data, sim.velocity
        now = 0.
        for action,shape in (("listen","galaxia"),("record","escuta"),("review","infinito"),
                             ("think","atomo"),("speak","esfera"),("listen","galaxia")):
            before = sim.display()
            sim.set_activity(action,now)
            self.assertEqual(sim.appearance.layout, shape)
            np.testing.assert_array_equal(before,sim.display())
            for i in range(55):
                now += 1/30
                sim.advance(now,action,voice=.8,mic=.6)
            self.assertIs(sim.data,particles)
            self.assertIs(sim.velocity,velocity)
            self.assertGreater(np.abs(before[:,:2]-sim.display()[:,:2]).mean(),.015)

    def test_todos_os_desenhos(self):
        for count in (120,720,4096):
            sim=Swarm(0.,count)
            particles, velocity = sim.data, sim.velocity
            t=0.
            for key in CUES:
                before=sim.display()
                sim.express(extract_expressions("[[UNI:"+key+"]]")[0],t)
                self.assertEqual(sim.appearance.layout,key)
                self.assertIs(sim.data,particles)
                self.assertIs(sim.velocity,velocity)
                np.testing.assert_array_equal(before,sim.display())
                np.testing.assert_array_equal(np.sort(sim.order),np.arange(count))
                for i in range(20):
                    t+=.04
                    sim.advance(t)
                points=sim.display()
                self.assertTrue(np.isfinite(points).all())
                self.assertTrue((points[:,2:4]>0).all())
                self.assertLessEqual(np.max(np.abs(points[:,:2])),1.095)

    def test_emojis_e_fala(self):
        for icon,expected in {**EMOJI,**ASCII}.items():
            line="Oi! "+icon
            specs,visible=extract_expressions(line)
            self.assertEqual([s.layout for s in specs],[expected],icon)
            self.assertEqual(visible,line)
            self.assertEqual(speech_text(line),"Oi!",icon)
            self.assertEqual(speech_text(icon),"",icon)
        for icon in ("❤️","👍🏽","🫶🏽","☺️","⭐️","☹️"):
            self.assertEqual(speech_text("Oi! "+icon),"Oi!")
            self.assertTrue(extract_expressions(icon)[0])

    def test_marcas(self):
        for token,key in (("[[😊]]","sorriso"),("[[UNI:carinho]]","coracao"),
                          ("[[expressão:preocupação]]","preocupado"),("[[calm]]","calma"),
                          ("[[UNI:surpresa]]","surpresa"),("[[UNI:❤️]]","coracao"),
                          ("[[UNI:alegria]]","sorriso"),(":heart:","coracao"),
                          ('[[UNI]]{"layout":"estrela","count":2}[[/UNI]]',"estrela"),
                          ("[[UNI:coração|azul]]","coracao")):
            raw="Boa tarde! "+token
            self.assertEqual(extract_expressions(raw),((Appearance(key),),"Boa tarde!"))
            self.assertEqual(speech_text(raw),"Boa tarde!")
        self.assertEqual(extract_expressions("[[UNI:ideia]]"),((Appearance("ideia"),),""))
        self.assertEqual(extract_expressions("😊❤️")[1],"😊❤️")

    def test_comandos_invalidos_e_texto_normal(self):
        for token in ("[[UNI:azul]]","[[UNI:anel]]","[[UNI:ideia","[[UNI:inventado]]",
                      '[[UNI]]{"points":[[0,0],[1,1]]}[[/UNI]]','[[UNI]]{"layout":"coracao"}',
                      '[[UNI]]{"layout":"desenho","text":"⚡"}[[/UNI]]'):
            self.assertEqual(extract_expressions("Oi! "+token),((),"Oi!"))
            self.assertEqual(speech_text("Oi! "+token),"Oi!")
        for raw in ("Vire um coração vermelho.", "Que alegria!", "x = [[1, 2], [3, 4]]", "Hoje às 12:30."):
            self.assertEqual(extract_expressions(raw),((),raw))

    def test_sequencia_temporaria(self):
        sim=Swarm(0.)
        cues,text=extract_expressions("😊😊 Muito bem! ❤️ [[UNI:carinho]] [[UNI:ideia]]")
        self.assertEqual([s.layout for s in cues],["sorriso","coracao","ideia"])
        sim.express(cues,0)
        for now,key in ((0.,"sorriso"),(1.7,"coracao"),(3.4,"ideia"),(6.6,"esfera")):
            sim.advance(now,"speak",.75)
            self.assertEqual(sim.appearance.layout,key)
        sim.advance(6.7,"listen")
        self.assertEqual(sim.appearance.layout,"galaxia")
        self.assertNotIn("UNI",text)

    def test_interrupcao(self):
        sim=Swarm(0.)
        sim.advance(.1,"speak")
        sim.express(extract_expressions("😄😢💡👌")[0],.1)
        sim.advance(.4,"record")
        self.assertEqual(sim.appearance.layout,"escuta")
        self.assertEqual(sim.cues,[])
        sim.advance(.6,"think")
        self.assertEqual(sim.appearance.layout,"atomo")
        sim.advance(4.2,"idle")
        self.assertEqual(sim.appearance.layout,"galaxia")
        sim.text_reply(4.3)
        sim.advance(4.4,"listen")
        self.assertEqual(sim.appearance.layout,"esfera")
        sim.advance(7.5,"listen")
        self.assertEqual(sim.appearance.layout,"galaxia")

    def test_pulso_de_audio(self):
        ref=EchoReference()
        pcm=(np.sin(np.arange(480)*.2)*7500).astype("<i2").tobytes()
        ref.write(1.,16000,pcm)
        ref.observe_input(pcm,True,1.)
        self.assertGreater(ref.input_level(1.03),.6)
        self.assertEqual(ref.input_level(1.5),0.)
        ref.observe_input(pcm,False,1.)
        self.assertEqual(ref.input_level(1.01),0.)
        sim=Swarm(1.)
        sim.express((Appearance("coracao"),),1.)
        avg=sim.display()[:,2].mean()
        sim.advance(1.02,"speak",ref.voice_level(1.02))
        self.assertGreater(sim.display()[:,2].mean(),avg*1.12)
        self.assertEqual(sim.appearance.layout,"coracao")
        for i in range(40):
            sim.advance(1.05+i*.03,"idle")
        self.assertLess(sim.audio,.001)

    def test_orientacao_do_modelo(self):
        q="Vire um coração azul."
        msgs=chat_messages([],q)
        # A base inicial agora pertence ao usuário. Nenhuma orientação
        # sobre Uni ou expressões deve ser injetada por padrão.
        self.assertEqual(msgs,[{"role":"user","content":q}])

if __name__=="__main__":
    unittest.main(verbosity=2)
