# Guia de manutenção

## O que mudar, e quando é preciso um .exe novo

| Quero… | Onde mexo | .exe novo? |
|---|---|---|
| Juntar ou tirar um mod | `pack.json` | Não |
| Dar schematics, shaders, resource packs ou configs a todos | pasta `ficheiros/` | Não |
| Nova versão do Minecraft ou do Fabulously Optimized | nada, aparece sozinha | Não |
| Mudar textos, cores ou a janela | `interface.py` | Sim |
| Mudar a forma de instalar ou as pastas copiadas | `instalador.py` | Sim |

## Mudar o ícone

Meter um ficheiro `icone.ico` junto ao `build.bat` (de preferência com o tamanho 256×256) e gerar o `.exe`.

## Adicionar um mod

1. Abrir a página do mod no Modrinth e confirmar que é **Fabric** e que funciona no cliente.
2. Copiar o fim do endereço (`modrinth.com/mod/litematica` → `litematica`).
3. Juntar a `adicionar` no `pack.json`, com aspas e vírgula. O último nome não leva vírgula.
4. Abrir o instalador e carregar em **Instalar!/Atualizar!**. Um nome errado aparece na lista de mods não encontrados.

Só funcionam mods do Modrinth. Um `.jar` de outro sítio pode ir em `ficheiros/mods/`, mas tem de ser trocado à mão a cada versão do Minecraft, e só deve ser publicado se a licença o permitir.

## Adicionar uma pasta à cópia entre perfis

1. No `instalador.py`, juntar o nome a `USER_FOLDERS`.
2. Gerar o `.exe` e publicar uma versão nova.

## Pasta `ficheiros/`

- Um ficheiro que o jogador tenha alterado não é substituído.
- Retirar um mod ou resource pack daqui retira-o a quem atualizar. Schematics, shaders e configs ficam.
- O repositório é público: nada de `servers.dat`, logs, contas ou mundos. Confirmar a licença de packs de terceiros.

## Versões

Formato `MAIOR.MENOR.CORREÇÃO`, só para o `.exe`:

- **Correção** (1.0.**1**): arranjar um erro.
- **Menor** (1.**1**.0): funcionalidade ou pasta nova.
- **Maior** (**2**.0.0): mudança grande, que obrigue os colegas a fazer algo diferente.

Mudanças só no `pack.json` ou em `ficheiros/` não precisam de número. A mensagem do commit chega (`Adiciona litematica`).

## Publicar uma versão nova

1. Mudar `VERSION` no `interface.py`.
2. Escrever o que mudou na secção **Histórico**, em baixo.
3. Fazer commit.
4. Correr `build.bat` e confirmar o número no canto da janela.
5. Experimentar numa pasta nova (caixa marcada).
6. No GitHub: **Releases** → **Draft a new release** → tag `v1.0.1` → anexar `dist\MamacosInstaller.exe` → **Publish**.

## Se algo correr mal

- **«O pack.json no GitHub tem um erro»:** falta ou sobra uma vírgula ou aspas. No GitHub, **History** mostra a última alteração.
- **O jogo não abre depois de juntar um mod:** retirar o último mod e atualizar. O erro costuma dizer qual é.
- **Ficheiros substituídos:** estão em `mamacos-backups`, dentro da pasta do jogo.
- **Mudei o nome do repositório ou do ramo:** corrigir `PACK_URL` e `REPO_ZIP` no `instalador.py` e gerar um `.exe` novo.

## Histórico

### 1.0.0
- Primeira versão: Fabulously Optimized + mods do `pack.json`, atualização de perfis e cópia de ficheiros entre perfis.
