"""Instalador do Mamacos ModPack: Fabulously Optimized + os mods de pack.json."""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# Muda isto se mudares o nome do repositório ou do ramo.
PACK_URL = "https://raw.githubusercontent.com/ricardosantospeixoto30-beep/Mamacos-ModPack/main/pack.json"
BASE_PACK = "fabulously-optimized"
MODRINTH = "https://api.modrinth.com/v2"
FABRIC = "https://meta.fabricmc.net/v2"
USER_AGENT = "ricardosantospeixoto30-beep/Mamacos-ModPack"
STATE_FILE = ".mamacos.json"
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

def load_pack() -> tuple[dict, bool]:
    """Devolve a lista do GitHub; sem ligação, usa a cópia que vai dentro do .exe."""
    try:
        return fetch_json(PACK_URL), True
    except Exception:
        folder = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        return json.loads((folder / "pack.json").read_text(encoding="utf-8-sig")), False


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


# ---------------------------------------------------------------- instalação

def safe_relative(name: str) -> str:
    """Impede que um pack escreva fora da pasta do jogo."""
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or not path.parts or ":" in path.parts[0]:
        raise ValueError(f"Caminho inválido no pack: {name}")
    return path.as_posix()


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
    removed = set()
    for name in pack.get("remover", []):
        try:
            removed.add(fetch_json(f"{MODRINTH}/project/{urllib.parse.quote(name)}")["id"])
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise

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

    return {"game": game, "loader": index["dependencies"]["fabric-loader"], "files": files, "missing": missing}


def read_state(game_dir: Path) -> dict[str, str]:
    try:
        return json.loads((game_dir / STATE_FILE).read_text(encoding="utf-8"))["ficheiros"]
    except (OSError, ValueError, KeyError):
        return {}


def foreign_mods(game_dir: Path, files: dict[str, Path]) -> list[str]:
    """Jars na pasta mods que não foram instalados por nós nem fazem parte do pack."""
    state = read_state(game_dir)
    found = []
    for jar in sorted((game_dir / "mods").glob("*.jar")):
        relative = f"mods/{jar.name}"
        if relative not in files and relative not in state:
            found.append(relative)
    return found


def apply_files(game_dir: Path, files: dict[str, Path], extra_removals: list[str]) -> Path | None:
    state = read_state(game_dir)
    backup = game_dir / "mamacos-backups" / datetime.now().strftime("%Y%m%d-%H%M%S")

    def move_away(relative: str) -> None:
        source = game_dir / relative
        if source.is_file():
            (backup / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(backup / relative))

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
        (game_dir / STATE_FILE).write_text(json.dumps({"ficheiros": state}, indent=2), encoding="utf-8")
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


def add_launcher_profile(minecraft_dir: Path, name: str, game: str, version_id: str, game_dir: Path) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    found = False
    for filename in ("launcher_profiles.json", "launcher_profiles_microsoft_store.json"):
        path = minecraft_dir / filename
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        profiles = data.setdefault("profiles", {})
        title = f"{name} {game}"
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


def default_minecraft_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / ".minecraft"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/minecraft"
    return Path.home() / ".minecraft"


# ---------------------------------------------------------------- janela

