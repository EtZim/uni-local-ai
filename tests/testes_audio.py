"""Verificações locais da fala e transcrição. Não abrem microfone nem alto-falante."""
from pathlib import Path
import json
import os
import sys
import threading
import unittest
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app"))
os.environ["UNI_HOME"] = str(ROOT)
from audio_local import (Dictation, EchoReference, PAUSE_CHOICES, VOICE_SAMPLE, RATE, KOKORO,
                         VoiceOutput, voice_profile, voice_defaults, reviewed_or_original,
                         review_chunks, join_review, speech_text)

SILENCE = bytes(960)
WAVE = np.sin(np.arange(480)*.1)
NOISE = (WAVE*720).astype("<i2").tobytes()


class Decoder:
    def __init__(self):
        self.text="preciso trabalhar"

    def AcceptWaveform(self, pcm):
        return False

    def PartialResult(self):
        return json.dumps({"partial":self.text})

    def FinalResult(self):
        return json.dumps({"text":self.text})


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.decoder=Decoder()
        self.events=[]
        self.capture=Dictation(lambda:self.decoder, lambda event,val:self.events.append((event,val)))

    def feed(self,n,mode):
        for i in range(n):
            if mode=="speech":
                data=(WAVE*(180+1800*(i%9)/9)).astype("<i2").tobytes()
            elif mode=="noise":
                data=NOISE
            else:
                data=SILENCE
            self.capture.accept(data, mode!="silence", False)

    def finals(self):
        return [v for k,v in self.events if k=="final"]

    def test_respirar_e_continuar(self):
        for ms in PAUSE_CHOICES:
            self.events.clear()
            self.capture.pause_ms=ms
            self.decoder.text="preciso trabalhar"
            self.feed(32,"speech")
            self.feed(ms//30-2,"silence")
            self.assertFalse(self.finals())
            self.decoder.text+=" amanhã cedo"
            self.feed(31,"speech")
            self.feed(ms//30+4,"silence")
            self.assertEqual(len(self.finals()),1)
            self.assertEqual(self.finals()[0][0],self.decoder.text)

    def test_frase_incompleta(self):
        self.decoder.text="eu queria saber se"
        self.feed(32,"speech")
        self.feed(77,"silence")
        self.assertFalse(self.finals())
        self.feed(18,"silence")
        self.assertEqual(len(self.finals()),1)

    def test_vozes_longas_nao_separam_envio(self):
        self.feed(1230,"speech")
        self.assertFalse(self.finals())
        self.feed(74,"silence")
        self.assertEqual(len(self.finals()),1)
        self.assertGreater(len(self.finals()[0][1]),RATE*2*35)

    def test_fundo_estavel_nao_mantem_escuta(self):
        self.feed(48,"speech")
        self.feed(110,"noise")
        self.assertEqual(len(self.finals()),1)

    def test_sem_palavras_nao_interrompe(self):
        self.decoder.text=""
        self.feed(230,"noise")
        self.feed(90,"silence")
        self.assertFalse(self.events)

    def test_janelas_de_revisao(self):
        pcm=np.zeros(72*RATE,dtype="<i2")
        parts=list(review_chunks(pcm.tobytes()))
        self.assertGreater(len(parts),2)
        self.assertTrue(all(len(s)<=27*RATE for s,_ in parts))
        self.assertEqual(sum(len(s) for s,_ in parts),len(pcm))
        self.assertTrue(all(not overlap for _,overlap in parts))
        steady=np.tile(np.array([1200,-1200],dtype="<i2"),16*RATE)
        parts=list(review_chunks(steady.tobytes()))
        self.assertTrue(parts[1][1])
        self.assertEqual(join_review("vou falar amanhã","Falar amanhã sobre isso",True),
                         "vou falar amanhã sobre isso")
        self.assertEqual(join_review("sim","sim",False),"sim sim")

    def test_nao_perde_final_da_frase(self):
        original="preciso saber o valor da viagem de amanhã"
        for review in ("Preciso saber o valor.",None,"", "Preciso saber o valor da viagem"):
            self.assertEqual(reviewed_or_original(original,review),original)
        fixed="Preciso saber o valor da viagem de amanhã."
        self.assertEqual(reviewed_or_original(original,fixed),fixed)

    @unittest.skipUnless(all((ROOT/"Amostras"/(name+".wav")).is_file()
                         for name in ("Faber","Maria","Daniel","Dora","Alex","Santa")),
                         "Amostras de voz são externas e não acompanham o repositório público.")
    def test_seis_amostras(self):
        out=VoiceOutput(EchoReference())
        samples=[]
        for key in ["faber","win:Maria","win:Daniel",*KOKORO]:
            profile=voice_defaults(key)
            bundle=list(out.render(VOICE_SAMPLE,profile,threading.Event(),demo=True))
            self.assertEqual(len(bundle),1)
            pcm,rate=bundle[0]
            self.assertGreater(len(pcm),4*rate)
            self.assertGreater(np.abs(np.frombuffer(pcm,dtype="<i2")).max(),1000)
            self.assertNotIn(pcm,samples)
            samples.append(pcm)
            self.assertIsNone(out.sample("Outra frase",profile))
            self.assertIsNone(out.sample(VOICE_SAMPLE,voice_profile(key,pitch=-35)))

    def test_ajustes_por_voz(self):
        for key in ["win:Daniel","win:Maria","faber",*KOKORO]:
            self.assertEqual(voice_profile(key),voice_defaults(key))
            profile=voice_profile(key,speed=500,pitch=70,timbre=-500,volume=-50)
            self.assertEqual((profile.speed,profile.pitch,profile.timbre,profile.volume),(115,50,-40,0))
        self.assertEqual(speech_text("Tudo certo! 😊 [[UNI:feliz]]"),"Tudo certo!")

if __name__=="__main__":
    unittest.main(verbosity=2)
