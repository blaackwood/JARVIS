# JARVIS

<p align="center">
  <img src="docs/media/social-preview.png" alt="JARVIS: seu assistente de IA para desktop" width="100%">
</p>

<p align="center">
  <a href="https://github.com/blaackwood/JARVIS/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/blaackwood/JARVIS?color=8f76ff"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-8f76ff"></a>
  <img alt="Platform: Windows + macOS" src="https://img.shields.io/badge/platform-Windows%20%2B%20macOS-0078d4">
  <img alt="Voice: Gemini Live" src="https://img.shields.io/badge/voice-Gemini%20Live-4285f4">
</p>

<p align="center"><strong>Um JARVIS de verdade no seu desktop: voz ao vivo, controle do computador e aulas 3D sobre qualquer assunto.</strong></p>

**Windows 10/11 · 64 bits · v0.3.1**

**[⬇ Baixar instalador do JARVIS](https://github.com/blaackwood/JARVIS/releases/latest/download/JARVIS-Setup.exe)** · [Ver todas as versões](https://github.com/blaackwood/JARVIS/releases)

Criado por [blaackwood](https://github.com/blaackwood).

## macOS (v0.3.1)

O JARVIS suporta macOS 14.4 ou superior, tanto em Apple Silicon quanto em Intel.
Baixe o DMG correspondente ao seu Mac:

- Apple Silicon (arm64): [Baixar JARVIS-0.3.1-macOS-arm64.dmg](https://github.com/blaackwood/JARVIS/releases/download/v0.3.1/JARVIS-0.3.1-macOS-arm64.dmg)
- Intel (x86_64): [Baixar JARVIS-0.3.1-macOS-x86_64.dmg](https://github.com/blaackwood/JARVIS/releases/download/v0.3.1/JARVIS-0.3.1-macOS-x86_64.dmg)

Abra o DMG e arraste JARVIS.app para Aplicativos. O aplicativo é assinado ad hoc,
mas ainda não foi notarizado pela Apple; o macOS pode exibir um aviso na primeira
abertura. Depois dessa instalação inicial, as atualizações estáveis podem ser
aplicadas pelo próprio JARVIS.



O instalador para Windows já inclui o runtime e as dependências do aplicativo. Você **não precisa instalar Python ou Git** para usar esta versão.

> **O Windows pode exibir um aviso do SmartScreen.** O instalador ainda não é assinado digitalmente.
> Baixe-o somente pela página de Releases deste repositório, escolha
> **Mais informações → Executar assim mesmo** e, se quiser, confira o arquivo com
> `Get-FileHash .\JARVIS-Setup.exe -Algorithm SHA256` comparando com o
> `JARVIS-Setup.exe.sha256` publicado na release.

English: [README.md](README.md)

O JARVIS é um assistente de desktop com interface holográfica, conversa por
voz em tempo real, controle do computador e navegador, ferramentas
especializadas, fluxos de programação, memória persistente, tarefas agendadas,
aulas visuais e integrações remotas opcionais.

O motor principal de conversa é o Google Gemini Live. Cada instalação precisa
ser configurada com a chave de API Gemini do próprio usuário. Nenhuma chave
do desenvolvedor, memória pessoal, histórico de conversas ou configuração
privada da instalação original é distribuída.

## Idioma do JARVIS

Uma instalação nova começa em **English (US)**. Para mudar, abra
**Configurações → Identidade → Idioma do JARVIS** e selecione **Português
(Brasil)**. A escolha fica salva localmente nesta instalação e controla a
interface, as respostas do assistente, a saudação inicial, o idioma de fala do
Gemini Live e a narração das aulas visuais. Ela não depende do idioma de
exibição do Windows. No momento, estão incluídos inglês dos EUA e português do
Brasil; a estrutura permite acrescentar outras traduções.

## Baixo consumo em segundo plano

O JARVIS foi projetado para manter baixo impacto quando a interface principal está ociosa ou hibernada. No Windows, a espera pela palavra de ativação fica isolada em um processo opcional em segundo plano, permitindo que a interface completa hiberne sem permanecer residente. O código-fonte também inclui um listener nativo em C++ para compilações locais. Em uma medição pontual no Gerenciador de Tarefas, esse binário de desenvolvimento, JarvisWakeNative.exe, apresentou **0,8% de CPU e 21,4 MB de RAM**. O instalador público distribui o listener Python separado JARVIS-Wake.exe; portanto, essa captura não é um benchmark do listener empacotado nem do aplicativo inteiro. O consumo real varia conforme hardware, drivers, atividade de áudio, módulos habilitados e tarefas em execução. A proposta é permitir que o JARVIS conviva bem com jogos, streaming e outras atividades pesadas em primeiro plano.

## Veja em ação

<p align="center">
  <img src="docs/media/screenshot-main.png" alt="Interface atualizada do JARVIS com o núcleo holográfico da galáxia" width="80%">
</p>

<p align="center">
  <img src="docs/media/screenshot-controls.png" alt="Controles rápidos do JARVIS" width="49%">
  <img src="docs/media/screenshot-settings.png" alt="Configurações do sistema JARVIS" width="49%">
</p>

<p align="center"><em>A interface atualizada, os controles rápidos e a central de configurações.</em></p>

<p align="center">
  <img src="docs/media/demo-solar-system.gif" alt="Aula 3D do sistema solar no JARVIS" width="49%">
  <img src="docs/media/demo-atom.gif" alt="Aula 3D da estrutura do átomo no JARVIS" width="49%">
</p>

<p align="center"><em>As aulas 3D acima foram capturadas do renderizador visual do próprio JARVIS
(cenas do sistema solar e do átomo), sem áudio. Arraste para girar e use ESC para limpar.
Um vídeo de demonstração com narração por voz será adicionado.</em></p>

## Requisitos

- Windows 10 ou 11, 64 bits.
- Conexão com a internet e uma chave Gemini própria para a conversa por voz.
- Microfone e alto-falantes/fones para usar voz.
- O avatar holográfico básico é renderizado por software e não exige GPU
  dedicada. O desempenho de experiências 3D avançadas depende do hardware e
  dos drivers gráficos.
- O Chromium Headless Shell usado pelo QA de páginas já vem no instalador.
  Para o controle interativo de navegação, tenha Chrome, Edge ou Firefox
  instalado no Windows.
- Ainda não há um mínimo de RAM oficialmente validado; não queremos publicar
  um número sem testes de compatibilidade que o sustentem.

O instalador do Windows continua disponível para Windows 10/11 x64. Para macOS 14.4 ou superior, use os DMGs listados acima. O Linux continua com instalação pelo código-fonte, descrita em INSTALLATION.md.

## Instalação no Windows

1. Baixe JARVIS-Setup.exe pelo link no topo desta página.
2. Execute o instalador. Ele instala o JARVIS na pasta do seu usuário, sem
   exigir privilégios de administrador.
3. Ao terminar, inicie o JARVIS pelo atalho criado.
4. Na primeira abertura, informe sua chave Gemini pessoal e valide-a.

### Atualizações automáticas

A partir da versão **0.3.1**, as versões instaladas para Windows e macOS
verificam novas versões estáveis em segundo plano e oferecem a atualização
pelo menu do JARVIS na bandeja do sistema ou barra de menus. O aplicativo baixa
o pacote oficial da plataforma, verifica o SHA-256 e pede sua aprovação antes
de instalar e reiniciar.

No Windows, o Inno Setup atualiza a instalação existente do usuário. No macOS,
o JARVIS substitui o próprio pacote do aplicativo depois de fechar; quando ele
está em **/Applications**, o macOS pode solicitar autorização de administrador.
Memória, credenciais e configurações locais são preservadas nas duas plataformas.

Quem usa Windows 0.3.0 já pode atualizar pelo próprio JARVIS. Quem ainda usa
0.2.1 ou anterior precisa instalar a nova versão manualmente uma última vez.
No macOS, usuários da 0.2.1 precisam instalar a 0.3.1 manualmente uma vez; as
próximas atualizações estáveis poderão ser feitas dentro do próprio JARVIS.

Crie ou gerencie sua chave no
[Google AI Studio](https://aistudio.google.com/apikey). O JARVIS só libera a
interface principal depois que a chave é aceita pelo Google.

O instalador não ativa a escuta por palavra-chave nem configura o JARVIS para
iniciar com o Windows. Essas opções permanecem sob controle do usuário nas
configurações do aplicativo.

## O que o JARVIS faz

- **Voz e conversa:** conversas ao vivo, respostas faladas, seleção de voz e
  dispositivos de áudio, push-to-talk global, controle do microfone e ativação
  opcional por palavra-chave local. No macOS, o acesso global ao teclado exige a permissão Monitoramento de Entrada.
  Se Control+Space estiver configurado para trocar a fonte de entrada, altere esse atalho em Teclado → Atalhos de Teclado → Fontes de Entrada.
- **Desenhar para perguntar:** segure Control+Shift, circule qualquer área da área de trabalho, fale e solte para enviar a região exata ao JARVIS; funciona no Windows e no macOS (no Mac também exige Monitoramento de Entrada e Gravação da Tela).
- **Controle do computador:** inspeção da janela ativa, interação com
  controles acessíveis, mouse e teclado, captura de tela, gerenciamento de
  janelas e marcações visuais na área de trabalho.
- **Arquivos:** abrir, ler, pesquisar, criar, mover, copiar, renomear e excluir
  arquivos; analisar arquivos selecionados ou arrastados para o JARVIS.
- **Navegação:** abrir e controlar páginas, pesquisar na web, clicar, digitar,
  rolar, ler conteúdo, gerenciar abas e consultar clima e voos.
- **Programação:** explicar, editar e criar código, trabalhar em projetos
  existentes com agentes e executar verificações.
- **Memória e organização:** histórico local de conversas, memória semântica,
  contexto de projetos, lembretes, rotinas, sessões de foco e tarefas em
  segundo plano. A gravação é atômica e conta com backup/quarentena para
  recuperação; consulte [integridade e recuperação da memória](docs/memory-integrity.md).
- **Missões autônomas:** o Mission Commander transforma um objetivo em etapas,
  executa tarefas autorizadas, salva checkpoints e informa o que foi verificado
  ou ficou bloqueado.
- **Percepção e proatividade:** snapshots sob demanda do sistema, processos,
  janelas e controles da tela; análise visual pontual quando solicitada, sem
  gravação contínua; monitoramentos opt-in de CPU, memória, disco, processos e
  Home Assistant e saúde integrada do ecossistema MQTT/Home Assistant. Um alerta pode iniciar uma missão definida pelo usuário.
- **Casa inteligente:** integrações opcionais com Home Assistant e MQTT para descobrir
  dispositivos, diagnosticar broker, telemetria MQTT, disponibilidade LWT, heartbeat e entidades Home Assistant, detectar indisponibilidade e leituras inválidas, organizar
  aparelhos por cômodo e andar, controlar grupos com prévia dos alvos e monitorar ESP32/Raspberry Pi via MQTT, além de
  ar-condicionado (temperatura, modos HVAC/ventilação/oscilação e presets),
  luzes, interruptores, mídia e ventiladores. Dispositivos
  Echo compatíveis podem receber avisos falados pelo JARVIS; o Home Assistant
  também pode compartilhar aparelhos selecionados com a Alexa. Controles físicos
  e anúncios exigem confirmação explícita no HUD. Consulte o
  [guia de climatização, cômodos e Alexa](docs/smart-home-climate-alexa.md).
- **Aulas visuais:** cenas holográficas 3D, diagramas, aulas guiadas e três
  ferramentas distintas para xadrez: assistente, treinador e professor.
- **Extensões:** Skills de terceiros com suas próprias licenças, provedores,
  GitHub, Cloudflare, painel remoto e agente desktop.

A lista completa das ferramentas está em FEATURES.md. A origem e a licença
de cada Skill estão em SKILLS.md.

### Permissões de entrada no macOS

Para usar o push-to-talk global, habilite **JARVIS** em **Ajustes do Sistema → Privacidade e Segurança → Monitoramento de Entrada** e reinicie o aplicativo. O gesto de desenho também precisa da permissão **Gravação da Tela** para anexar a região circulada. O monitor de teclado é somente de leitura e não bloqueia atalhos do macOS. Se Control+Space estiver atribuído à troca de fonte de entrada, altere-o em **Teclado → Atalhos de Teclado → Fontes de Entrada**.

## Home Assistant e monitoramento proativo

As integrações Home Assistant e MQTT são opcionais. O diagnóstico unificado verifica a conexão do broker, inscrições e telemetria dos dispositivos registrados, além da API e das entidades do Home Assistant. A ausência de estado MQTT é mostrada como falta de telemetria, não como prova de que o aparelho está offline. O monitoramento opcional de presença usa LWT online/offline e heartbeat com timestamp Unix para detectar quedas e mensagens retidas antigas. Consulte docs/intelligence-core.md e docs/mqtt-iot.md. Crie um token de acesso de longa
duração no seu próprio perfil do Home Assistant e configure estas variáveis
de ambiente antes de iniciar o JARVIS:

- JARVIS_HOME_ASSISTANT_URL — endereço local do Home Assistant (por exemplo
  http://homeassistant.local:8123) ou um endereço HTTPS.
- JARVIS_HOME_ASSISTANT_TOKEN — token de acesso. Nunca o envie em uma missão,
  não o inclua no repositório e não o coloque em relatos de erro.

A integração permite leitura e controle com lista autorizada de luzes,
interruptores, climatização, reprodutores de mídia e ventiladores. Para
climatização, temperatura, modo HVAC, ventilação, oscilação e presets são
validados com base nas opções que cada dispositivo informa; o JARVIS verifica
o estado depois do comando. Fechaduras, alarmes, portões, persianas e serviços
arbitrários não são controláveis. Alertas ambientais ficam desativados até o
usuário criá-los.

O JARVIS também pode enviar avisos falados a dispositivos Echo por meio das
entidades Speak/Announce criadas pela integração Alexa Devices do Home
Assistant. O envio é informado como não verificado, pois a API não confirma
que o áudio foi reproduzido. Consulte
[docs/smart-home-climate-alexa.md](docs/smart-home-climate-alexa.md) para
configuração e limites.
## Segurança e privacidade — resumo

- O JARVIS pode interagir com arquivos, aplicativos, mouse, teclado e navegador.
- Ações sensíveis usam controles de autorização e prompts de confirmação;
  revise uma operação antes de aprová-la.
- Não execute o JARVIS como administrador, a menos que uma função específica
  realmente exija isso.
- A escuta por palavra-chave e a inicialização automática são opcionais e
  não são ativadas pelo instalador.
- O JARVIS não é totalmente offline: áudio da conversa é enviado ao Gemini;
  arquivos e conteúdo de tela/câmera podem ser enviados ao provedor quando
  você solicita essas funções.

A chave da API Gemini é armazenada no cofre nativo de credenciais do sistema
(Windows Credential Locker, macOS Keychain ou Linux Secret Service/KWallet).
Ela não é gravada em config/api_keys.json. Chaves antigas em texto simples são
migradas no primeiro acesso e removidas do JSON somente depois que o cofre
confirma a gravação. Se não houver um cofre compatível, o JARVIS bloqueia a
operação e preserva o arquivo antigo, sem criar outra cópia em texto simples.
Consulte SECURITY.md para mais detalhes.

## Recursos opcionais

Alguns recursos precisam de configuração independente: Stockfish para xadrez,
OpenCode/Codex para agentes de programação, conta Cloudflare para lembretes
remotos, pareamento do painel remoto, modelos locais de voz e credenciais
específicas de outros provedores. A chave Gemini não substitui essas
configurações.

## Instalação manual e desenvolvimento

Para instalar a partir do código-fonte, usar macOS/Linux ou contribuir com o
projeto, consulte INSTALLATION.md. Essa modalidade requer Python 3.11–3.13,
Git e instalação das dependências.

## Licença e autoria

O código original do JARVIS está sob a licença MIT (LICENSE), copyright
blaackwood. Skills, bibliotecas, ferramentas, motores e ativos de terceiros
mantêm suas próprias licenças e titulares. Consulte
THIRD_PARTY_NOTICES.md e SKILLS.md.

A licença MIT do JARVIS não altera nem substitui as licenças de terceiros.

Histórico de versões: [CHANGELOG.md](CHANGELOG.md).
