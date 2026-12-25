"""Instalador do Mamacos ModPack: Fabulously Optimized + os mods de pack.json."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import compat
import servers

# Muda isto se mudares o nome do repositório ou do ramo.
PACK_URL = "https://raw.githubusercontent.com/ricardosantospeixoto30-beep/Mamacos-ModPack/main/pack.json"
# Tudo o que estiver na pasta "ficheiros" do repositório é copiado para a pasta do jogo.
REPO_ZIP = "https://github.com/ricardosantospeixoto30-beep/Mamacos-ModPack/archive/refs/heads/main.zip"
BASE_PACK = "fabulously-optimized"
MODRINTH = "https://api.modrinth.com/v2"
FABRIC = "https://meta.fabricmc.net/v2"
USER_AGENT = "ricardosantospeixoto30-beep/Mamacos-ModPack"
STATE_FILE = ".mamacos.json"
# Pastas pessoais: criadas sempre e, se o jogador quiser, copiadas de outro perfil.
USER_FOLDERS = ("schematics", "syncmatics", "resourcepacks", "shaderpacks")
# O que se pode escolher copiar, e as pastas de cada opção.
COPY_FOLDERS = {"schematics": ("schematics", "syncmatics"), "shaderpacks": ("shaderpacks",),
                "resourcepacks": ("resourcepacks",)}
# Definições copiadas de outro perfil, se o jogador quiser. Estas exceções pertencem ao pack.
SETTINGS = ("options.txt", "config")
PACK_CONFIGS = ("config/fabric_loader_dependencies.json", "config/modpack_defaults/",
                "config/crash_assistant/", "config/isxander-main-menu-credits.json")
CHANNELS = {"release": 3, "beta": 2, "alpha": 1}


# ---------------------------------------------------------------- rede

def fetch(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ValueError(f"Endereço não seguro: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def fetch_json(url: str):
    return json.loads(fetch(url).decode("utf-8-sig"))


def sha(path: Path, algorithm: str = "sha1") -> str:
    digest = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, destination: Path, sha512: str) -> None:
    data = fetch(url)
    if hashlib.sha512(data).hexdigest() != sha512.lower():
        raise ValueError(f"Download corrompido: {destination.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)


# ---------------------------------------------------------------- Modrinth

def load_pack() -> dict:
    """Lê a lista do GitHub. Se tiver um erro, para: instalar uma lista antiga tiraria mods."""
    data = fetch(PACK_URL)
    try:
        pack = json.loads(data.decode("utf-8-sig"))
        for key in ("adicionar", "remover"):
            if not all(isinstance(name, str) for name in pack.setdefault(key, [])) or not isinstance(pack[key], list):
                raise ValueError(f"«{key}» tem de ser uma lista de nomes")
        for server in pack.setdefault("servidores", []):
            if not isinstance(server.get("nome"), str) or not isinstance(server.get("ip"), str):
                raise ValueError("cada servidor precisa de «nome» e «ip»")
    except (ValueError, AttributeError, TypeError) as error:
        raise ValueError(f"O pack.json no GitHub tem um erro (vírgulas ou aspas?): {error}") from error
    return pack


def project_versions(project: str, game_version: str | None = None) -> list[dict]:
    query = {"loaders": json.dumps(["fabric"])}
    if game_version:
        query["game_versions"] = json.dumps([game_version])
    return fetch_json(f"{MODRINTH}/project/{urllib.parse.quote(project)}/version?{urllib.parse.urlencode(query)}")


def best(versions: list[dict]) -> dict | None:
    """Release antes de beta antes de alpha; dentro do mesmo canal, a mais recente."""
    return max(versions, key=lambda v: (CHANNELS.get(v["version_type"], 0), v["date_published"]), default=None)


def primary_file(version: dict) -> dict:
    return next((f for f in version["files"] if f.get("primary")), version["files"][0])


def version_key(game_version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", game_version))


def base_versions() -> list[dict]:
    """A melhor versão do Fabulously Optimized para cada versão do Minecraft."""
    by_game: dict[str, list[dict]] = {}
    for version in project_versions(BASE_PACK):
        game = max(version["game_versions"], key=version_key)
        by_game.setdefault(game, []).append(version)
    result = []
    for game in sorted(by_game, key=version_key, reverse=True):
        chosen = best(by_game[game])
        result.append({"label": f"{chosen['version_number']} para {game}", "version": chosen})
    return result


def project_id_from_url(url: str) -> str | None:
    match = re.match(r"https://cdn\.modrinth\.com/data/([^/]+)/versions/", url)
    return match.group(1) if match else None


def resolve_extras(names: list[str], game: str, present: set[str]) -> tuple[list[dict], list[str]]:
    """Escolhe os mods extra e as dependências obrigatórias que ainda faltam."""
    files, missing = [], []
    seen = set(present)
    pending = [(name, name) for name in names]  # (id ou slug, nome a mostrar)
    while pending:
        project, label = pending.pop(0)
        try:
            info = fetch_json(f"{MODRINTH}/project/{urllib.parse.quote(project)}")
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            missing.append(f"{label} (não existe no Modrinth)")
            continue
        if info["id"] in seen:
            continue
        seen.add(info["id"])
        version = best(project_versions(info["id"], game))
        if not version:
            missing.append(info.get("title", label))
            continue
        files.append(primary_file(version))
        for dependency in version.get("dependencies", []):
            if dependency.get("dependency_type") == "required" and dependency.get("project_id"):
                pending.append((dependency["project_id"], f"dependência de {info.get('title', label)}"))
    return files, missing


def game_version_of(version: dict) -> str:
    return max(version["game_versions"], key=version_key)


# ---------------------------------------------------------------- instalação

def safe_relative(name: str) -> str:
    """Impede que um pack escreva fora da pasta do jogo."""
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or not path.parts or ":" in path.parts[0]:
        raise ValueError(f"Caminho inválido no pack: {name}")
    return path.as_posix()


def repo_files(staging: Path) -> dict[str, Path]:
    """Os nossos ficheiros (schematics, resource packs, shaders, configs…)."""
    archive = staging / "repo.zip"
    archive.write_bytes(fetch(REPO_ZIP))
    files: dict[str, Path] = {}
    with zipfile.ZipFile(archive) as repo:
        for entry in repo.infolist():
            # Dentro do zip: <repositório>-main/ficheiros/<caminho>
            parts = entry.filename.split("/", 2)
            if entry.is_dir() or len(parts) < 3 or parts[1] != "ficheiros":
                continue
            if parts[2] in ("LEIA-ME.txt", ".gitkeep"):
                continue
            relative = safe_relative(parts[2])
            target = staging / "ours" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(repo.read(entry))
            files[relative] = target
    return files


def fix_conflicts(files: dict[str, Path], urls: dict[str, str], extra_paths: set[str], game: str,
                  staging: Path, progress) -> tuple[list[str], list[str]]:
    """Troca versões (ou, em último caso, retira um mod extra) até o Fabric não ter do que se queixar.

    Altera `files` e devolve (versões trocadas, mods retirados).
    """
    progress("A verificar se os mods são compatíveis…", 100)
    mods = {p: compat.read_jar(path) for p, path in sorted(files.items()) if p.startswith("mods/") and p.endswith(".jar")}
    try:
        overrides = json.loads(files["config/fabric_loader_dependencies.json"].read_text(encoding="utf-8"))["overrides"]
    except (KeyError, OSError, ValueError):
        overrides = {}
    # O que o FO já traz sozinho está testado por eles: não se mexe.
    ignore = set(compat.conflicts({p: m for p, m in mods.items() if p not in extra_paths}, overrides))
    ignore = {p for p in ignore if p[3] is not None}
    cache: dict[str, list[dict]] = {}
    loaded: dict[str, tuple[Path, list[dict]]] = {}

    def title(jar: str) -> str:
        return (mods[jar][0].get("name") or mods[jar][0].get("id")) if mods.get(jar) else jar[5:]

    def alternatives(jar: str) -> list[dict]:
        if jar not in cache:
            project = project_id_from_url(urls[jar])
            found = project_versions(project, game) if project else []
            found.sort(key=lambda v: v["date_published"], reverse=True)
            cache[jar] = [v for v in found if primary_file(v)["url"] != urls[jar]][:20]
        return cache[jar]

    def load(version: dict) -> list[dict]:
        file = primary_file(version)
        if file["url"] not in loaded:
            progress(f"A procurar versões compatíveis… {file['filename']}", 100)
            target = staging / "alt" / str(len(loaded)) / safe_relative(file["filename"])
            download(file["url"], target, file["hashes"]["sha512"])
            loaded[file["url"]] = (target, compat.read_jar(target))
        return loaded[file["url"]][1]

    log = [f"Minecraft {game}", "", "Conflitos com as versões mais recentes:"]
    log += [f"  {title(o)} -> {kind} {other}" for o, kind, other, _ in compat.conflicts(mods, overrides)
            if (o, kind, other, _) not in ignore] or ["  nenhum"]
    adjusted, dropped = [], []
    while True:
        problems = [p for p in compat.conflicts(mods, overrides) if p not in ignore]
        if not problems:
            break
        chosen = compat.solve(mods, overrides, ignore, set(urls), extra_paths, alternatives, load)
        if chosen is None:  # sem solução para este: avisa e trata dos restantes
            owner, _, other, _ = problems[0]
            dropped.append(f"Atenção: {title(owner)} pode não funcionar com «{other}»")
            ignore.add(problems[0])
            continue
        for jar, version in chosen.items():
            if version is None:
                dropped.append(f"{title(jar)} (não há versão compatível)")
                del files[jar], mods[jar]
                continue
            file = primary_file(version)
            old = mods[jar][0].get("version", "?") if mods[jar] else "?"
            adjusted.append(f"{title(jar)}: {old} → {version['version_number']}")
            new = f"mods/{safe_relative(file['filename'])}"
            del files[jar], mods[jar]
            files[new], mods[new] = loaded[file["url"]]
        break
    log += ["", "Versões trocadas:"] + [f"  {line}" for line in adjusted or ["nenhuma"]]
    log += ["", "Retirados ou avisos:"] + [f"  {line}" for line in dropped or ["nenhum"]]
    log += ["", "Mods instalados:"] + sorted(f"  {p[5:]}" for p in mods)
    try:  # para se perceber depois o que o instalador decidiu
        (default_minecraft_dir() / "mamacos-instalador.log").write_text("\n".join(log), encoding="utf-8")
    except (OSError, KeyError):
        pass
    return adjusted, dropped


def prepare(base: dict, pack: dict, staging: Path, game_dir: Path, progress) -> dict:
    """Descarrega tudo para uma pasta temporária. Não altera a instalação."""
    progress("A descarregar o Fabulously Optimized…", 0)
    archive = staging / "base.mrpack"
    info = primary_file(base)
    download(info["url"], archive, info["hashes"]["sha512"])

    files: dict[str, Path] = {}
    downloads: dict[str, tuple[str, str]] = {}  # caminho -> (url, sha512)
    with zipfile.ZipFile(archive) as mrpack:
        index = json.loads(mrpack.read("modrinth.index.json"))
        # "client-overrides" vem depois porque tem prioridade sobre "overrides".
        for prefix in ("overrides/", "client-overrides/"):
            for entry in mrpack.infolist():
                if entry.is_dir() or not entry.filename.startswith(prefix):
                    continue
                relative = safe_relative(entry.filename[len(prefix):])
                target = staging / "files" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(mrpack.read(entry))
                files[relative] = target

    game = index["dependencies"]["minecraft"]

    progress("A procurar os mods extra…", 0)
    removed, unknown = set(), []
    for name in pack.get("remover", []):
        try:
            removed.add(fetch_json(f"{MODRINTH}/project/{urllib.parse.quote(name)}")["id"])
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            unknown.append(f"{name} (nome em «remover» que não existe)")

    present = set()
    for item in index["files"]:
        if item.get("env", {}).get("client") == "unsupported":
            continue
        project = project_id_from_url(item["downloads"][0])
        if project in removed:
            continue
        if project:
            present.add(project)
        downloads[safe_relative(item["path"])] = (item["downloads"][0], item["hashes"]["sha512"])

    extras, missing = resolve_extras(pack.get("adicionar", []), game, present)
    extra_paths = set()
    for file in extras:
        name = safe_relative(file["filename"])
        extra_paths.add(f"mods/{name}")
        downloads[f"mods/{name}"] = (file["url"], file["hashes"]["sha512"])

    def get(relative: str, url: str, digest: str) -> tuple[str, Path]:
        target = staging / "files" / relative
        current = game_dir / relative
        if current.is_file() and sha(current, "sha512") == digest.lower():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(current, target)
        else:
            download(url, target, digest)
        return relative, target

    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(get, path, url, digest) for path, (url, digest) in downloads.items()]
        for done, job in enumerate(as_completed(jobs), 1):
            relative, target = job.result()
            files[relative] = target
            progress(f"A descarregar ficheiros… {done}/{len(jobs)}", done * 100 // len(jobs))

    progress("A descarregar os nossos ficheiros…", 100)
    ours = repo_files(staging)
    files.update(ours)  # os nossos têm prioridade sobre os do FO

    urls = {path: url for path, (url, _) in downloads.items() if path.startswith("mods/") and path not in ours}
    adjusted, dropped = fix_conflicts(files, urls, extra_paths, game, staging, progress)

    return {"game": game, "loader": index["dependencies"]["fabric-loader"], "files": files, "missing": missing + unknown + dropped,
            "adjusted": adjusted}


def read_state(game_dir: Path) -> dict[str, str]:
    try:
        return json.loads((game_dir / STATE_FILE).read_text(encoding="utf-8"))["ficheiros"]
    except (OSError, ValueError, KeyError):
        return {}


def installed_game(game_dir: Path, minecraft_dir: Path | None = None) -> str | None:
    """Versão do Minecraft que já instalámos nesta pasta, se alguma."""
    try:
        state = json.loads((game_dir / STATE_FILE).read_text(encoding="utf-8"))
        if state.get("jogo") or minecraft_dir is None:
            return state.get("jogo")
        # Instalações feitas antes de se guardar a versão: ver o perfil do launcher.
        for filename in ("launcher_profiles.json", "launcher_profiles_microsoft_store.json"):
            path = minecraft_dir / filename
            if not path.is_file():
                continue
            for profile in json.loads(path.read_text(encoding="utf-8"))["profiles"].values():
                folder = Path(profile.get("gameDir") or minecraft_dir)
                match = re.match(r"fabric-loader-[\d.]+-(.+)$", profile.get("lastVersionId", ""))
                if match and folder.resolve() == game_dir.resolve():
                    return match.group(1)
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return None


def read_notes(game_dir: Path) -> str:
    """O aviso que o jogador já aceitou na última instalação desta pasta."""
    try:
        return json.loads((game_dir / STATE_FILE).read_text(encoding="utf-8")).get("notas", "")
    except (OSError, ValueError, AttributeError):
        return ""


def save_notes(game_dir: Path, notes: str) -> None:
    path = game_dir / STATE_FILE
    state = json.loads(path.read_text(encoding="utf-8"))
    state["notas"] = notes
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def mod_changes(game_dir: Path, files: dict[str, Path]) -> tuple[int, int]:
    """(mods novos ou atualizados, mods antigos a retirar) em relação ao que está instalado."""
    def changed(relative: str) -> bool:
        current = game_dir / relative
        return not current.is_file() or sha(current) != sha(files[relative])

    new = sum(1 for p in files if p.startswith("mods/") and changed(p))
    old = sum(1 for p in read_state(game_dir)
              if p.startswith("mods/") and p not in files and (game_dir / p).is_file())
    return new, old


def foreign_mods(game_dir: Path, files: dict[str, Path]) -> list[str]:
    """Jars na pasta mods que não foram instalados por nós nem fazem parte do pack."""
    state = read_state(game_dir)
    found = []
    for jar in sorted((game_dir / "mods").glob("*.jar")):
        relative = f"mods/{jar.name}"
        if relative not in files and relative not in state:
            found.append(relative)
    return found


def apply_files(game_dir: Path, files: dict[str, Path], extra_removals: list[str],
                game: str | None = None) -> Path | None:
    state = read_state(game_dir)
    backup = game_dir / "mamacos-backups" / datetime.now().strftime("%Y%m%d-%H%M%S")

    def move_away(relative: str) -> None:
        source = game_dir / relative
        if source.is_file():
            (backup / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(backup / relative))

    # Cria sempre estas pastas, mesmo vazias, para cada um lá poder meter as suas coisas.
    for folder in USER_FOLDERS:
        (game_dir / folder).mkdir(parents=True, exist_ok=True)

    try:
        # Mods e resource packs que já não fazem parte do pack.
        for relative in [p for p in state if p not in files]:
            if relative.startswith(("mods/", "resourcepacks/")):
                move_away(safe_relative(relative))
                del state[relative]
        for relative in extra_removals:
            move_away(relative)

        for relative, source in files.items():
            target = game_dir / relative
            new_hash = sha(source)
            if target.is_file():
                current = sha(target)
                if current == new_hash:
                    state[relative] = new_hash
                    continue
                managed = (
                    relative.startswith(("mods/", "config/modpack_defaults/"))
                    or relative == "config/fabric_loader_dependencies.json"
                    or state.get(relative) == current  # ninguém lhe mexeu
                )
                if not managed:
                    continue  # mantém as definições de quem joga
                move_away(relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            state[relative] = new_hash
    finally:
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / STATE_FILE).write_text(
            json.dumps({"jogo": game, "ficheiros": state}, indent=2), encoding="utf-8")
    return backup if backup.exists() else None


def install_fabric(minecraft_dir: Path, game: str, loader: str) -> str:
    url = f"{FABRIC}/versions/loader/{urllib.parse.quote(game)}/{urllib.parse.quote(loader)}/profile/json"
    profile = fetch_json(url)
    version_id = safe_relative(profile["id"])
    folder = minecraft_dir / "versions" / version_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{version_id}.json").write_text(json.dumps(profile), encoding="utf-8")
    (folder / f"{version_id}.jar").touch()  # o launcher oficial espera que exista
    return version_id


def add_launcher_profile(minecraft_dir: Path, title: str, version_id: str, game_dir: Path) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    found = False
    for filename in ("launcher_profiles.json", "launcher_profiles_microsoft_store.json"):
        path = minecraft_dir / filename
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        profiles = data.setdefault("profiles", {})
        key = next((k for k, p in profiles.items() if p.get("name") == title), uuid.uuid4().hex)
        entry = profiles.get(key, {"created": now, "icon": "Grass"})
        entry.update(name=title, type="custom", lastUsed=now, lastVersionId=version_id)
        if game_dir.resolve() == minecraft_dir.resolve():
            entry.pop("gameDir", None)
        else:
            entry["gameDir"] = str(game_dir.resolve())
        profiles[key] = entry
        shutil.copyfile(path, path.with_name(filename + ".bak"))
        temporary = path.with_name(filename + ".tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        temporary.replace(path)
        found = True
    if not found:
        raise FileNotFoundError("Não encontrei o perfil do launcher. Abre o Minecraft Launcher uma vez e tenta de novo.")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "modpack"


def target_dir(minecraft_dir: Path, name: str, game: str, isolate: bool, typed: str) -> Path:
    """Como no Fabulously Optimized: sem caixa usa o .minecraft; com a caixa e o
    campo vazio cria .minecraft/mamacos-modpack-<versão>."""
    if not isolate:
        return minecraft_dir
    if typed.strip():
        path = Path(typed.strip())
        return path if path.is_absolute() else minecraft_dir / path
    return minecraft_dir / f"{slug(name)}-{game}"


def default_minecraft_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / ".minecraft"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/minecraft"
    return Path.home() / ".minecraft"


# ---------------------------------------------------------------- copiar de outro perfil

def user_files(game_dir: Path, folders: tuple[str, ...] = USER_FOLDERS) -> list[str]:
    """Ficheiros pessoais de um perfil, sem contar os que foram postos pelo nosso pack."""
    managed = read_state(game_dir)
    found = []
    for folder in folders:
        for root, _, names in os.walk(game_dir / folder, followlinks=True):
            for name in names:
                relative = (Path(root) / name).relative_to(game_dir).as_posix()
                if relative not in managed:
                    found.append(relative)
    return found


def worlds(game_dir: Path) -> list[Path]:
    """Mundos de um perfil: as pastas de saves que têm um level.dat."""
    try:
        return sorted(p for p in (game_dir / "saves").iterdir() if (p / "level.dat").is_file())
    except OSError:
        return []


def has_content(path: Path) -> bool:
    return bool((path / "options.txt").is_file() or (path / "servers.dat").is_file()
                or worlds(path) or user_files(path))


def settings_files(source: Path) -> list[Path]:
    """options.txt e configs dos mods, sem as que pertencem ao pack."""
    found = [source / "options.txt"] if (source / "options.txt").is_file() else []
    for root, _, names in os.walk(source / "config"):
        found += [Path(root) / name for name in names]
    return [p for p in found if not p.relative_to(source).as_posix().startswith(PACK_CONFIGS)]


def total_size(paths) -> int:
    size = 0
    for path in paths:
        try:
            size += path.stat().st_size
        except OSError:
            pass
    return size


def tree_files(folder: Path):
    for root, _, names in os.walk(folder, followlinks=True):
        for name in names:
            yield Path(root) / name


def scan(source: Path) -> dict[str, tuple[int, int]]:
    """(quantidade, bytes) de cada opção de cópia, para mostrar na janela."""
    settings = settings_files(source)
    try:
        saved = sum(1 for s in servers.load(source / "servers.dat")
                    if not ("hidden" in s and s["hidden"][1]))
    except (OSError, ValueError, IndexError, TypeError, KeyError):
        saved = 0
    result = {"config": (len(settings), total_size(settings)), "servers": (saved, 0)}
    for key, folders in COPY_FOLDERS.items():
        files = user_files(source, folders)
        count = len(files)
        if key != "schematics":  # conta packs, não os ficheiros soltos lá dentro
            packs = {tuple(f.split("/")[:2]) for f in files}
            count = sum(1 for _, name in packs if not (key == "shaderpacks" and name.endswith(".txt")))
        result[key] = (count, total_size(source / f for f in files))
    found = worlds(source)
    result["worlds"] = (len(found), sum(total_size(tree_files(world)) for world in found))
    return result


def find_sources(minecraft_dir: Path) -> list[dict]:
    """Perfis do launcher e pastas dentro do .minecraft que têm alguma coisa para copiar."""
    candidates: list[tuple[str, Path]] = []
    for filename in ("launcher_profiles.json", "launcher_profiles_microsoft_store.json"):
        try:
            profiles = json.loads((minecraft_dir / filename).read_text(encoding="utf-8"))["profiles"]
        except (OSError, ValueError, KeyError):
            continue
        for profile in profiles.values():
            if profile.get("gameDir") and profile.get("name"):
                candidates.append((profile["name"], Path(profile["gameDir"])))
    candidates.insert(0, (".minecraft", minecraft_dir))
    if minecraft_dir.is_dir():
        candidates += [(p.name, p) for p in sorted(minecraft_dir.iterdir()) if p.is_dir()]
    sources, seen = [], set()
    for name, path in candidates:
        key = os.path.normcase(str(path.resolve()))
        if key in seen:
            continue
        seen.add(key)
        if has_content(path):
            sources.append({"name": name, "path": path, "count": len(user_files(path))})
    return sources


def copy_user_files(source: Path, target: Path, folders: tuple[str, ...] = USER_FOLDERS) -> int:
    """Copia o que falta. Nunca substitui um ficheiro que já exista no destino."""
    if source.resolve() == target.resolve():
        return 0
    for folder in folders:  # primeiro as subpastas, mesmo as que estão vazias
        for root, names, _ in os.walk(source / folder, followlinks=True):
            for name in names:
                (target / (Path(root) / name).relative_to(source)).mkdir(parents=True, exist_ok=True)
    copied = 0
    for relative in user_files(source, folders):
        destination = target / relative
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, destination)
            copied += 1
    return copied


def copy_settings(source: Path, target: Path) -> int:
    """Traz opções do jogo e configs dos mods. O que for substituído fica em mamacos-backups."""
    if source.resolve() == target.resolve():
        return 0
    found = settings_files(source)
    backup = target / "mamacos-backups" / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-definicoes")
    copied = 0
    for path in found:
        relative = path.relative_to(source).as_posix()
        destination = target / relative
        if destination.is_file():
            if sha(destination) == sha(path):
                continue
            (backup / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, backup / relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        copied += 1
    return copied


def copy_worlds(source: Path, target: Path) -> int:
    """Copia os mundos que ainda não existem no destino. Os originais não são alterados."""
    if source.resolve() == target.resolve():
        return 0
    copied = 0
    for world in worlds(source):
        destination = target / "saves" / world.name
        if destination.exists():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Só passa a ter o nome do mundo quando a cópia está completa.
        partial = Path(tempfile.mkdtemp(prefix=".mamacos-copia-", dir=destination.parent))
        try:
            shutil.copytree(world, partial, dirs_exist_ok=True, ignore=shutil.ignore_patterns("session.lock"))
            partial.rename(destination)
        finally:
            shutil.rmtree(partial, ignore_errors=True)
        copied += 1
    return copied


def copy_profile(source: Path, target: Path, chosen: set[str]) -> tuple[int, int]:
    """Copia só o que foi escolhido (os servidores vão em add_servers). Devolve (ficheiros, mundos)."""
    folders = tuple(f for key, names in COPY_FOLDERS.items() if key in chosen for f in names)
    files = copy_user_files(source, target, folders)
    if "config" in chosen:
        files += copy_settings(source, target)
    return files, copy_worlds(source, target) if "worlds" in chosen else 0


def add_servers(game_dir: Path, pack: dict, source: Path | None) -> int:
    """Os servidores do pack.json e os do perfil de origem, sem repetir."""
    new = [servers.entry(s["nome"], s["ip"]) for s in pack.get("servidores", [])]
    if source:
        try:
            new += servers.load(source / "servers.dat")
        except (OSError, ValueError, IndexError, TypeError):
            pass
    return servers.add(game_dir / "servers.dat", new) if new else 0


# ---------------------------------------------------------------- Minecraft aberto

def _hidden(command: list[str]) -> str:
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def classify(processes: list[dict]) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {"game": [], "launcher": []}
    for process in processes:
        name = (process.get("Name") or "").lower()
        command = (process.get("CommandLine") or "").lower()
        if name in ("minecraft.exe", "minecraftlauncher.exe"):
            found["launcher"].append(process["ProcessId"])
        elif name in ("java.exe", "javaw.exe") and any(
                mark in command for mark in ("net.minecraft", "net.fabricmc.loader", "--gamedir")):
            found["game"].append(process["ProcessId"])
    return found


def running_minecraft() -> dict[str, list[int]]:
    if sys.platform != "win32":
        return classify([])
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              "Get-CimInstance Win32_Process -Filter \"Name='javaw.exe' or Name='java.exe' or "
              "Name='Minecraft.exe' or Name='MinecraftLauncher.exe'\" | "
              "Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress")
    try:
        data = json.loads(_hidden(["powershell", "-NoProfile", "-Command", script]) or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return classify([])  # se algum ficheiro estiver preso, o erro aparece na instalação
    return classify(data if isinstance(data, list) else [data])


def close_minecraft() -> None:
    """Pede ao jogo e ao launcher para fecharem. O jogo nunca é forçado, para não perder o mundo."""
    for pid in running_minecraft()["game"]:
        _hidden(["taskkill", "/PID", str(pid)])
    for _ in range(15):
        if not running_minecraft()["game"]:
            break
        time.sleep(1)
    else:
        raise RuntimeError("O Minecraft não fechou. Guarda o jogo, fecha-o e carrega outra vez em Instalar.")
    for pid in running_minecraft()["launcher"]:
        _hidden(["taskkill", "/PID", str(pid)])
    time.sleep(3)
    for pid in running_minecraft()["launcher"]:
        _hidden(["taskkill", "/F", "/T", "/PID", str(pid)])
    time.sleep(1)
    if running_minecraft()["launcher"]:
        raise RuntimeError("Não consegui fechar o Minecraft Launcher. Fecha-o e carrega outra vez em Instalar.")
