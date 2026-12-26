@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
echo Uni 0.1.0-beta - preparacao da versao de codigo-fonte
echo Este processo baixa dependencias, o motor oficial e, por padrao, os modelos de audio.
echo Nao instala drivers, nao precisa do Ollama e nao modifica protecoes do Windows.
if not exist ".venv\Scripts\python.exe" (
    py -3.13 -c "import struct,sys; assert sys.version_info[:2]==(3,13) and struct.calcsize('P')==8" >nul 2>&1
    if errorlevel 1 (
        echo Instale Python 3.13 x64 de python.org, com o Python Launcher, e tente novamente.
        goto :falha
    )
    py -3.13 -m venv .venv
    if errorlevel 1 goto :falha
)
".venv\Scripts\python.exe" -c "import struct,sys; assert sys.version_info[:2]==(3,13) and struct.calcsize('P')==8"
if errorlevel 1 goto :falha
".venv\Scripts\python.exe" -m pip install --require-virtualenv -r requirements.txt
if errorlevel 1 goto :falha
".venv\Scripts\python.exe" scripts\preparar_recursos.py %*
if errorlevel 1 goto :falha
echo.
echo Preparacao concluida. Copie um GGUF para Modelos-IA e abra Iniciar-Uni.cmd.
pause
exit /b 0
:falha
echo.
echo Preparacao nao concluida. Confira a mensagem acima e tente novamente.
pause
exit /b 1