BG, FIELD, TEXT, MUTED, ACCENT = "#24273a", "#363a4f", "#cad3f5", "#8087a2", "#8aadf4"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Instalador Mamacos ModPack")
        self.configure(bg=BG, padx=40, pady=30)
        self.resizable(False, False)
        self.events: queue.Queue = queue.Queue()
        self.versions: list[dict] = []
        self.pack_data: dict = {}
        self.custom = tk.BooleanVar(value=False)
        self.folder = tk.StringVar()

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT,
                        arrowcolor=TEXT, bordercolor=FIELD, padding=8)
        style.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=FIELD, bordercolor=BG)
        self.option_add("*TCombobox*Listbox.background", FIELD)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)
        font = ("Segoe UI", 11)

        tk.Label(self, text="Mamacos ModPack", bg=BG, fg=TEXT, font=("Segoe UI", 18, "bold")).grid(
            row=0, column=0, columnspan=2, pady=(0, 18))
        self.combo = ttk.Combobox(self, state="readonly", width=40, font=font)
        self.combo.grid(row=1, column=0, columnspan=2, sticky="ew")
        tk.Checkbutton(self, text="Usar uma pasta de jogo diferente para esta versão?", variable=self.custom,
                       command=self.toggle_folder, bg=BG, fg=TEXT, selectcolor=FIELD, activebackground=BG,
                       activeforeground=TEXT, font=font, highlightthickness=0, bd=0).grid(row=2, column=0, columnspan=2, sticky="w", pady=12)
        self.entry = tk.Entry(self, textvariable=self.folder, bg=FIELD, fg=TEXT, insertbackground=TEXT,
                              disabledbackground="#2e3245", relief="flat", highlightthickness=0, bd=0, font=font)
        self.entry.grid(row=3, column=0, sticky="ew", ipady=7)
        self.browse = tk.Button(self, text="Escolher…", command=self.choose_folder, bg=FIELD, fg=TEXT,
                                relief="flat", highlightthickness=0, bd=0, font=font)
        self.browse.grid(row=3, column=1, padx=(8, 0), sticky="ns")
        self.button = tk.Button(self, text="Instalar!", command=self.start, state="disabled", bg=ACCENT,
                                fg=BG, activebackground=TEXT, relief="flat", highlightthickness=0, bd=0, font=("Segoe UI", 12, "bold"))
        self.button.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(18, 12), ipady=5)
        self.bar = ttk.Progressbar(self, maximum=100)
        self.bar.grid(row=5, column=0, columnspan=2, sticky="ew")
        self.status = tk.Label(self, text="A procurar versões…", bg=BG, fg=MUTED, font=("Segoe UI", 9),
                               wraplength=420)
        self.status.grid(row=6, column=0, columnspan=2, pady=(8, 0))
        self.columnconfigure(0, weight=1)

        self.toggle_folder()
        self.run(self.load, self.loaded)
        self.after(100, self.poll)

    # As threads nunca mexem na janela: enviam pedidos para esta fila.
    def poll(self):
        while not self.events.empty():
            callback, args = self.events.get()
            callback(*args)
        self.after(100, self.poll)

    def run(self, task, done):
        def worker():
            try:
                result = task()
            except Exception as error:
                self.events.put((self.fail, (error,)))
            else:
                self.events.put((done, (result,)))
        threading.Thread(target=worker, daemon=True).start()

    def progress(self, message, percent):
        self.events.put((self.show, (message, percent)))

    def show(self, message, percent=0):
        self.status.configure(text=message)
        self.bar["value"] = percent

    def fail(self, error):
        if isinstance(error, PermissionError):
            message = f"Não consegui alterar um ficheiro. Fecha o Minecraft e o Launcher e tenta de novo.\n\n{error}"
        elif isinstance(error, urllib.error.URLError):
            message = f"Falha na ligação à internet.\n\n{error}"
        else:
            message = str(error)
        self.show("Ocorreu um erro.")
        messagebox.showerror("Erro", message)
        self.set_busy(False)

    def set_busy(self, busy):
        self.button.configure(state="disabled" if busy or not self.versions else "normal")
        self.combo.configure(state="disabled" if busy else "readonly")

    def toggle_folder(self):
        state = "normal" if self.custom.get() else "disabled"
        self.entry.configure(state=state)
        self.browse.configure(state=state)

    def choose_folder(self):
        chosen = filedialog.askdirectory(title="Pasta de jogo")
        if chosen:
            self.folder.set(chosen)

    def load(self):
        pack, online = load_pack()
        return pack, online, base_versions()

    def loaded(self, result):
        self.pack_data, online, self.versions = result
        if not self.versions:
            raise RuntimeError("Não encontrei versões do Fabulously Optimized.")
        self.combo["values"] = [v["label"] for v in self.versions]
        stable = next((i for i, v in enumerate(self.versions) if v["version"]["version_type"] == "release"), 0)
        self.combo.current(stable)
        self.set_busy(False)
        self.show("Pronto." if online else "Aviso: não li a lista do GitHub; a usar a lista incluída no instalador.")

    def start(self):
        minecraft_dir = default_minecraft_dir()
        if not minecraft_dir.is_dir():
            messagebox.showerror("Erro", "Não encontrei o .minecraft. Abre o Minecraft Launcher uma vez.")
            return
        custom = self.folder.get().strip() if self.custom.get() else ""
        game_dir = Path(custom) if custom else minecraft_dir
        if not messagebox.askokcancel("Antes de instalar", "Fecha o Minecraft e o Minecraft Launcher."):
            return
        base = self.versions[self.combo.current()]["version"]
        staging = tempfile.TemporaryDirectory()
        self.set_busy(True)

        def cancel():
            staging.cleanup()
            self.show("Instalação cancelada. Nada foi alterado.")
            self.set_busy(False)

        def confirm(plan):
            if plan["missing"] and not messagebox.askyesno(
                    "Mods em falta",
                    f"Ainda sem versão para o Minecraft {plan['game']}:\n\n• " + "\n• ".join(plan["missing"])
                    + "\n\nInstalar sem eles?"):
                return cancel()
            others = foreign_mods(game_dir, plan["files"])
            if others and not messagebox.askyesno(
                    "Outros mods",
                    f"A pasta mods tem {len(others)} mod(s) que não fazem parte do pack e podem causar erros.\n\n"
                    "Vão ser movidos para a pasta mamacos-backups. Continuar?"):
                return cancel()
            self.show("A instalar…", 100)
            self.run(lambda: finish(plan, others), done)

        def finish(plan, others):
            version_id = install_fabric(minecraft_dir, plan["game"], plan["loader"])
            apply_files(game_dir, plan["files"], others)
            name = self.pack_data.get("nome", "Mamacos ModPack")
            add_launcher_profile(minecraft_dir, name, plan["game"], version_id, game_dir)
            staging.cleanup()
            return f"{name} {plan['game']}"

        def done(profile):
            self.show("Instalado!", 100)
            self.set_busy(False)
            messagebox.showinfo("Instalado!", f"Abre o Minecraft Launcher e escolhe o perfil «{profile}».")

        self.run(lambda: prepare(base, self.pack_data, Path(staging.name), game_dir, self.progress), confirm)


if __name__ == "__main__":
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    App().mainloop()
