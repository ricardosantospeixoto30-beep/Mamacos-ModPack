# Mamacos ModPack

Instalador para o Minecraft Launcher oficial: [Fabulously Optimized](https://download.fo/) (mods, configurações e resource packs) mais os nossos mods.

## Instalar (para os colegas)

1. Descarregar `MamacosInstaller.exe` na página **Releases** deste repositório.
2. Abrir o ficheiro. Se o Windows avisar: **Mais informações** → **Executar mesmo assim**.
3. Escolher a versão e carregar em **Instalar!** Com a caixa marcada e o campo vazio, é criada a pasta `.minecraft/mamacos-modpack-<versão>`.
4. Abrir o Launcher e jogar com o perfil **Mamacos ModPack**.

Para atualizar, corre o instalador outra vez com as mesmas opções: o botão passa a dizer **Atualizar!**. Os teus mundos e definições ficam como estão.

Para manter o projeto (mods, ficheiros, versões), ver o [GUIA.md](GUIA.md).

Ao marcar **Copiar coisas de outro perfil?** escolhe-se o que trazer: definições e configs, lista de servidores, schematics (com syncmatics), shaders, resource packs e mundos (estes vêm desmarcados). Os botões **Tudo** e **Nada** marcam ou desmarcam tudo. Schematics, packs, servidores e mundos que já existam não são substituídos; o `options.txt` e a pasta `config` substituem os do destino (os antigos ficam em `mamacos-backups`).

## Adicionar ou retirar mods

Editar o `pack.json` aqui no GitHub (ícone do lápis). **Não é preciso gerar outro `.exe`.**

- `adicionar`: mods a juntar ao Fabulously Optimized.
- `remover`: mods do Fabulously Optimized que não queremos.

Usa o nome que aparece no fim do endereço do Modrinth: em `modrinth.com/mod/litematica` é `litematica`.
Separa os nomes com vírgulas, sem vírgula depois do último.

```json
"adicionar": ["litematica", "malilib"],
"remover": ["zoomify"]
```

As dependências obrigatórias são instaladas automaticamente. Retirar um mod de que outros dependem pode impedir o jogo de abrir.
O GitHub pode demorar alguns minutos a mostrar a alteração ao instalador.

## Schematics, resource packs, shaders e configurações

Meter os ficheiros na pasta `ficheiros/`, com as mesmas subpastas do `.minecraft` (ver `ficheiros/LEIA-ME.txt`). **Não é preciso gerar outro `.exe`.**
Ficheiros que o jogador já tenha alterado não são substituídos. O GitHub aceita no máximo 25 MB por ficheiro no site e 100 MB por `git`.

## Gerar o .exe (só quando o `instalador.py` ou o `interface.py` mudarem)

1. Instalar o [Python](https://www.python.org/downloads/) (com o *Python Launcher*).
2. Fazer duplo clique em `build.bat`.
3. No GitHub: **Releases** → **Draft a new release** → anexar `dist\MamacosInstaller.exe` → **Publish**.

## Créditos

Baseado no [Fabulously Optimized](https://github.com/Fabulously-Optimized/fabulously-optimized), descarregado do Modrinth no momento da instalação. Este projeto não é oficial nem afiliado.
