# Uni

**Interface de inteligência artificial local para Windows.**

O Uni conecta modelos de linguagem locais, voz, partículas animadas e conversas interligadas em uma única aplicação desktop. O modelo escolhido mantém sua própria identidade: Uni é o nome da interface, não o nome do modelo.

**Criado por Ivanildo Rodrigues da Silva Junior**, criador também do **[Vida 7 Pilares](https://vida7pilares.com/)**.

Versão pública: **0.1.0-beta** (derivada da versão interna v17). Código do Uni sob licença MIT. [Read in English](README.en.md).

## O que o Uni faz

- Executa modelos de conversa GGUF localmente com o motor llama.cpp, sem exigir Ollama instalado.
- Permite selecionar modelos importados ou copiar pesos compatíveis do cache do Ollama.
- Exibe a geração de texto em streaming e informações de contexto, carregamento e velocidade.
- Mantém sessões e memórias de conversa no computador.
- Reconhece fala pelo microfone, revisa a transcrição e reproduz respostas com voz ajustável. A voz não lê emojis nem blocos de código identificáveis.
- Representa cada IA com partículas animadas que reagem à escuta, ao processamento, à fala e às expressões. A forma padrão é uma galáxia.
- Permite interligar conversas e modelos diferentes, com configurações individuais e áudio opcional.
- Anexa arquivos de texto, código, DOCX e PDF textual (quando a dependência opcional estiver instalada) e salva respostas mediante escolha do usuário.
- Compara configurações de CPU e GPU Vulkan em uma calibração opcional e oferece retorno à CPU quando a GPU falha.

## Requisitos

- Windows 10/11 x64; esta edição beta foi testada no Windows 11.
- Python 3.13 x64 para preparar **esta edição de código-fonte**. Obtenha-o em [python.org](https://www.python.org/downloads/windows/).
- RAM e espaço em disco suficientes para seu modelo GGUF, contexto e recursos de áudio.
- Microfone e saída de som para usar voz. GPU é opcional; aceleração depende de driver Vulkan compatível.

A conversa usa o motor local. A preparação inicial requer internet para instalar dependências e baixar componentes oficiais. Depois da preparação e da importação dos modelos, as funcionalidades locais não precisam de uma conta externa.

## Começar no Windows

1. Extraia ou clone o repositório em uma pasta gravável (não em Program Files).
2. Execute **Preparar-Uni.cmd**. O script cria um ambiente virtual local, instala dependências e baixa o motor oficial e os recursos de áudio a partir das respectivas fontes. Hashes conhecidos são verificados para o motor e os modelos de áudio. Não desativa a segurança do Windows nem altera drivers.
3. Copie um GGUF de um modelo de conversa para `Modelos-IA/`. O repositório não inclui pesos de modelos de linguagem.
4. Execute **Iniciar-Uni.cmd**. Clique na galáxia, selecione seu modelo e converse.

Para preparar somente texto, execute `Preparar-Uni.cmd --sem-audio` pelo terminal. Use `--sem-gpu` para dispensar o download do motor Vulkan. Rode novamente sem essas opções se quiser instalar os recursos adicionais. Para ativar a extração de PDF textual:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-pdf.txt
```

Os downloads opcionais de Kokoro são acionados na tela de ajustes de voz. As vozes instaladas no Windows continuam pertencendo ao sistema.

### Edição portátil

Este repositório contém o código-fonte e a preparação. **Ele não é um executável standalone ou o ZIP portátil completo.** O lançador também aceita uma pasta `runtime/` portátil compatível, mas o pacote público com runtime/binários integrados será disponibilizado separadamente depois da revisão específica de redistribuição e testes em computadores limpos.

## Como utilizar

- **Desempenho:** a conversa não exige calibração. Automático usa o perfil medido, quando disponível, ou CPU padrão. GPU/híbrido sem calibração usa detecção e estimativa.
- **Interligar:** configure as sessões e seus modelos, escolha quem recebe a próxima mensagem, inicie a conversa. O modelo recebe texto, sem instruções de grupo impostas por padrão.
- **Configurações:** a base inicial é editável e permanece vazia se você não tiver definido uma. Em **Sobre o Uni**, estão versão, autoria e créditos.
- **Contexto / métricas:** a capacidade depende do arquivo e da memória do computador. Os contadores são informativos; repetições adjacentes vindas do motor podem ser intencionais.
- **Áudio:** o microfone só é ativado pelo usuário; um reconhecimento de fala pode interromper a leitura. O filtro de código é heurístico e não identifica todas as sintaxes.
- **Arquivos:** anexos compatíveis são convertidos em texto; não há execução automática de código nem leitura ilimitada de arquivos. Ao salvar uma resposta, escolha a localização.

## Privacidade e limites

O Uni 0.1.0-beta inicia com perfil novo em `%LOCALAPPDATA%\Uni`, separado do antigo Nimbo/Uni v17. Conversas, memórias e logs ficam no computador e não são incluídos no repositório. O histórico local não está criptografado. O motor é iniciado no endereço de loopback, protegido por uma chave temporária. Leia [PRIVACIDADE.md](PRIVACIDADE.md).

A beta pode apresentar falhas relacionadas ao hardware, ao driver, à compatibilidade de modelos, à voz e à janela de contexto. Modelos podem gerar texto impreciso, repetitivo ou inadequado. O Uni é uma interface, não um serviço de IA hospedado.

## Desenvolvimento e testes

O código Python fica em `app/`. Para executar os testes locais, após instalar as dependências:

```powershell
.\.venv\Scripts\python.exe scripts\testar.py
```

Os testes usam modelos e áudio simulados quando possível, bancos temporários e a interface Qt sem abrir janelas visíveis. A comparação de amostras WAV externas é pulada quando elas não existem. Testes automatizados não substituem uma conversa real nem uma calibração em diferentes computadores.

Consulte [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md) e [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Licença

Copyright © 2026 **Ivanildo Rodrigues da Silva Junior**. O código e a documentação próprios do Uni estão sob a [licença MIT](LICENSE). Preserve o aviso de copyright e o texto da licença em cópias e partes substanciais.

Motores, bibliotecas e modelos são projetos de terceiros e têm licenças próprias. A MIT do Uni não altera essas condições. Não há afiliação oficial aos fornecedores dos modelos.
