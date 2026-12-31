"""Чтение файлов из хранилища установленной игры (CASC). Только чтение, без сети.

Путь к файлу: имя -> таблица имён (MNDX, внутри сжатые деревья Marisa) -> ключ содержимого
-> таблица encoding -> ключ блока -> индекс -> место в data.NNN -> распаковка BLTE.
"""
import struct
import zlib
from pathlib import Path


class CascError(Exception):
    pass


class _Reader:
    def __init__(self, data, pos):
        self.data, self.pos = data, pos

    def number(self, fmt):
        value = struct.unpack_from(fmt, self.data, self.pos)[0]
        self.pos += struct.calcsize(fmt)
        return value

    def vector(self):
        size = self.number("<Q")
        data = self.data[self.pos:self.pos + size]
        self.pos += (size + 7) & ~7
        return data


class _Bits:
    def __init__(self, reader):
        raw = reader.vector()
        size, ones = reader.number("<I"), reader.number("<I")
        for _ in range(3):              # готовые таблицы rank/select: считаем сами
            reader.vector()
        text = bin(int.from_bytes(raw, "little"))[2:].rjust(len(raw) * 8, "0")[::-1]
        self.bits, self.rank, count = text[:size], [], 0
        for bit in self.bits:
            self.rank.append(count)
            count += bit == "1"
        if count != ones:
            raise CascError("таблица имён повреждена или в новом формате")
        self.ones = ones

    def __getitem__(self, i):
        return self.bits[i] == "1"


