import os,sys,tempfile,unittest,struct
from pathlib import Path
from unittest.mock import patch
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from arquivos import Attachment,read_attachment,compose_message,file_candidates,safe_name
from diagnostico import Telemetry,model_context,context_line
from memorias import MemoryStore

class Tests(unittest.TestCase):
    def test_files(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"dados.csv";p.write_text("nome,valor\nA,42",encoding="utf-8")
            a=read_attachment(p)
            msg=compose_message("Leia",[a]);self.assertIn("A,42",msg);self.assertNotIn(str(p.parent),msg)
            q=Path(d)/"doc.docx"
            with zipfile.ZipFile(q,"w") as z:
                z.writestr("word/document.xml",'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Texto</w:t></w:r></w:p></w:body></w:document>')
            self.assertEqual(read_attachment(q).text,"Texto")
            p.write_bytes(b"a\x00b")
            with self.assertRaises(ValueError):read_attachment(p)
            with self.assertRaises(ValueError):compose_message("",[Attachment("x","a"*100001)])
    def test_save(self):
        items=file_candidates("Aqui\n```python ../teste.py\nprint(1)\n```\n")
        self.assertEqual(items[1][1],"teste.py");self.assertEqual(items[1][2],"print(1)\n")
        self.assertEqual(safe_name("CON.py"),"resposta.txt")
    def test_telemetry(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"m.gguf"
            def st(x):
                b=x.encode();return struct.pack("<Q",len(b))+b
            p.write_bytes(b"GGUF"+struct.pack("<IQQ",3,0,2)+st("general.architecture")+struct.pack("<I",8)+st("qwen")+st("qwen.context_length")+struct.pack("<II",4,32768))
            self.assertEqual(model_context(p),32768)
            obs=[];t=Telemetry(p,"CPU",obs.append)
            t.packet({"choices":[{"delta":{"reasoning_content":"abc"}}],"timings":{"prompt_n":40,"predicted_n":3}})
            t.packet({"choices":[{"delta":{"content":"Oi"}}],"usage":{"prompt_tokens":41,"completion_tokens":9},"timings":{"predicted_per_second":2.2}})
            t.update(force=True,stage="Concluído")
            self.assertEqual(obs[-1]["generated_tokens"],9);self.assertEqual(obs[-1]["prompt_tokens"],41)
            self.assertIn("50 / 6.144",context_line(obs[-1]));self.assertNotIn("abc",str(obs))
    def test_delete_group(self):
        with tempfile.TemporaryDirectory() as d:
            m=MemoryStore(Path(d)/"test.sqlite3");a=m.create();b=m.create()
            ids,g=m.record_group_turn(a,b,"oi","Olá","IA")
            m.delete_group_message(b,g,(a,ids[1]))
            self.assertIsNone(m.message(b,g));self.assertIsNone(m.message(a,ids[1]));self.assertIsNotNone(m.message(a,ids[0]));m.close()
if __name__=="__main__":unittest.main(verbosity=2)
