"""Testes de orçamento de memória, GGUF e retentativa segura."""
import sys,struct,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from contexto import (MIB,Memory,metadata,declared_context,plan_context,bytes_per_token,
                      smaller_context,allocated_context,allocation_failure,weights_size)
GIB=1024*MIB

class Tests(unittest.TestCase):
    def setUp(self):
        self.m={"context_length":32768,"block_count":32,"embedding_length":4096,
                "attention.head_count":32,"attention.head_count_kv":8,
                "attention.key_length":128,"attention.value_length":128}
    def test_gguf_real_format(self):
        def st(x):
            b=x.encode();return struct.pack("<Q",len(b))+b
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"a.gguf"
            kv=[st("general.architecture")+struct.pack("<I",8)+st("qwen2")]
            for k,v in self.m.items():kv.append(st("qwen2."+k)+struct.pack("<II",4,v))
            kv.append(st("tokenizer.ggml.tokens")+struct.pack("<IIQ",9,8,2)+st("um")+st("dois"))
            p.write_bytes(b"GGUF"+struct.pack("<IQQ",3,0,len(kv))+b"".join(kv))
            self.assertEqual(metadata(p),self.m)
            self.assertEqual(declared_context(metadata(p)),32768)
            self.assertEqual(weights_size(p),p.stat().st_size)
    def test_limits(self):
        large=plan_context(self.m,Memory(128*GIB,100*GIB,200*GIB),3*GIB)
        medium=plan_context(self.m,Memory(16*GIB,10*GIB,30*GIB),3*GIB)
        low=plan_context(self.m,Memory(16*GIB,3*GIB,20*GIB),3*GIB)
        very_low=plan_context(self.m,Memory(16*GIB,400*MIB,1*GIB),3*GIB)
        self.assertEqual(large.size,32768)
        self.assertLessEqual(medium.size,large.size)
        self.assertLessEqual(low.size,medium.size)
        self.assertLessEqual(low.size,6144)
        self.assertEqual(very_low.size,512)
        self.assertGreater(bytes_per_token(self.m),0)
    def test_exact_declared_and_unknown(self):
        m=dict(self.m,context_length=2000)
        self.assertEqual(plan_context(m,Memory(64*GIB,48*GIB),3*GIB).size,2000)
        self.assertEqual(plan_context(m,None,None).size,2000)
        self.assertEqual(plan_context({},None,None).size,6144)
    def test_slower_safety_and_commit_limit(self):
        m=dict(self.m,context_length=262144)
        p=plan_context(m,Memory(64*GIB,40*GIB,40*GIB),4*GIB)
        q=plan_context(m,Memory(64*GIB,40*GIB,3*GIB),4*GIB)
        self.assertGreater(p.size,6144);self.assertLess(q.size,p.size)
        self.assertLessEqual(p.size,m["context_length"])
        reduced=smaller_context(p)
        self.assertLess(reduced.size,p.size);self.assertEqual(reduced.retries,1)
        self.assertEqual(reduced.declared,p.declared)
        for _ in range(30):
            if smaller_context(reduced) is None:break
            reduced=smaller_context(reduced)
        self.assertEqual(reduced.size,512);self.assertIsNone(smaller_context(reduced))
    def test_actual_and_oom(self):
        self.assertEqual(allocated_context("n_ctx_seq = 8192\nsrv initializing, n_slots = 1, n_ctx_slot = 8192"),8192)
        self.assertIsNone(allocated_context("n_ctx_train = 32768"))
        self.assertTrue(allocation_failure("failed to allocate KV buffer"))
        self.assertTrue(allocation_failure("",0xC0000017))
        self.assertFalse(allocation_failure("model file not found",0xC000001D))
    def test_split_size(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"Model-00001-of-00002.gguf";b=Path(d)/"Model-00002-of-00002.gguf"
            a.write_bytes(b"abc");b.write_bytes(b"defg")
            self.assertEqual(weights_size(a),7)
            b.unlink();self.assertIsNone(weights_size(a))
if __name__=="__main__":unittest.main(verbosity=2)
