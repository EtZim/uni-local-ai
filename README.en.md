# Uni · Local AI desktop interface

**Created by Ivanildo Rodrigues da Silva Junior**, also the creator of
**[Vida 7 Pilares](https://vida7pilares.com/)**.

Uni 0.1.0-beta is a Windows x64 desktop interface for local GGUF language models.
It offers animated particle avatars, streaming chat, voice input/output,
local session memory, linked conversations with multiple models, file
attachments, context metrics and optional CPU/Vulkan GPU calibration.

Uni does not define the language model's identity. Its initial instruction is
empty by default and can be edited by the user.

## Getting started

1. Install Python 3.13 x64 from [python.org](https://www.python.org/downloads/windows/).
2. Run `Preparar-Uni.cmd` to create a local virtual environment and obtain
   dependencies, the official llama.cpp engine, and audio resources.
   Initial setup requires internet access. No Ollama installation is required.
3. Add a compatible GGUF file to `Modelos-IA/` and run `Iniciar-Uni.cmd`.
4. Select a model and start a conversation. You may use the text-only setup
   option `--sem-audio` and skip Vulkan with `--sem-gpu`.

This is the source edition, not a complete bundled portable executable.
Model weights, third-party binaries, personal conversations and voice samples
are not committed to the repository. The program's beta data directory is
`%LOCALAPPDATA%\Uni`. Voice and hardware features depend on the system and model.

MIT license applies to the original Uni code and documentation. Third-party
components and models have their own licenses. See the [Portuguese README](README.md)
for full instructions and limitations.
