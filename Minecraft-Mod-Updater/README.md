# Minecraft Mod Updater

Atualizador Windows para mods Fabric, com consulta à API da Modrinth e manifesto central alojado no GitHub.

## Conteúdo

- `src/updater.py` — aplicação gráfica.
- `mods.json` — lista central dos mods que a aplicação gere.
- `settings.json` — configuração inicial (o utilizador guarda as suas definições em `%APPDATA%\MinecraftModUpdater`).
- `build.bat` — cria o executável Windows.

## 1. Preparar o GitHub

1. Coloca `mods.json` na raiz do repositório.
2. Faz commit e push.
3. Abre `settings.json` e substitui:
   `https://raw.githubusercontent.com/SEU_UTILIZADOR/SEU_REPOSITORIO/main/mods.json`
   pelo URL raw real do teu `mods.json`.
4. Coloca o `settings.json` ao lado do executável distribuído.

O repositório pode ser público. Não coloques tokens, passwords ou credenciais nele.

## 2. Criar o EXE

No Windows, instala Python 3.11 ou superior e executa `build.bat`.
O resultado será `dist\MinecraftModUpdater.exe`.

## 3. Como usar

1. Abre o `.exe`.
2. Escolhe uma versão do Minecraft na lista.
3. Escolhe a pasta de jogo (Game Directory) da instalação Fabric correspondente.
4. Clica em **Verificar mods**.
5. Clica em **Gerir lista de mods / exceções** para marcar mods que queres ignorar.
6. Clica em **Instalar / Atualizar mods**.

Fecha o Minecraft antes de instalar.

## IMPORTANTE: diretórios separados por versão

O Minecraft Launcher oficial permite configurar um Game Directory por instalação:
Minecraft Launcher → Instalações → editar instalação → Mais opções → Diretório do jogo.

Recomendação: utiliza um diretório de jogo diferente para cada versão de Minecraft, por exemplo:
- `%APPDATA%\.minecraft\ModUpdater\26.3`
- `%APPDATA%\.minecraft\ModUpdater\26.4`

Depois configura cada instalação Fabric do Launcher para utilizar o diretório correspondente. Isto impede que JARs de versões diferentes se misturem na mesma pasta `mods`.

O atualizador não instala Fabric Loader nem cria instalações no Launcher; pressupõe que já existe uma instalação Fabric para a versão escolhida.

## 4. Gerir mods

Edita `mods.json` no GitHub para adicionar ou remover mods. Cada entrada Modrinth tem:
- `project`: slug ou ID do projeto Modrinth.
- `name`: nome apresentado.
- `installed_filename`: nome do ficheiro atualmente instalado (usado para reconhecer/remover o JAR antigo na primeira atualização).
- `enabled`: `true` para gerir o mod.
- `source`: `modrinth`.

Depois de fazer push, os utilizadores carregam novamente o executável; o manifesto remoto é consultado ao iniciar.

A lista `ignored_projects` é local a cada computador, não partilhada com os amigos.

## 5. Limitações e segurança

- A aplicação escolhe a versão mais recente do projeto compatível com a versão Minecraft selecionada, Fabric e canais permitidos.
- Por predefinição, só aceita versões `release`. Beta e alpha ficam desativadas em `settings.json`.
- Um mod sem ficheiro compatível é ignorado e não bloqueia os restantes.
- A aplicação faz backup dos JARs que substitui e verifica SHA-512/SHA-1 quando fornecidos pela Modrinth.
- A aplicação só remove ficheiros que consegue associar ao mod pela configuração ou pelo seu próprio ficheiro de estado.
- O programa não consegue garantir que um mod antigo é realmente compatível só porque o ficheiro não apresenta uma atualização. Testa os mods ignorados manualmente.
- Os mods com `source: "manual"` ou `enabled: false` não são descarregados.
- A entrada MixinTrace está desativada porque a referência fornecida é do CurseForge. Não foi inventado um projeto Modrinth.
- O Seedgen foi associado ao projeto `voxy-seedgen` conforme a alternativa Modrinth indicada. Confirma que o ficheiro atual corresponde a esse projeto.

## 6. Instalar o EXE para os amigos

Distribui `dist\MinecraftModUpdater.exe` e `settings.json` na mesma pasta. O `mods.json` é obtido do GitHub.
