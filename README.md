# Mamacos ModPack

Instalador para o Minecraft Launcher oficial: [Fabulously Optimized](https://download.fo/) (mods, configurações e resource packs) mais os nossos mods.

## Instalar (para os colegas)

1. Descarregar `MamacosInstaller.exe` na página **Releases** deste repositório.
2. Abrir o ficheiro. Se o Windows avisar: **Mais informações** → **Executar mesmo assim**.
3. Fechar o Minecraft e o Launcher, escolher a versão e carregar em **Instalar!**
4. Abrir o Launcher e jogar com o perfil **Mamacos ModPack**.

Para atualizar, basta correr o instalador outra vez.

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

## Gerar o .exe (só quando o `instalador.py` mudar)

1. Instalar o [Python](https://www.python.org/downloads/) (com o *Python Launcher*).
2. Fazer duplo clique em `build.bat`.
3. No GitHub: **Releases** → **Draft a new release** → anexar `dist\MamacosInstaller.exe` → **Publish**.

## Créditos

Baseado no [Fabulously Optimized](https://github.com/Fabulously-Optimized/fabulously-optimized), descarregado do Modrinth no momento da instalação. Este projeto não é oficial nem afiliado.
