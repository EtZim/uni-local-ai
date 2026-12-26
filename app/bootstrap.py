"""Inicialização para o Python do ambiente virtual ou runtime portátil."""
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
os.environ["UNI_HOME"] = str(root)
runtime = root / "runtime"
packages = Path(sys.prefix) / "Lib" / "site-packages"
directories = (
    Path(sys.executable).parent,
    runtime,
    runtime / "Scripts",
    packages / "PySide6",
    packages / "shiboken6",
    packages / "sherpa_onnx" / "lib",
    runtime / "Lib" / "site-packages" / "PySide6",
    runtime / "Lib" / "site-packages" / "shiboken6",
    runtime / "Lib" / "site-packages" / "sherpa_onnx" / "lib",
)
handles = [os.add_dll_directory(str(path)) for path in dict.fromkeys(directories)
           if os.name == "nt" and path.is_dir()]

if __name__ == "__main__":
    from mascote import main
    main()