class _Trie:
    """Дерево Marisa: общие начала строк и хвосты хранятся один раз."""

    def __init__(self, reader):
        louds, self.terminal, self.link = _Bits(reader), _Bits(reader), _Bits(reader)
        self.bases = reader.vector()
        self.extra, self.width = reader.vector(), reader.number("<I")
        self.mask = reader.number("<I")
        reader.number("<Q")
        self.tail, self.tail_end = reader.vector(), _Bits(reader)
        self.next = _Trie(reader) if self.link.ones and not self.tail else None
        reader.vector(), reader.number("<I"), reader.number("<I")
        self.size = len(self.link.bits)
        self.parent, node, child = [0] * (self.size + 2), -1, 0
        for bit in louds.bits:
            if bit == "1":
                self.parent[child] = node
                child += 1
            else:
                node += 1

    def _label(self, node):
        if not self.link[node]:
            return self.bases[node:node + 1]
        bit = self.link.rank[node] * self.width
        extra = int.from_bytes(self.extra[bit // 8:bit // 8 + 9], "little") >> bit % 8 & self.mask
        link = self.bases[node] | extra << 8
        if self.next:
            return self.next._upwards(link)
        if self.tail_end.bits:
            end = link
            while not self.tail_end[end]:
                end += 1
            return self.tail[link:end + 1]
        return self.tail[link:self.tail.index(b"\0", link)]

    def _upwards(self, node):
        out = b""
        while node > 0:
            out += self._label(node)
            node = self.parent[node]
        return out

    def keys(self):
        full = [b""] * self.size
        for node in range(1, self.size):
            full[node] = full[self.parent[node]] + self._label(node)
        return [full[n] for n in range(self.size) if self.terminal[n]]


def _blte(data):
    if data[:4] != b"BLTE":
        raise CascError("неизвестный формат блока")
    header = struct.unpack_from(">I", data, 4)[0]
    if header:
        count = int.from_bytes(data[9:12], "big")
        sizes = [struct.unpack_from(">I", data, 12 + 24 * i)[0] for i in range(count)]
        pos = header
    else:
        sizes, pos = [len(data) - 8], 8
    out = []
    for size in sizes:
        mode, body = data[pos:pos + 1], data[pos + 1:pos + size]
        pos += size
        if mode == b"N":
            out.append(body)
        elif mode == b"Z":
            out.append(zlib.decompress(body))
        else:
            raise CascError("неподдерживаемое сжатие %r" % mode)
    return b"".join(out)


class Storage:
    def __init__(self, game):
        self.game = Path(game)
        info = self.game / ".build.info"
        if not info.is_file():
            raise CascError("в папке %s нет установленной StarCraft II" % game)
        lines = info.read_text("utf-8").splitlines()
        columns = [c.split("!")[0] for c in lines[0].split("|")]
        builds = [dict(zip(columns, line.split("|"))) for line in lines[1:] if line]
        key = next((b for b in builds if b.get("Active") == "1"), builds[0])["Build Key"]
        config = {}
        path = self.game / "SC2Data" / "config" / key[:2] / key[2:4] / key
        for line in path.read_text("utf-8").splitlines():
            name, _, value = line.partition(" = ")
            config[name] = value.split()
        self._read_index()
        self._read_encoding(self._block(bytes.fromhex(config["encoding"][1])))
        self._read_root(self.content(bytes.fromhex(config["root"][0])))

    def _read_index(self):
        newest = {}
        for f in sorted((self.game / "SC2Data" / "data").glob("*.idx")):
            newest[f.name[:2]] = f      # имя заканчивается номером версии
        self.index = {}
        for f in newest.values():
            d = f.read_bytes()
            pos = (8 + struct.unpack_from("<I", d, 0)[0] + 15) & ~15
            size = struct.unpack_from("<I", d, pos)[0]
            for i in range(pos + 8, pos + 8 + size, 18):
                low, length = struct.unpack_from(">I", d, i + 10)[0], struct.unpack_from("<I", d, i + 14)[0]
                self.index.setdefault(d[i:i + 9], (d[i + 9] << 2 | low >> 30, low & 0x3FFFFFFF, length))

    def _block(self, key):
        if key[:9] not in self.index:
            raise CascError("файл не загружен на этот компьютер")
        archive, offset, length = self.index[key[:9]]
        with open(self.game / "SC2Data" / "data" / ("data.%03d" % archive), "rb") as f:
            f.seek(offset + 30)
            return _blte(f.read(length - 30))

    def _read_encoding(self, d):
        if d[:2] != b"EN":
            raise CascError("неизвестный формат таблицы encoding")
        content, block = d[3], d[4]
        page, pages = struct.unpack_from(">H", d, 5)[0] * 1024, struct.unpack_from(">I", d, 9)[0]
        first = 22 + struct.unpack_from(">I", d, 18)[0] + pages * 32
        self.encoding = {}
        for i in range(pages):
            pos = first + i * page
            end = pos + page
            while pos + 6 <= end and d[pos]:
                key = pos + 6
                self.encoding[d[key:key + content]] = d[key + content:key + content + block]
                pos = key + content + d[pos] * block

    def content(self, key):
        if key not in self.encoding:
            raise CascError("файл не найден в таблице encoding")
        return self._block(self.encoding[key])

    def _read_root(self, d):
        if d[:4] != b"MNDX":
            raise CascError("неизвестный формат таблицы имён: игра обновила хранилище")
        mar_pos, _, mar_size, entries, count, _, entry_size = struct.unpack_from("<7I", d, 20)
        # второе дерево - имена без имени пакета; записи идут группами в том же порядке
        offset = struct.unpack_from("<5I", d, mar_pos + mar_size)[3]
        names = _Trie(_Reader(d, offset + 4)).keys()
        groups, group = [], []
        for i in range(entries, entries + count * entry_size, entry_size):
            group.append(d[i + 4:i + 20])
            if struct.unpack_from("<I", d, i)[0] & 0x80000000:
                groups.append(group)
                group = []
        if len(groups) != len(names):
            raise CascError("таблица имён не сходится: игра обновила хранилище")
        self.files = {n.decode("latin1").lower(): g for n, g in zip(names, groups)}

    def read(self, name):
        error = CascError("нет файла %s" % name)
        for key in self.files.get(name, ()):
            try:
                return self.content(key)
            except CascError as e:
                error = e
        raise error
