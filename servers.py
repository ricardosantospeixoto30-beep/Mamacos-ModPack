"""Lê e escreve o servers.dat (a lista de servidores do Multijogador, em formato NBT)."""
from __future__ import annotations

import io
import struct
from pathlib import Path

FIXED = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}  # tipo -> número de bytes
ARRAYS = {7: 1, 11: 4, 12: 8}                  # tipo -> bytes por elemento


def _take(stream, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("servers.dat incompleto")
    return data


def _string(stream) -> bytes:
    return _take(stream, struct.unpack(">H", _take(stream, 2))[0])


def _read(stream, kind: int):
    """Os valores que não interessam ficam em bytes, para serem escritos tal e qual."""
    if kind in FIXED:
        return _take(stream, FIXED[kind])
    if kind == 8:
        return _string(stream)
    if kind in ARRAYS:
        length = _take(stream, 4)
        return length + _take(stream, struct.unpack(">i", length)[0] * ARRAYS[kind])
    if kind == 9:
        item = _take(stream, 1)[0]
        return item, [_read(stream, item) for _ in range(struct.unpack(">i", _take(stream, 4))[0])]
    if kind == 10:
        compound = {}
        while (child := _take(stream, 1)[0]) != 0:
            name = _string(stream)
            compound[name] = (child, _read(stream, child))
        return compound
    raise ValueError("servers.dat num formato desconhecido")


def _write(kind: int, value) -> bytes:
    if kind == 8:
        return struct.pack(">H", len(value)) + value
    if kind == 9:
        item, entries = value
        return bytes([item]) + struct.pack(">i", len(entries)) + b"".join(_write(item, e) for e in entries)
    if kind == 10:
        return b"".join(bytes([k]) + _write(8, n) + _write(k, v) for n, (k, v) in value.items()) + b"\0"
    return value


def load(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    stream = io.BytesIO(path.read_bytes())
    if _take(stream, 1)[0] != 10:
        raise ValueError("servers.dat num formato desconhecido")
    _string(stream)
    return _read(stream, 10).get(b"servers", (9, (10, [])))[1][1]


def save(path: Path, servers: list[dict]) -> None:
    root = {b"servers": (9, (10, servers))}
    temporary = path.with_name(path.name + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_bytes(b"\x0a\x00\x00" + _write(10, root))
    temporary.replace(path)


def entry(name: str, ip: str) -> dict:
    return {b"name": (8, name.encode()), b"ip": (8, ip.encode())}


def _ip(server: dict) -> bytes:
    return server.get(b"ip", (8, b""))[1].lower()


def _hidden(server: dict) -> bool:
    """As ligações por «Ligação direta» ficam guardadas, mas não aparecem na lista."""
    return server.get(b"hidden", (1, b"\0"))[1] != b"\0"


def add(path: Path, new: list[dict]) -> int:
    """Junta os servidores que faltam (pelo IP). Nunca apaga os que já lá estão;
    um que esteja escondido passa a aparecer."""
    try:
        servers = load(path)
    except (ValueError, IndexError, TypeError, struct.error):
        return 0  # ficheiro estragado ou desconhecido: não se toca
    added = 0
    for server in new:
        ip = _ip(server)
        if not ip or _hidden(server):
            continue
        same = [i for i, old in enumerate(servers) if _ip(old) == ip]
        if any(not _hidden(servers[i]) for i in same):
            continue
        if same:
            servers[same[0]] = server
        else:
            servers.append(server)
        added += 1
    if added:
        save(path, servers)
    return added
