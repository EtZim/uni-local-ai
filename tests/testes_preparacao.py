"""Verifica os limites de tamanho e a validação do motor sem downloads."""
import hashlib
import io
import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from preparar_recursos import copy_bounded, install_engine, file_hash, ENGINES

class PreparationTests(unittest.TestCase):
    def test_limites(self):
        out=io.BytesIO()
        self.assertEqual(copy_bounded(io.BytesIO(b"abc"),out,3),3)
        self.assertEqual(out.getvalue(),b"abc")
        with self.assertRaises(ValueError):
            copy_bounded(io.BytesIO(b"abcd"),io.BytesIO(),3)
    def test_motor_verificado_sem_download(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            target=root/"teste.exe"
            target.write_bytes(b"teste")
            sha=hashlib.sha256(b"teste").hexdigest()
            self.assertEqual(file_hash(target),sha)
            install_engine(root,target.name,"cpu/teste",sha)
            with self.assertRaises(ValueError):
                install_engine(root,target.name,"cpu/teste","0"*64)
            self.assertEqual(target.read_bytes(),b"teste")
    def test_hashes_dos_tres_motores(self):
        self.assertEqual(set(ENGINES),{"llama-base.exe","llama-avx2.exe","llama-vulkan.exe"})
        self.assertTrue(all(len(value[1])==64 and int(value[1],16)>0 for value in ENGINES.values()))

if __name__=="__main__": unittest.main()
