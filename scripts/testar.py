"""Testes sem modelo de linguagem, microfone aberto ou perfil pessoal."""
from pathlib import Path
import os
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
with tempfile.TemporaryDirectory(prefix="uni-testes-") as folder:
    # Protege o perfil pessoal, inclusive de logs auxiliares.
    os.environ["LOCALAPPDATA"] = folder
    os.environ["UNI_HOME"] = str(ROOT)
    sys.path.insert(0, str(ROOT / "app"))
    suite = unittest.defaultTestLoader.discover(str(ROOT/"tests"), pattern="testes_*.py")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
