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
    for file in extras:
        name = safe_relative(file["filename"])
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
    files.update(repo_files(staging))  # os nossos têm prioridade sobre os do FO

    return {"game": game, "loader": index["dependencies"]["fabric-loader"], "files": files, "missing": missing + unknown}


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

def user_files(game_dir: Path) -> list[str]:
    """Ficheiros pessoais de um perfil, sem contar os que foram postos pelo nosso pack."""
    managed = read_state(game_dir)
    found = []
    for folder in USER_FOLDERS:
        for path in (game_dir / folder).rglob("*"):
            relative = path.relative_to(game_dir).as_posix()
            if path.is_file() and relative not in managed:
                found.append(relative)
    return found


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
        count = len(user_files(path))
        if count:
            sources.append({"name": name, "path": path, "count": count})
    return sources


def copy_user_files(source: Path, target: Path) -> int:
    """Copia o que falta. Nunca substitui um ficheiro que já exista no destino."""
    if source.resolve() == target.resolve():
        return 0
    copied = 0
    for relative in user_files(source):
        destination = target / relative
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, destination)
            copied += 1
    return copied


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
