"""Janela do instalador, com o aspeto do instalador do Fabulously Optimized."""
from __future__ import annotations

import queue
import sys
import tempfile
import threading
import tkinter as tk
import urllib.error
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw, ImageTk

import instalador as core

# Cores do tema escuro do instalador do FO (Catppuccin Macchiato).
BASE, SURFACE0, SURFACE1, OVERLAY = "#24273a", "#363a4f", "#494d64", "#6e738d"
TEXT, BLUE, RED, GREEN = "#cad3f5", "#8aadf4", "#ed8796", "#a6da95"
FAMILY = "Segoe UI"
WIDTH, HEIGHT = 600, 340  # altura mínima; a janela cresce com as opções
VERSION = "1.0.0"  # aparece no canto, para se saber que .exe está a correr
PLACEHOLDER = "Deixar vazio para instalação padrão"
HELP = ("Cada entrada é uma versão do Fabulously Optimized para uma versão do Minecraft. "
        "A que aparece escolhida é a estável mais recente.")


class Painter(tk.Canvas):
    """Canvas com retângulos arredondados e ícones suavizados."""

    def __init__(self, master, width, height, scale):
        super().__init__(master, width=round(width * scale), height=round(height * scale),
                         bg=BASE, highlightthickness=0)
        self.s = scale
        self.cache: dict = {}
        self.actions: dict = {}
        self.on_miss = None  # clique fora de qualquer botão
        # Um único tratamento por clique: redesenhar a janela a meio não dispara um segundo.
        self.bind("<Button-1>", self.dispatch)

    def dispatch(self, _event):
        tags = self.gettags("current")
        for tag in tags:
            if tag in self.actions:
                return self.actions[tag]()
        if self.on_miss:
            self.on_miss(tags)

    def font(self, size, bold=False):
        return (FAMILY, -round(size * self.s), "bold" if bold else "normal")

    def image(self, key, width, height, draw):
        if key not in self.cache:
            size = (max(1, round(width * self.s)), max(1, round(height * self.s)))
            big = Image.new("RGBA", (size[0] * 4, size[1] * 4), (0, 0, 0, 0))
            draw(ImageDraw.Draw(big), 4 * self.s)
            self.cache[key] = ImageTk.PhotoImage(big.resize(size, Image.LANCZOS), master=self)
        return self.cache[key]

    def put(self, x, y, image, tags=()):
        self.create_image(round(x * self.s), round(y * self.s), image=image, anchor="nw", tags=tags)

    def box(self, x, y, w, h, radius, fill, outline=None, tags=()):
        def draw(d, k):
            d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius * k, fill=fill,
                                outline=outline, width=round(k) if outline else 0)
        self.put(x, y, self.image(("box", w, h, radius, fill, outline), w, h, draw), tags)

    def text(self, x, y, value, size=16, fill=TEXT, bold=False, anchor="center", width=0, tags=()):
        return self.create_text(round(x * self.s), round(y * self.s), text=value, fill=fill, anchor=anchor,
                                font=self.font(size, bold), width=round(width * self.s),
                                justify="center", tags=tags)

    def clickable(self, tag, command):
        self.actions[tag] = command
        self.tag_bind(tag, "<Enter>", lambda e: self.configure(cursor="hand2"))
        self.tag_bind(tag, "<Leave>", lambda e: self.configure(cursor=""))

    def pill(self, x, y, w, h, label, command, tag, enabled=True, primary=True):
        fill = (BLUE if primary else SURFACE1) if enabled else SURFACE0
        color = (BASE if primary else TEXT) if enabled else OVERLAY
        self.box(x, y, w, h, h / 2, fill, tags=(tag,))
        self.text(x + w / 2, y + h / 2, label, fill=color, tags=(tag,))
        if enabled:
            self.clickable(tag, command)


