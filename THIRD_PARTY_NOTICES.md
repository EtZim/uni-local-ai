# Componentes de terceiros

O Uni é a interface criada por Ivanildo Rodrigues da Silva Junior. A licença MIT
na raiz cobre o código e a documentação próprios do projeto, não os componentes
externos, os pesos de GGUF nem as vozes.

Esta edição de código-fonte não redistribui executáveis, bibliotecas Python
compiladas, pesos dos modelos ou gravações de voz de terceiros. O instalador de
recursos consulta as fontes oficiais abaixo. As licenças, avisos e regras de uso
de cada download continuam aplicáveis; consulte o pacote e a documentação de origem.

| Componente | Origem e documentação |
|---|---|
| Motor llama.cpp (llama.app b13219) | https://github.com/ggml-org/llama.cpp/tree/b13219 e https://github.com/ggml-org/llama-install.sh |
| Python | https://www.python.org/ |
| Qt for Python / PySide6 / shiboken6 | https://www.qt.io/qt-for-python |
| NumPy | https://numpy.org/ |
| sounddevice | https://github.com/spatialaudio/python-sounddevice |
| Vosk | https://github.com/alphacep/vosk-api e https://alphacephei.com/vosk/models |
| sherpa-onnx | https://github.com/k2-fsa/sherpa-onnx |
| Whisper base, conversão sherpa-onnx | https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base |
| Piper (pt_BR-faber-medium) | https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models; consulte o MODEL_CARD do pacote |
| Kokoro, opcional | https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models e https://huggingface.co/hexgrad/Kokoro-82M |
| WebRTC VAD/APM wrappers | https://pypi.org/project/webrtcvad-wheels/ e https://pypi.org/project/pywebrtc-audio/ |
| zstandard (preparação) | https://pypi.org/project/zstandard/ |
| pypdf (opcional) | https://pypdf.readthedocs.io/ |
| Vozes Windows | Windows.Media.SpeechSynthesis; os modelos instalados no sistema não são incluídos |
| Unicode | Dados de propriedades de emoji; aviso em Licencas/Unicode-LICENSE.txt |

As informações de origem e os três hashes SHA-256 dos executáveis validados
no desenvolvimento estão em `motor-assinado/Origem.txt`. O script de instalação
usa os mesmos hashes para verificar o conteúdo descompactado.

Os arquivos de aviso preservados em `Licencas/` são referências de atribuição,
não uma declaração de que todos os pacotes externos estejam sob MIT. Antes de
distribuir um ZIP contendo o runtime, o motor, Qt e modelos de áudio, revisar
separadamente as licenças, os avisos e as obrigações de redistribuição de todos
os arquivos efetivamente incluídos. As dependências transitivas instaladas pelo
pip mantêm os seus próprios metadados e condições.
