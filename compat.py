"""Lê as regras de cada mod (fabric.mod.json) e procura versões que funcionem em conjunto.

É o mesmo tipo de verificação que o Fabric faz ao abrir o jogo: "depends" (precisa de)
e "breaks" (incompatível com).
"""
from __future__ import annotations

import heapq
import io
import json
import re
import zipfile
from pathlib import Path

IGNORED = {"minecraft", "java", "fabricloader"}  # o Modrinth já filtra pela versão do jogo
REMOVE_COST = 30    # retirar um mod só compensa depois de recuar muitas versões
MAX_CHECKS = 30000  # limite de combinações experimentadas


def _read(archive: zipfile.ZipFile, found: list) -> None:
    try:
        info = json.loads(archive.read("fabric.mod.json").decode("utf-8-sig"), strict=False)
    except (KeyError, ValueError):
        return
    if info.get("environment") == "server":
        return
    found.append(info)
    for nested in info.get("jars", []):
        try:
            with zipfile.ZipFile(io.BytesIO(archive.read(nested["file"]))) as inner:
                _read(inner, found)
        except (KeyError, zipfile.BadZipFile):
            pass


def read_jar(path: Path) -> list[dict]:
    """O mod e os que vêm dentro dele."""
    found: list[dict] = []
    try:
        with zipfile.ZipFile(path) as archive:
            _read(archive, found)
    except (OSError, zipfile.BadZipFile):
        pass
    return found


def parse(version: str):
    """(números, pré-lançamento) ou None se não for um número de versão normal."""
    core, dash, pre = version.split("+")[0].partition("-")
    try:
        numbers = tuple(int(n) for n in core.split("."))
    except ValueError:
        return None
    return numbers, (pre if dash else None)


def key(parsed):
    numbers, pre = parsed
    numbers = numbers + (0,) * (6 - len(numbers))
    if pre is None:
        return numbers, 1, ()
    return numbers, 0, tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".") if p)


def _term(version: str, term: str) -> bool | None:
    if term in ("*", ""):
        return True
    operator, wanted = re.match(r"(>=|<=|>|<|=|~|\^)?(.*)", term).groups()
    have = parse(version)
    if re.search(r"\.[xX*](?=$|\.)", wanted):
        prefix = [p for p in wanted.split(".") if p not in ("x", "X", "*")]
        return None if have is None else [str(n) for n in have[0]][:len(prefix)] == prefix
    want = parse(wanted)
    if have is None or want is None:
        return version == wanted if operator in (None, "=") else None
    a, b = key(have), key(want)
    if operator in (None, "="):
        return a == b
    if operator in ("~", "^"):
        numbers = want[0] + (0,)
        upper = (numbers[0], numbers[1] + 1) if operator == "~" else (numbers[0] + 1,)
        return b <= a < key((upper, ""))
    return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[operator]


def matches(version: str, predicate) -> bool | None:
    """Uma lista significa "ou"; termos separados por espaços significam "e". None = não sei."""
    results = []
    for option in predicate if isinstance(predicate, list) else [predicate]:
        terms = [_term(version, t) for t in option.split()] or [True]
        results.append(False if False in terms else None if None in terms else True)
    return True if True in results else None if None in results else False


def apply_overrides(info: dict, overrides: dict) -> dict:
    """config/fabric_loader_dependencies.json, que o FO usa para corrigir regras de alguns mods."""
    changes = overrides.get(info.get("id"))
    if not changes:
        return info
    info = dict(info)
    for name, value in changes.items():
        field = name.lstrip("+-")
        if name.startswith("+"):
            info[field] = {**info.get(field, {}), **value}
        elif name.startswith("-"):
            info[field] = {k: v for k, v in info.get(field, {}).items() if k not in value}
        else:
            info[field] = value
    return info


def conflicts(mods: dict[str, list[dict]], overrides: dict) -> list[tuple]:
    """Lista de (mod que se queixa, "depends"/"breaks", id, mod em causa ou None)."""
    selected: dict[str, tuple] = {}  # id -> (ordem, versão, jar, informação); ganha a mais recente
    for jar, infos in mods.items():
        for info in infos:
            version = str(info.get("version", ""))
            parsed = parse(version)
            order = (1, key(parsed)) if parsed else (0, ())
            for name in [info.get("id"), *info.get("provides", [])]:
                if name and (name not in selected or order > selected[name][0]):
                    selected[name] = (order, version, jar, info)
    problems = []
    for name, (_, _, jar, info) in selected.items():
        if info.get("id") != name:
            continue
        info = apply_overrides(info, overrides)
        for kind, bad in (("depends", False), ("breaks", True)):
            for other, predicate in info.get(kind, {}).items():
                if other in IGNORED:
                    continue
                if other not in selected:
                    if kind == "depends":
                        problems.append((jar, kind, other, None))
                elif matches(selected[other][1], predicate) is bad:
                    problems.append((jar, kind, other, selected[other][2]))
    return problems


def solve(mods: dict, overrides: dict, ignore: set, adjustable: set, removable: set,
          alternatives, load) -> dict | None:
    """Procura a combinação sem conflitos que recua o menor número de versões.

    Começa com tudo na versão mais recente. Quando dois mods não se entendem, experimenta
    recuar uma versão a um ou a outro, e repete, sem limite de quantos mods mudam.
    Devolve {jar: versão escolhida, ou None para retirar}; None se não houver solução.
    """
    start: tuple = ()  # ((jar, quantas versões recuou), ...)
    queue, seen, order = [(0, 0, start)], {start}, 0
    while queue and order < MAX_CHECKS:
        cost, _, state = heapq.heappop(queue)
        steps = dict(state)
        current, chosen = dict(mods), {}
        for jar, step in steps.items():
            options = alternatives(jar) if jar in adjustable else []
            if step <= len(options):
                chosen[jar] = options[step - 1]
                current[jar] = load(chosen[jar])
            else:
                chosen[jar] = None
                del current[jar]
        problems = [p for p in conflicts(current, overrides) if p not in ignore]
        if not problems:
            return chosen
        owner, _, _, target = problems[0]
        for jar in (owner, target):
            if jar is None or (jar in chosen and chosen[jar] is None):
                continue
            step = steps.get(jar, 0) + 1
            if jar in adjustable and step <= len(alternatives(jar)):
                extra_cost = 1
            elif jar in removable:
                step = len(alternatives(jar) if jar in adjustable else []) + 1
                extra_cost = REMOVE_COST
            else:
                continue
            following = tuple(sorted({**steps, jar: step}.items()))
            if following not in seen:
                seen.add(following)
                order += 1
                heapq.heappush(queue, (cost + extra_cost, order, following))
    return None
