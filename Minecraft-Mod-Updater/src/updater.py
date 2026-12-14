from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_NAME = "Minecraft Mod Updater"
APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "MinecraftModUpdater"
APP_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_PATH = APP_DIR / "settings.json"
STATE_NAME = ".minecraft_mod_updater_state.json"
USER_AGENT = "MinecraftModUpdater/1.0 (personal mod updater)"


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json_atomic(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def http_json(url: str, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def download_file(url: str, destination: Path, expected_sha512=None, expected_sha1=None, timeout=60):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".download")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h512, h1 = hashlib.sha512(), hashlib.sha1()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response, temp.open("wb") as out:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                h512.update(chunk)
                h1.update(chunk)
        if expected_sha512 and h512.hexdigest().lower() != expected_sha512.lower():
            raise ValueError("A verificação SHA-512 do download falhou.")
        if expected_sha1 and h1.hexdigest().lower() != expected_sha1.lower():
            raise ValueError("A verificação SHA-1 do download falhou.")
        temp.replace(destination)
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def normalize_version(v):
    # Modrinth game versions normally use numeric dotted versions.
    return tuple(int(p) if p.isdigit() else p.lower() for p in v.replace("-", ".").split("."))


class Modrinth:
    API = "https://api.modrinth.com/v2"

    def __init__(self, timeout=25):
        self.timeout = timeout
        self.cache = {}

    def project_versions(self, slug):
        if slug not in self.cache:
            url = f"{self.API}/project/{urllib.parse.quote(slug)}/version"
            self.cache[slug] = http_json(url, self.timeout)
        return self.cache[slug]

    def available_game_versions(self, projects):
        versions = set()
        for mod in projects:
            if mod.get("source", "modrinth") != "modrinth" or not mod.get("enabled", True):
                continue
            try:
                for release in self.project_versions(mod["project"]):
                    if "fabric" in release.get("loaders", []):
                        versions.update(release.get("game_versions", []))
            except Exception:
                continue
        return sorted(versions, key=normalize_version, reverse=True)

    def choose_release(self, slug, game_version, include_beta=False, include_alpha=False):
        candidates = []
        for release in self.project_versions(slug):
            if game_version not in release.get("game_versions", []):
                continue
            if "fabric" not in release.get("loaders", []):
                continue
            channel = release.get("version_type", "release")
            if channel == "beta" and not include_beta:
                continue
            if channel == "alpha" and not include_alpha:
                continue
            files = release.get("files", [])
            primary = next((f for f in files if f.get("primary")), files[0] if files else None)
            if not primary or not primary.get("url") or not primary.get("filename", "").lower().endswith(".jar"):
                continue
            # Prefer stable, then newest published_at.
            rank = {"release": 3, "beta": 2, "alpha": 1}.get(channel, 0)
            candidates.append((rank, release.get("date_published", ""), release, primary))
        if not candidates:
            return None
        candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        _, _, release, file_info = candidates[0]
        return {"release": release, "file": file_info}


class UpdaterApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("920x650")
        self.minsize(820, 560)
        self.settings = read_json(SETTINGS_PATH, {})
        if not self.settings:
            self.settings = read_json(app_root() / "settings.json", {})
        self.settings.setdefault("ignored_projects", [])
        self.settings.setdefault("game_directories", {})
        self.settings.setdefault("include_beta", False)
        self.settings.setdefault("include_alpha", False)
        self.manifest = {"mods": []}
        self.client = Modrinth(self.settings.get("request_timeout_seconds", 25))
        self.rows = []
        self.game_version = tk.StringVar()
        self.status = tk.StringVar(value="Pronto.")
        self.directory_var = tk.StringVar()
        self._build_ui()
        self.after(250, self.load_manifest)

    def save_settings(self):
        write_json_atomic(SETTINGS_PATH, self.settings)

    def log(self, text):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.status.set(text)

    def run_bg(self, func, on_done=None):
        def worker():
            try:
                result = func()
                error = None
            except Exception as exc:
                result, error = None, exc
            self.after(0, lambda: self._finish_worker(result, error, on_done))
        threading.Thread(target=worker, daemon=True).start()

    def _finish_worker(self, result, error, callback):
        if error:
            self.log(f"Erro: {error}")
            messagebox.showerror(APP_NAME, str(error))
        elif callback:
            callback(result)

    def _build_ui(self):
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="Minecraft Mod Updater", font=("Segoe UI", 19, "bold")).pack(side="left")
        ttk.Label(header, text="Fabric • Modrinth", foreground="#777").pack(side="right", pady=8)

        controls = ttk.LabelFrame(outer, text="Instalação", padding=10)
        controls.pack(fill="x", pady=(14, 8))
        ttk.Label(controls, text="Versão do Minecraft:").grid(row=0, column=0, sticky="w")
        self.version_combo = ttk.Combobox(controls, textvariable=self.game_version, state="readonly", width=22)
        self.version_combo.grid(row=0, column=1, padx=8, sticky="w")
        self.version_combo.bind("<<ComboboxSelected>>", lambda e: self.refresh_status())
        ttk.Button(controls, text="Atualizar versões", command=self.refresh_versions).grid(row=0, column=2, padx=4)
        ttk.Label(controls, text="Pasta de jogo (Game Directory):").grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(controls, textvariable=self.directory_var).grid(row=1, column=1, columnspan=2, sticky="ew", padx=8, pady=(10, 0))
        ttk.Button(controls, text="Escolher…", command=self.choose_directory).grid(row=1, column=3, pady=(10, 0))
        controls.columnconfigure(1, weight=1)

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=6)
        ttk.Button(actions, text="Verificar mods", command=self.check_mods).pack(side="left")
        ttk.Button(actions, text="Gerir lista de mods / exceções", command=self.manage_mods).pack(side="left", padx=8)
        self.install_button = ttk.Button(actions, text="Instalar / Atualizar mods", command=self.install_updates)
        self.install_button.pack(side="right")

        table_frame = ttk.LabelFrame(outer, text="Estado dos mods", padding=8)
        table_frame.pack(fill="both", expand=True, pady=8)
        columns = ("name", "installed", "latest", "status")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", height=12)
        for col, title, width in [
            ("name", "Mod", 250), ("installed", "Ficheiro instalado", 250),
            ("latest", "Versão disponível", 170), ("status", "Estado", 180)
        ]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor="w")
        yscroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")

        log_frame = ttk.LabelFrame(outer, text="Atividade", padding=6)
        log_frame.pack(fill="x", pady=(4, 0))
        self.log_box = tk.Text(log_frame, height=5, wrap="word", state="disabled", font=("Consolas", 9))
        self.log_box.pack(fill="x")

    def manifest_url(self):
        return self.settings.get("manifest_url", "").strip()

    def load_manifest(self):
        url = self.manifest_url()
        local = app_root() / "mods.json"
        try:
            if url and "SEU_UTILIZADOR" not in url and "SEU_REPOSITORIO" not in url:
                data = http_json(url, self.settings.get("request_timeout_seconds", 25))
                self.log("Configuração carregada do GitHub.")
            else:
                data = read_json(local, {"mods": []})
                self.log("A usar mods.json local. Configura o URL do GitHub em settings.json.")
            if not isinstance(data.get("mods"), list):
                raise ValueError("O manifesto não contém uma lista 'mods'.")
            self.manifest = data
            self.populate_rows()
            self.refresh_versions()
        except Exception as exc:
            self.log(f"Não foi possível carregar o manifesto: {exc}")
            messagebox.showerror(APP_NAME, f"Não foi possível carregar mods.json:\n{exc}")

    def populate_rows(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.rows.clear()
        for mod in self.manifest.get("mods", []):
            if mod.get("enabled", True):
                self.rows.append({"mod": mod, "release": None, "status": "Por verificar"})
                self.tree.insert("", "end", iid=mod["project"], values=(mod.get("name", mod["project"]), "—", "—", "Por verificar"))

    def refresh_versions(self):
        self.log("A consultar versões Fabric disponíveis…")
        projects = self.manifest.get("mods", [])
        def task():
            return self.client.available_game_versions(projects)
        def done(versions):
            self.version_combo["values"] = versions
            if versions:
                current = self.game_version.get()
                if current not in versions:
                    self.game_version.set(versions[0])
                self.log(f"{len(versions)} versões do Minecraft encontradas.")
                self.refresh_status()
            else:
                self.log("Não foram encontradas versões. Verifica a ligação e os slugs dos projetos.")
        self.run_bg(task, done)

    def choose_directory(self):
        initial = self.directory_var.get() or str(Path.home())
        path = filedialog.askdirectory(initialdir=initial, title="Escolhe o Game Directory desta instalação Fabric")
        if path:
            self.directory_var.set(path)
            version = self.game_version.get()
            if version:
                self.settings["game_directories"][version] = path
                self.save_settings()

    def refresh_status(self):
        version = self.game_version.get()
        if not version:
            return
        saved = self.settings.get("game_directories", {}).get(version, "")
        self.directory_var.set(saved or "")
        self.log(f"Versão selecionada: Minecraft {version}. Escolhe o Game Directory correspondente e carrega em «Verificar mods».")

    def check_mods(self):
        version = self.game_version.get()
        if not version:
            messagebox.showwarning(APP_NAME, "Seleciona uma versão do Minecraft.")
            return
        self.log(f"A verificar mods para Minecraft {version}…")
        mods = [r["mod"] for r in self.rows]
        def task():
            results = []
            for mod in mods:
                project = mod["project"]
                if project in self.settings.get("ignored_projects", []):
                    results.append((project, None, "Ignorado"))
                    continue
                if mod.get("source") != "modrinth":
                    results.append((project, None, "Fonte por configurar"))
                    continue
                try:
                    choice = self.client.choose_release(project, version, self.settings["include_beta"], self.settings["include_alpha"])
                    results.append((project, choice, "Disponível" if choice else "Sem versão compatível"))
                except urllib.error.HTTPError as e:
                    results.append((project, None, f"Erro HTTP {e.code}"))
                except Exception as e:
                    results.append((project, None, f"Erro: {e}"))
            return results
        self.run_bg(task, self.apply_check_results)

    def installed_file_for(self, mod, game_dir):
        state = read_json(game_dir / STATE_NAME, {"managed": {}})
        known = state.get("managed", {}).get(mod["project"])
        if known and (game_dir / "mods" / known).exists():
            return known
        candidate = game_dir / "mods" / mod.get("installed_filename", "")
        if candidate.exists():
            return candidate.name
        return "—"

    def apply_check_results(self, results):
        version = self.game_version.get()
        game_dir = Path(self.directory_var.get()) if self.directory_var.get() else None
        lookup = {r["mod"]["project"]: r for r in self.rows}
        for project, choice, status in results:
            row = lookup.get(project)
            if not row:
                continue
            row["release"] = choice
            row["status"] = status
            mod = row["mod"]
            installed = self.installed_file_for(mod, game_dir) if game_dir and game_dir.exists() else "—"
            latest = choice["release"].get("version_number", "—") if choice else "—"
            if project in self.settings.get("ignored_projects", []):
                status = "Ignorado"
            self.tree.item(project, values=(mod.get("name", project), installed, latest, status))
        self.log("Verificação concluída. Mods sem versão compatível não bloqueiam os restantes.")

    def manage_mods(self):
        win = tk.Toplevel(self)
        win.title("Gerir mods e exceções")
        win.geometry("650x520")
        win.transient(self)
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Marca «Ignorar» para não atualizar esse mod. A lista começa vazia.", wraplength=600).pack(anchor="w", pady=(0, 10))
        canvas = tk.Canvas(frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        vars_by_project = {}
        for mod in self.manifest.get("mods", []):
            if not mod.get("enabled", True):
                continue
            project = mod["project"]
            var = tk.BooleanVar(value=project in self.settings.get("ignored_projects", []))
            vars_by_project[project] = var
            ttk.Checkbutton(inner, text=f'{mod.get("name", project)}  ({project})', variable=var).pack(anchor="w", pady=2)
        def save():
            self.settings["ignored_projects"] = [p for p, v in vars_by_project.items() if v.get()]
            self.save_settings()
            self.log(f'Exceções guardadas: {len(self.settings["ignored_projects"])} mod(s) ignorado(s).')
            win.destroy()
        ttk.Button(frame, text="Guardar alterações", command=save).pack(fill="x", pady=(10, 0))

    def install_updates(self):
        version = self.game_version.get()
        folder = self.directory_var.get().strip()
        if not version:
            messagebox.showwarning(APP_NAME, "Seleciona uma versão do Minecraft.")
            return
        if not folder or not Path(folder).exists():
            messagebox.showwarning(APP_NAME, "Escolhe a pasta Game Directory desta instalação do Minecraft.")
            return
        # Do not replace JARs while Minecraft may be using them.
        try:
            running = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq javaw.exe", "/NH"],
                capture_output=True, text=True, timeout=8
            ).stdout.lower()
            if "javaw.exe" in running:
                messagebox.showwarning(
                    APP_NAME,
                    "Foi detetado um processo javaw.exe. Fecha o Minecraft antes de atualizar os mods."
                )
                return
        except Exception:
            pass
        if not messagebox.askyesno(APP_NAME, f"Instalar/atualizar os mods compatíveis com Minecraft {version} em:\n{folder}\n\nO Minecraft deve estar fechado. Continuar?"):
            return
        self.install_button.configure(state="disabled")
        self.log("A preparar instalação…")
        def task():
            game_dir = Path(folder)
            mods_dir = game_dir / "mods"
            mods_dir.mkdir(parents=True, exist_ok=True)
            backup_dir = game_dir / "mod-updater-backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
            state_path = game_dir / STATE_NAME
            state = read_json(state_path, {"managed": {}})
            state.setdefault("managed", {})
            installed_count, skipped = 0, []
            for row in self.rows:
                mod = row["mod"]
                project = mod["project"]
                if project in self.settings.get("ignored_projects", []):
                    skipped.append(f'{mod.get("name", project)}: ignorado')
                    continue
                if mod.get("source") != "modrinth":
                    skipped.append(f'{mod.get("name", project)}: fonte por configurar')
                    continue
                choice = self.client.choose_release(project, version, self.settings["include_beta"], self.settings["include_alpha"])
                if not choice:
                    skipped.append(f'{mod.get("name", project)}: sem versão compatível')
                    continue
                file_info = choice["file"]
                filename = Path(file_info["filename"]).name
                dest = mods_dir / filename
                old_name = state["managed"].get(project) or mod.get("installed_filename")
                old_path = mods_dir / old_name if old_name else None
                if old_path and old_path.exists() and old_path.resolve() != dest.resolve():
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(old_path, backup_dir / old_path.name)
                    old_path.unlink()
                if dest.exists():
                    # Avoid re-downloading an identical file if the hash matches.
                    expected = file_info.get("hashes", {}).get("sha512")
                    if expected:
                        actual = hashlib.sha512(dest.read_bytes()).hexdigest()
                        if actual == expected:
                            state["managed"][project] = filename
                            continue
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest, backup_dir / dest.name)
                download_file(file_info["url"], dest, file_info.get("hashes", {}).get("sha512"), file_info.get("hashes", {}).get("sha1"))
                state["managed"][project] = filename
                installed_count += 1
            write_json_atomic(state_path, state)
            return installed_count, skipped, str(backup_dir) if backup_dir.exists() else None
        def done(result):
            self.install_button.configure(state="normal")
            count, skipped, backup = result
            self.log(f"Concluído: {count} mod(s) descarregados/atualizados.")
            if backup:
                self.log(f"Backup: {backup}")
            if skipped:
                self.log(f"{len(skipped)} mod(s) não instalados:")
                for item in skipped:
                    self.log(" • " + item)
            messagebox.showinfo(APP_NAME, f"Operação concluída.\nMods atualizados/instalados: {count}\nMods ignorados ou indisponíveis: {len(skipped)}\n\nOs mods sem versão compatível não bloquearam os restantes.")
            self.check_mods()
        self.run_bg(task, done)


if __name__ == "__main__":
    UpdaterApp().mainloop()
