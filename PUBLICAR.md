# Publicar no GitHub

Nome sugerido do repositório: `uni-local-ai`.
Descrição: **Uni — interface desktop de IA local com voz, partículas e conversas interligadas.**

1. Crie um repositório vazio em https://github.com/new. Comece privado se quiser
   revisar a página antes do anúncio; altere para público quando estiver pronto.
2. Copie somente o conteúdo desta pasta de código-fonte. Não adicione modelos,
   runtime, binários, configurações, caches, históricos nem backups locais.
3. Caso utilize Git, na pasta do projeto:

```powershell
git init -b main
git add .
git status --short
git commit -m "Uni 0.1.0-beta: primeira versao publica"
git remote add origin https://github.com/SEU_USUARIO/uni-local-ai.git
git push -u origin main
git tag -a v0.1.0-beta -m "Uni 0.1.0-beta"
git push origin v0.1.0-beta
```

O Git poderá pedir nome e e-mail para o commit. Configure a identidade de sua
própria conta; não use credenciais no código nem adicione tokens ao repositório.
Não execute o push antes de revisar os arquivos que aparecem em git status.

4. No GitHub, abra Releases e crie a release v0.1.0-beta, marcando-a como
   **pre-release**. O GitHub oferece o ZIP do código automaticamente.
5. O pacote independente com runtime, motor e vozes deve ser preparado em uma
   segunda etapa, após a revisão de redistribuição e execução em um Windows
   limpo. Não use para isso o ZIP interno que contém recursos e testes antigos.
6. Assuntos sugeridos: local-ai, gguf, llama-cpp, python, windows, voice-assistant.

Créditos: **Ivanildo Rodrigues da Silva Junior**, criador do Uni e do
[Vida 7 Pilares](https://vida7pilares.com/). A autoria consta no README, na
licença e em Configurações > Sobre o Uni.
