"""Testes da seleção de CPU/GPU com saída simulada; não exigem uma GPU."""
from dataclasses import asdict
from pathlib import Path
import json
import struct
import sys
import tempfile
import threading
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from desempenho import (Profile, Device, Performance, parse_bench, parse_devices,
                         gpu_candidates, layer_count, make_result, PROMPT_TOKENS, GEN_TOKENS)


class TesteDesempenho(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.model = self.root/"modelo.gguf"
        key=b"qwen35.block_count"
        self.model.write_bytes(b"GGUF"+struct.pack("<IQQQ",3,0,1,len(key))+key+struct.pack("<II",4,32))
        self.cpu=self.root/"llama-avx2.exe"
        self.gpu=self.root/"llama-vulkan.exe"
        self.cpu.touch()
        self.gpu.touch()
        self.calls=[]
        self.manager=Performance(self.root,self.root/"cache.json",lambda:self.cpu,self.gpu,self.fake_run)
        self.manager.physical,self.manager.logical=4,8
        self.manager.hardware=()

    def fake_run(self,args,cancel,timeout,env,measure=None):
        self.calls.append(args)
        if "--list-devices" in args:
            return 0,"  Vulkan0: Radeon 520 (2048 MiB, 1900 MiB free)","",False
        t=int(args[args.index("--threads")+1])
        gpu="--device" in args
        speeds=(18,8) if gpu else (t*2,t)
        Path(args[args.index("--output")+1]).write_text("User:\nTest\n\nAssistant:\nResposta.",encoding="utf-8")
        measure.update(seconds=32/speeds[1]+100/speeds[0],first=100/speeds[0],ram_mib=1024)
        return 0,f"[ Prompt: {speeds[0]} t/s | Generation: {speeds[1]} t/s ]","",False

    def test_parse_bench(self):
        output=json.dumps([{"avg_ts":2,"n_prompt":PROMPT_TOKENS,"n_gen":0},
                           {"avg_ts":3,"n_prompt":0,"n_gen":GEN_TOKENS}])
        self.assertEqual(parse_bench(output),(2,3))
        self.assertIsNone(parse_bench(output[:-5]))
        self.assertIsNone(parse_bench("[]"))

    def test_detection(self):
        p=parse_devices("Available devices:\n  Vulkan0: Radeon (TM) 520 (2048 MiB, 1732 MiB free)","1")[0]
        self.assertEqual(p.name,"Radeon (TM) 520")
        self.assertEqual((p.memory_mib,p.free_mib,p.visible),(2048,1732,"1"))
        self.assertEqual(layer_count(self.model),32)
        self.assertTrue(gpu_candidates(p,self.model))
        self.assertFalse(gpu_candidates(Device("Vulkan0","GPU",512,300),self.model))

    def test_threads(self):
        rows=[dict(make_result(Profile(4,4),(12,6)),seconds=9.0),
              dict(make_result(Profile(8,8),(24,5)),seconds=10.0),
              dict(make_result(Profile(4,8,batch=256),(24,6)),seconds=7.0)]
        report={"results":rows}
        p=self.manager.choose(report,"auto",0)
        self.assertEqual((p.threads,p.batch_threads,p.batch),(4,8,256))
        self.assertEqual(self.manager.choose(report,"cpu",8),Profile(8,8,batch=256))
        self.assertIn("--threads-batch",p.cli_args())

    def test_modes_and_fallback(self):
        cpu=make_result(Profile(8,8),(20,6))
        slow=make_result(Profile(4,4,"Vulkan0",6,"Radeon","1"),(14,4))
        fast=make_result(Profile(4,4,"Vulkan0",999,"Intel","0"),(35,11))
        report={"results":[cpu,slow,fast],"gpu_checked":True}
        self.assertEqual(self.manager.choose(report,"auto",0).gpu_name,"Intel")
        self.assertEqual(self.manager.choose(report,"cpu",0).layers,0)
        self.assertEqual(self.manager.choose(report,"hybrid",0).gpu_name,"Radeon")
        self.assertEqual(self.manager.choose(report,"gpu",0).layers,999)
        self.manager.save(self.model,report)
        fallback=self.manager.fallback(self.model,Profile(**fast["profile"]),Exception("driver"))
        self.assertEqual(fallback.layers,0)
        self.assertEqual(len(self.manager.report(self.model)["results"]),2)
        self.assertIn("Radeon",str(self.manager.report(self.model)))

    def test_cache_and_cancel(self):
        cancel=threading.Event()
        report=self.manager.calibrate(self.model,cancel)
        self.assertTrue(report["gpu_checked"])
        calls=len(self.calls)
        self.manager.resolve(self.model,cancel)
        self.assertEqual(len(self.calls),calls)
        cancel.set()
        self.assertIsNone(self.manager.calibrate(self.model,cancel,retry=True))
        self.assertEqual(len(self.calls),calls)
        self.model.write_bytes(self.model.read_bytes()+b"x")
        self.assertIsNone(self.manager.report(self.model))

    def test_environment_and_cpu_manual(self):
        p=Profile(4,8,"Vulkan0",6,"Radeon","1")
        self.assertEqual(p.environment()["GGML_VK_VISIBLE_DEVICES"],"1")
        self.assertIn("--no-kv-offload",p.cli_args())
        self.manager.configure("cpu",8)
        self.assertEqual(self.manager.resolve(self.model,threading.Event()),Profile(8,8))
        self.assertFalse(self.calls)

    def test_conversa_nunca_calibra_automaticamente(self):
        self.manager.calibrate=lambda *a,**k:self.fail("Calibração deve ser explícita")
        for mode in ("auto","cpu"):
            self.manager.configure(mode,0)
            self.assertFalse(self.manager.resolve(self.model,threading.Event()).device)
        self.assertFalse(self.calls)
        for mode in ("gpu","hybrid"):
            self.manager.configure(mode,0)
            p=self.manager.resolve(self.model,threading.Event())
            self.assertTrue(p.device)
            if mode=="hybrid":self.assertLess(p.layers,999)
        self.assertTrue(self.calls)
        self.assertTrue(all("--list-devices" in call for call in self.calls))
        self.assertIsNone(self.manager.report(self.model))

    def test_all_vendors_and_duplicate_gpu_names(self):
        original=self.manager.run
        def run(args,cancel,timeout,env,measure=None):
            if "--list-devices" in args:
                return 0,"Vulkan0: AMD Radeon (8192 MiB, 7000 MiB free)\nVulkan1: NVIDIA GeForce (12288 MiB, 10000 MiB free)\nVulkan2: Intel Arc (8192 MiB, 6500 MiB free)\nVulkan3: AMD Radeon (8192 MiB, 7000 MiB free)\nVulkan4: llvmpipe (8192 MiB, 8000 MiB free)","",False
            return original(args,cancel,timeout,env,measure)
        self.manager.run=run
        report=self.manager.calibrate(self.model,threading.Event())
        self.assertEqual({row["profile"]["device"] for row in report["results"] if row["profile"]["device"]},
                         {"Vulkan0","Vulkan1","Vulkan2","Vulkan3"})
        self.assertEqual(len(report["devices"]),4)
        self.assertTrue(all(p["profile"]["batch"] in (128,256,512) for p in report["results"]))
        self.assertTrue(Profile(4,4,"Vulkan0",1,"GPU","7").valid(8))
        before=self.manager.key(self.model)
        self.manager.hardware=(("new_gpu","AMD","PCI","driver2"),)
        self.assertNotEqual(before,self.manager.key(self.model))
    def test_gpu_without_measurable_cpu(self):
        original=self.manager.run
        def run(args,cancel,timeout,env,measure=None):
            if "--list-devices" not in args and "--device" not in args:return 1,"","CPU failed",False
            return original(args,cancel,timeout,env,measure)
        self.manager.run=run
        report=self.manager.calibrate(self.model,threading.Event())
        self.assertTrue(report["results"])
        self.assertTrue(self.manager.choose(report,"auto",0).device)
        self.assertIsNotNone(self.manager.report(self.model))
    def test_isolated_recovery_multiple_indices(self):
        def run(args,cancel,timeout,env,measure=None):
            visible=env.get("GGML_VK_VISIBLE_DEVICES","")
            if visible in ("0","1","2"):
                return 0,"Vulkan0: GPU "+visible+" (4096 MiB, 3900 MiB free)","",False
            return 1,"","",False
        self.manager.run=run
        devices,_=self.manager.probe(threading.Event(),lambda _:None,True)
        self.assertEqual({d.visible for d in devices},{"0","1","2"})
    def test_real_calibration(self):
        report=self.manager.calibrate(self.model,threading.Event())
        self.assertEqual(report["method"],"universal-v3")
        self.assertTrue(all(row["seconds"]>0 for row in report["results"]))
        self.assertTrue(any(row["samples"]==2 for row in report["results"]))
        self.assertTrue(any(row["profile"]["batch"]==512 for row in report["results"]))
        self.assertTrue(any("--ctx-size" in call for call in self.calls))
        self.assertIn("Total",self.manager.details(self.model))


if __name__=="__main__":
    unittest.main()