def ask(app, title, message, buttons):
    """Diálogo no mesmo estilo. Devolve o índice do botão, ou None se for fechado."""
    window = tk.Toplevel(app, bg=BASE)
    window.title(title)
    window.resizable(False, False)
    window.transient(app)
    result = [None]
    canvas = Painter(window, 440, 100, app.s)
    label = canvas.text(220, 24, message, size=15, anchor="n", width=390)
    bottom = canvas.bbox(label)[3] / app.s
    width = (400 - 10 * (len(buttons) - 1)) / len(buttons)

    def choose(index):
        result[0] = index
        window.destroy()

    for i, name in enumerate(buttons):
        canvas.pill(20 + i * (width + 10), bottom + 24, width, 40, name,
                    lambda i=i: choose(i), f"b{i}", primary=(i == 0))
    canvas.configure(height=round((bottom + 84) * app.s))
    canvas.pack()
    window.geometry(f"+{app.winfo_rootx() + 60}+{app.winfo_rooty() + 40}")
    window.wait_visibility()
    window.grab_set()
    app.wait_window(window)
    return result[0]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Mamacos ModPack Installer")
        self.configure(bg=BASE)
        self.resizable(False, False)
        icon = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "icone.ico"
        if sys.platform == "win32" and icon.is_file():
            self.iconbitmap(default=str(icon))  # também passa para os diálogos
        self.s = max(1.0, self.winfo_fpixels("1i") / 96)
        self.ui = Painter(self, WIDTH, HEIGHT, self.s)
        self.ui.pack()
        self.ui.on_miss = self.click_outside
        self.bind("<MouseWheel>", self.wheel)

        self.events: queue.Queue = queue.Queue()
        self.versions: list[dict] = []
        self.pack_data: dict = {}
        self.selected = 0
        self.isolate = False
        self.open = None  # lista aberta: "version", "source" ou nenhuma
        self.first = 0  # primeira entrada visível na lista aberta
        self.copy = False
        self.sources: list[dict] = []
        self.source = 0
        self.screen = "form"  # form | working | done | error
        self.height = self.wanted = HEIGHT
        self.animating = False
        self.updating = False
        self.message, self.percent = "A carregar versões…", 0

        self.entry = tk.Entry(self.ui, bg=BASE, fg=OVERLAY, insertbackground=TEXT, relief="flat",
                              highlightthickness=0, bd=0, font=self.ui.font(16))
        self.entry.insert(0, PLACEHOLDER)
        self.placeholder = True
        self.entry.bind("<FocusIn>", self.focus_entry)
        self.entry.bind("<FocusOut>", self.blur_entry)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.render()
        self.run(self.load, self.loaded)
        self.poll()

    def report_callback_exception(self, _type, error, _traceback):
        """Sem isto, no .exe os erros da janela desaparecem sem deixar rasto."""
        messagebox.showerror("Erro na janela", f"v{VERSION}: {type(error).__name__}: {error}")

    # ------------------------------------------------------------ desenho

    def render(self):
        ui = self.ui
        ui.delete("all")
        ui.actions.clear()
        ui.configure(cursor="")
        ui.text(300, 52, self.pack_data.get("nome", "Mamacos ModPack"), size=24, bold=True)
        getattr(self, f"draw_{self.screen}")()
        ui.text(590, self.wanted - 10, f"v{VERSION}", size=11, fill=OVERLAY, anchor="se")
        if self.wanted != self.height and not self.animating:
            self.animate()

    def animate(self):
        """Aproxima a altura da janela da pretendida, em passos pequenos."""
        difference = self.wanted - self.height
        self.animating = abs(difference) > 2
        self.height = self.height + difference * 0.35 if self.animating else self.wanted
        self.ui.configure(height=round(self.height * self.s))
        if self.animating:
            self.after(15, self.animate)

    def checkbox(self, y, checked, parts, command, tag):
        """parts: lista de (texto, é_código)."""
        ui = self.ui
        if checked:
            def check(d, k):
                d.rounded_rectangle((0, 0, 16 * k - 1, 16 * k - 1), 4 * k, fill=BLUE)
                d.line([(3.5 * k, 8 * k), (6.5 * k, 11 * k), (12.5 * k, 5 * k)], fill="white",
                       width=round(2 * k), joint="curve")
            ui.put(86, y - 8, ui.image("checked", 16, 16, check), (tag,))
        else:
            ui.box(86, y - 8, 16, 16, 4, BASE, OVERLAY, tags=(tag,))
        x = 112
        for value, code in parts:
            item = ui.text(x, y, value, size=15, anchor="w", tags=(tag,))
            if code:
                ui.itemconfigure(item, font=("Consolas", -round(15 * self.s)))
                left, _, right, _ = ui.bbox(item)
                ui.box(left / self.s - 1, y - 11, (right - left) / self.s + 2, 22, 3, SURFACE0, tags=(tag,))
                ui.tag_raise(item)
            x = ui.bbox(item)[2] / self.s
        ui.clickable(tag, command)

    def combo(self, top, name, label, filled=True):
        ui = self.ui
        tag = f"combo_{name}"
        ui.box(86, top, 390, 42, 6, BASE, BLUE if self.open == name else SURFACE1, tags=(tag,))
        ui.text(99, top + 21, label, anchor="w", fill=TEXT if filled else OVERLAY, tags=(tag,))

        def chevron(d, k):
            d.line([(2 * k, 3 * k), (7 * k, 8 * k), (12 * k, 3 * k)], fill=OVERLAY, width=round(1.6 * k), joint="curve")
        ui.put(450, top + 16, ui.image("chevron", 14, 11, chevron), (tag,))
        ui.clickable(tag, lambda: self.toggle_list(name))

    def dropdown(self, top, labels, selected):
        ui = self.ui
        rows = labels[self.first:self.first + 5]
        ui.box(86, top, 390, 36 * len(rows) + 8, 6, SURFACE0, SURFACE1, tags=("list",))
        for i, label in enumerate(rows):
            index, row = self.first + i, top + 4 + 36 * i
            tag = f"row{index}"
            ui.box(90, row, 382, 36, 4, SURFACE1 if index == selected else SURFACE0, tags=("list", tag))
            ui.text(99, row + 18, label, anchor="w", tags=("list", tag))
            ui.clickable(tag, lambda index=index: self.pick(index))
        if len(labels) > 5:
            height = 36 * len(rows)
            thumb = height * len(rows) / len(labels)
            ui.box(468, top + 4 + (height - thumb) * self.first / (len(labels) - 5), 4, thumb, 2, OVERLAY,
                   tags=("list",))

    def folder_button(self, y, command, tag):
        ui = self.ui

        def folder(d, k):
            d.line([(2 * k, 5 * k), (10 * k, 5 * k), (13 * k, 8 * k)], fill=TEXT, width=round(2 * k))
            d.rounded_rectangle((2 * k, 8 * k, 26 * k, 23 * k), 3 * k, outline=TEXT, width=round(2 * k))
            d.line([(2 * k, 9 * k), (2 * k, 6 * k)], fill=TEXT, width=round(2 * k))
        ui.put(486, y + 7, ui.image("folder", 28, 28, folder), (tag,))
        ui.box(486, y + 7, 28, 28, 0, None, tags=(tag,))
        ui.clickable(tag, command)

    def source_label(self, source):
        name = source["name"] if len(source["name"]) <= 30 else source["name"][:29] + "…"
        return f"{name} ({source['count']} ficheiros)"

    def draw_form(self):
        ui = self.ui
        ready = bool(self.versions)
        top = 100
        updated = self.updated_on() if ready else None

        self.combo(top, "version", self.versions[self.selected]["label"] if ready else "A carregar versões…", ready)

        def circle(d, k):
            d.ellipse((k, k, 27 * k, 27 * k), outline=TEXT, width=round(2 * k))
        ui.put(486, top + 7, ui.image("help", 28, 28, circle), ("help",))
        ui.text(500, top + 20, "?", size=17, tags=("help",))
        ui.clickable("help", lambda: ask(self, "Ajuda", HELP, ["OK"]))

        y = top + 68
        self.checkbox(y, self.isolate, (("Usar um ficheiro ", False), (".minecraft", True),
                                        (" diferente para esta versão?", False)), self.toggle_isolate, "isolate")
        if self.isolate:  # a pasta só aparece com a caixa marcada
            field = y + 26
            focused = self.focus_get() is self.entry
            ui.box(86, field, 390, 42, 6, BASE, BLUE if focused else SURFACE1)
            if not self.open:
                ui.create_window(round(99 * self.s), round((field + 21) * self.s), window=self.entry,
                                 anchor="w", width=round(364 * self.s))
            self.folder_button(field, self.browse, "browse")
            y += 52

        y += 36
        self.checkbox(y, self.copy, (("Copiar schematics, shaders, etc. de outro perfil?", False),),
                      self.toggle_copy, "copy")
        source_top = y + 26
        if self.copy:
            label = self.source_label(self.sources[self.source]) if self.sources else "Nada encontrado: escolhe a pasta"
            self.combo(source_top, "source", label, bool(self.sources))
            self.folder_button(source_top, self.browse_source, "browse_source")
            y += 52

        button = y + 28
        if updated:
            ui.box(86, y + 24, 428, 48, 6, SURFACE0, GREEN)
            ui.text(300, y + 39, "Este perfil já está instalado: vai só ser atualizado.", size=13, fill=GREEN)
            ui.text(300, y + 57, f"Última instalação ou atualização: {updated}", size=11)
            button = y + 86
        self.wanted = max(HEIGHT, button + 100)
        ui.pill(86, button, 428, 40, "Atualizar!" if updated else "Instalar!",
                self.start, "install", enabled=ready)
        ui.text(300, button + 62, self.message, size=12, fill=OVERLAY, width=428)

        if self.open == "version":
            labels = [v["label"] + ("  •  instalada" if self.installed_in(i) else "")
                      for i, v in enumerate(self.versions)]
            self.dropdown(top + 46, labels, self.selected)
        elif self.open == "source" and self.sources:
            # A lista abre para cima para caber sempre na janela.
            labels = [self.source_label(s) for s in self.sources]
            self.dropdown(source_top - 36 * min(len(labels), 5) - 12, labels, self.source)

    def target(self, index):
        """(versão do Minecraft, pasta de jogo) para uma entrada da lista, com as opções atuais."""
        name = self.pack_data.get("nome", "Mamacos ModPack")
        game = core.game_version_of(self.versions[index]["version"])
        typed = "" if self.placeholder else self.entry.get()
        return game, core.target_dir(core.default_minecraft_dir(), name, game, self.isolate, typed)

    def installed_in(self, index):
        """A pasta onde esta versão seria instalada, se já a tiver."""
        try:
            game, game_dir = self.target(index)
            return game_dir if core.installed_game(game_dir, core.default_minecraft_dir()) == game else None
        except (OSError, KeyError):
            return None

    def updated_on(self):
        game_dir = self.installed_in(self.selected)
        if not game_dir:
            return None
        moment = datetime.fromtimestamp((game_dir / core.STATE_FILE).stat().st_mtime)
        return moment.strftime("%d/%m/%Y às %H:%M")

    def draw_working(self):
        ui = self.ui
        ui.text(300, 140, "A atualizar…" if self.updating else "A instalar…", size=18)
        ui.box(76, 170, 448, 12, 6, SURFACE1)
        if self.percent:
            ui.box(76, 170, max(12, 448 * self.percent // 100), 12, 6, BLUE)
        ui.text(300, 210, self.message, size=14, width=448)

    def draw_done(self):
        self.ui.text(300, 140, self.message, size=18, width=448)
        self.ui.pill(86, 210, 428, 40, "Voltar à página inicial", self.home, "home")

    def draw_error(self):
        self.wanted = 390
        self.ui.text(300, 170, self.message, size=15, fill=RED, width=480)
        self.ui.pill(86, 290, 428, 40, "Voltar à página inicial", self.home, "home")

    # ------------------------------------------------------------ ações

    def toggle_list(self, name):
        entries = self.versions if name == "version" else self.sources
        if entries:
            self.open = None if self.open == name else name
            selected = self.selected if name == "version" else self.source
            self.first = max(0, min(selected, len(entries) - 5))
            self.focus_set()
            self.render()

    def pick(self, index):
        if self.open == "version":
            self.selected = index
        else:
            self.source = index
        self.open = None
        self.render()

    def click_outside(self, tags):
        if self.open and "list" not in tags:
            self.open = None
            self.render()

    def wheel(self, event):
        if self.open:
            total = len(self.versions if self.open == "version" else self.sources)
            step = -1 if event.delta > 0 else 1
            self.first = max(0, min(self.first + step, total - 5))
            self.render()

    def toggle_isolate(self):
        self.isolate, self.open = not self.isolate, None
        self.focus_set()
        self.render()

    def toggle_copy(self):
        self.copy, self.open = not self.copy, None
        if self.copy:
            self.sources, self.source = core.find_sources(core.default_minecraft_dir()), 0
        self.focus_set()
        self.render()

    def browse_source(self):
        chosen = filedialog.askdirectory(title="Pasta do perfil de onde copiar")
        if not chosen:
            return
        path = Path(chosen)
        count = len(core.user_files(path))
        if not count:
            folders = ", ".join(core.USER_FOLDERS)
            ask(self, "Sem ficheiros", f"Essa pasta não tem nada em: {folders}.", ["OK"])
            return
        self.sources.insert(0, {"name": path.name, "path": path, "count": count})
        self.source, self.open = 0, None
        self.render()

    def focus_entry(self, _event):
        if self.placeholder:
            self.entry.delete(0, "end")
            self.entry.configure(fg=TEXT)
            self.placeholder = False

    def blur_entry(self, _event):
        if not self.entry.get().strip():
            self.set_folder("")
        if self.screen == "form" and not self.open:
            self.after_idle(self.render)  # o botão pode passar a «Atualizar!»

    def set_folder(self, value):
        self.entry.delete(0, "end")
        self.placeholder = not value
        self.entry.insert(0, value or PLACEHOLDER)
        self.entry.configure(fg=TEXT if value else OVERLAY)

    def browse(self):
        chosen = filedialog.askdirectory(title="Pasta de jogo")
        if chosen:
            self.set_folder(chosen)
            self.render()

    def home(self):
        self.screen, self.message = "form", ""
        if not self.versions:  # o arranque falhou (sem internet, p. ex.): tenta outra vez
            self.message = "A carregar versões…"
            self.run(self.load, self.loaded)
        self.render()

    def close(self):
        if self.screen != "working" or ask(self, "Sair?", "A instalação está em andamento. Queres mesmo sair?",
                                           ["Continuar a instalar", "Sair"]) == 1:
            self.destroy()

    # ------------------------------------------------------------ tarefas
    # As threads nunca mexem na janela: enviam pedidos para uma fila.

    def poll(self):
        self.after(100, self.poll)
        while not self.events.empty():
            callback, args = self.events.get()
            callback(*args)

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
        self.message, self.percent = message, percent
        self.render()

    def fail(self, error):
        if isinstance(error, PermissionError):
            text = f"Não consegui alterar um ficheiro. Fecha o Minecraft e o Launcher e tenta de novo.\n\n{error}"
        elif isinstance(error, urllib.error.URLError):
            text = f"Falha na ligação à internet.\n\n{error}"
        else:
            text = str(error)
        self.screen, self.message = "error", text
        self.render()

    def load(self):
        return core.load_pack(), core.base_versions()

    def loaded(self, result):
        self.pack_data, self.versions = result
        if not self.versions:
            raise RuntimeError("Não encontrei versões do Fabulously Optimized.")
        self.selected = next((i for i, v in enumerate(self.versions)
                              if v["version"]["version_type"] == "release"), 0)
        self.first = max(0, min(self.selected, len(self.versions) - 5))
        self.show("Pronto.")

    def start(self):
        if not core.default_minecraft_dir().is_dir():
            ask(self, "Launcher", "Não encontrei o .minecraft. Abre o Minecraft Launcher uma vez.", ["OK"])
            return
        self.open = None
        self.updating = bool(self.installed_in(self.selected))
        self.screen = "working"
        self.show("A verificar se o Minecraft está aberto…")
        self.run(core.running_minecraft, self.checked)

    def checked(self, found):
        if not found["game"] and not found["launcher"]:
            return self.install()
        what = " e o ".join(name for name, key in (("Minecraft", "game"), ("Minecraft Launcher", "launcher"))
                            if found[key])
        choice = ask(self, "Fecha antes de instalar", f"Tens o {what} aberto. É preciso fechar para instalar.",
                     ["Fechar por mim", "Eu fecho"])
        if choice != 0:
            return self.home()
        self.show("A fechar…")
        self.run(core.close_minecraft, lambda _: self.install())

    def install(self):
        minecraft_dir = core.default_minecraft_dir()
        name = self.pack_data.get("nome", "Mamacos ModPack")
        base = self.versions[self.selected]["version"]
        isolate = self.isolate
        typed = "" if self.placeholder else self.entry.get()
        game = core.game_version_of(base)
        game_dir = core.target_dir(minecraft_dir, name, game, isolate, typed)
        title = f"{name} {game}" if isolate else name
        staging = tempfile.TemporaryDirectory()
        source = self.sources[self.source]["path"] if self.copy and self.sources else None

        def cancel():
            staging.cleanup()
            self.screen = "form"
            self.show("Instalação cancelada. Nada foi alterado.")

        def confirm(plan):
            if plan["missing"] and ask(
                    self, "Mods em falta",
                    f"Não encontrados para o Minecraft {plan['game']}:\n\n• " + "\n• ".join(plan["missing"])
                    + "\n\nInstalar sem eles?", ["Instalar", "Cancelar"]) != 0:
                return cancel()
            others = core.foreign_mods(game_dir, plan["files"])
            if others:
                names = "\n".join("• " + p.removeprefix("mods/") for p in others[:8])
                if len(others) > 8:
                    names += f"\n… e mais {len(others) - 8}"
                choice = ask(self, "Outros mods",
                             f"Há mods que não fazem parte do pack:\n\n{names}\n\nSe o jogo não abrir, "
                             "guarda-os à parte (vão para mamacos-backups).",
                             ["Guardar à parte", "Manter", "Cancelar"])
                if choice not in (0, 1):
                    return cancel()
                if choice == 1:
                    others = []
            self.show("A atualizar o perfil…" if self.updating else "A instalar o Fabric e o perfil…", 100)
            self.run(lambda: finish(plan, others), done)

        def finish(plan, others):
            update = core.installed_game(game_dir, minecraft_dir) == plan["game"]
            new, old = core.mod_changes(game_dir, plan["files"])
            version_id = core.install_fabric(minecraft_dir, plan["game"], plan["loader"])
            core.apply_files(game_dir, plan["files"], others, plan["game"])
            copied = core.copy_user_files(source, game_dir) if source else None
            core.add_launcher_profile(minecraft_dir, title, version_id, game_dir)
            staging.cleanup()
            if not update:
                summary = "Instalado!"
            elif new or old:
                summary = f"Atualizado! Mods novos ou atualizados: {new}. Versões antigas retiradas: {old}."
            else:
                summary = "Os mods já estavam todos atualizados."
            return summary, copied

        def done(result):
            summary, copied = result
            self.screen = "done"
            extra = "" if copied is None else f" Ficheiros copiados: {copied}."
            self.show(f"{summary}\n\nAbre o Minecraft Launcher e escolhe o perfil «{title}».{extra}")

        self.run(lambda: core.prepare(base, self.pack_data, Path(staging.name), game_dir, self.progress), confirm)


if __name__ == "__main__":
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    App().mainloop()
