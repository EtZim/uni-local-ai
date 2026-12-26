# Privacidade e dados do Uni

O Uni é uma aplicação local. Esta edição não implementa conta, publicidade,
telemetria remota de conversas ou API de modelos em nuvem.

- Conversas e memórias: banco SQLite em `%LOCALAPPDATA%\Uni\conversas.sqlite3`.
  O arquivo contém texto em formato legível por quem tiver acesso ao perfil.
- Logs de diagnóstico: `%LOCALAPPDATA%\Uni\logs\motor-offline.log`.
  Podem conter caminhos, nomes de modelos e mensagens técnicas do motor.
  Revise os logs antes de compartilhar um relato de erro.
- Configurações da interface: QSettings, organização Uni, aplicativo Desktop.
- Modelos GGUF importados: pasta `Modelos-IA/`; o aplicativo pode copiar modelos
  do cache Ollama quando você solicita.
- Áudio: o microfone é ativado quando o usuário o liga. A transcrição é processada
  pelos recursos locais Vosk/Whisper. Buffers são utilizados para captura, revisão
  e reprodução; o Uni mantém o texto reconhecido no histórico da conversa.
- Anexos: arquivos selecionados são convertidos em texto e enviados ao modelo
  local como parte da mensagem; seu conteúdo pode permanecer no histórico.
- Rede: a etapa de preparação baixa dependências, o motor e recursos de áudio de
  servidores de terceiros. O download opcional das vozes Kokoro também usa rede.
  O servidor de conversa é local (127.0.0.1, chave aleatória por execução); o
  motor é chamado em modo offline. Ao abrir o link Vida 7 Pilares, o navegador
  realiza a navegação normalmente.

O Uni não criptografa automaticamente o histórico e não oferece proteção contra
outros processos com acesso ao perfil do usuário. Para excluir dados, use os
controles de exclusão das conversas e memórias; também é possível fechar o Uni e
remover os seus dados locais, sabendo que a exclusão é permanente.

Não publique bancos, logs, chaves, arquivos pessoais ou pesos privados no GitHub.
