"""Inspect stored sequences and validate new Blender PNGs without invoking a renderer.

No Blender import is needed to inspect an existing bundle. Frame numbers always
refer to the source timeline. Both ends of every interval are inclusive.
"""
import os
from pathlib import Path
import stat
import struct
import zlib


_CHUNK = 256 * 1024
_PNG = b'\x89PNG\r\n\x1a\n'
_ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
          (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def _require(ok, why):
    if not ok:
        raise ValueError(why)


def _range(meta, first, last):
    _require(isinstance(meta, dict), '缺少工程清单')
    lo, hi, size = meta.get('first'), meta.get('last'), meta.get('size')
    first = lo if first is None else first
    last = hi if last is None else last
    _require(all(type(i) is int for i in (lo, hi, first, last))
             and 0 <= lo <= first <= last <= hi <= 1048574, '帧范围无效或超出工程区间')
    _require(isinstance(size, (list, tuple)) and len(size) == 2
             and all(type(i) is int and 0 < i <= 0x7fffffff for i in size), '清单中的画幅无效')
    return first, last, tuple(size)


def _linked(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def _folder(directory):
    root = Path(directory).expanduser().resolve()
    frames = root / 'frames'
    _require(not _linked(frames) and (not frames.exists() or frames.is_dir()),
             'frames 必须是工程包内的普通目录')
    return root, frames


def _name(number):
    return f'pv_{number:06d}.png'


def _row_sizes(width, height, interlace):
    """16 bits * four channels, plus one filter byte on each scanline."""
    passes = _ADAM7 if interlace else ((0, 0, 1, 1),)
    for x, y, sx, sy in passes:
        columns = len(range(x, width, sx))
        if columns:
            for _ in range(y, height, sy):
                yield 1 + 8 * columns


class _ImageStream:
    """Check the complete zlib stream and row filters without allocating an image."""
    def __init__(self, w, h, interlace):
        self.decoder = zlib.decompressobj()
        self.rows = _row_sizes(w, h, interlace)
        self.left = 0

    def feed(self, block):
        while block:
            data = self.decoder.decompress(block, _CHUNK)
            _require(not self.decoder.unused_data, '压缩流末尾有多余数据')
            block = self.decoder.unconsumed_tail
            pos = 0
            while pos < len(data):
                if not self.left:
                    self.left = next(self.rows, 0)
                    _require(self.left and data[pos] <= 4, '像素行或滤镜无效')
                n = min(len(data) - pos, self.left)
                pos += n
                self.left -= n

    def complete(self):
        return self.decoder.eof and self.left == 0 and next(self.rows, None) is None


def _verify(stream, size):
    """Check PNG framing, ordering, each CRC, IDAT, dimensions and end of file."""
    if stream.read(8) != _PNG:
        return False
    pixels = None
    palette = data = ended = False
    while True:
        header = stream.read(8)
        if len(header) != 8:
            return False
        length, kind = struct.unpack('>I4s', header)
        if length > 0x7fffffff or not kind.isalpha() or kind[2:3].islower():
            return False
        if kind == b'IHDR':
            if pixels is not None or length != 13:
                return False
        elif pixels is None:
            return False
        elif kind == b'PLTE':
            if palette or data or not (0 < length <= 768) or length % 3:
                return False
            palette = True
        elif kind == b'IDAT':
            if ended:
                return False
            data = True
        elif kind == b'IEND':
            if length or not data:
                return False
        elif kind[:1].isupper() or kind in (b'acTL', b'fcTL', b'fdAT', b'tRNS'):
            return False
        elif data:
            ended = True
        crc = zlib.crc32(kind)
        while length:
            part = stream.read(min(length, _CHUNK))
            if not part:
                return False
            length -= len(part)
            crc = zlib.crc32(part, crc)
            if kind == b'IHDR':
                w, h, depth, channels, comp, filt, mode = struct.unpack('>IIBBBBB', part)
                if (w, h) != size or (depth, channels, comp, filt) != (16, 6, 0, 0) or mode > 1:
                    return False
                pixels = _ImageStream(w, h, mode)
            elif kind == b'IDAT':
                pixels.feed(part)
        if stream.read(4) != struct.pack('>I', crc):
            return False
        if kind == b'IEND':
            return pixels.complete() and not stream.read(1)


def _valid(path, size):
    try:
        if _linked(path) or not stat.S_ISREG(path.lstat().st_mode):
            return False
        with path.open('rb') as stream:
            return _verify(stream, size)
    except (OSError, ValueError, struct.error, zlib.error):
        return False


def status(directory, meta, first=None, last=None):
    """Read only. A damaged frame is also included in the missing intervals."""
    first, last, size = _range(meta, first, last)
    _, folder = _folder(directory)
    gaps, damaged, valid = [], [], 0
    cursor = first
    if folder.is_dir():
        # Traverse only present paths even for very sparse or long sequences.
        for path in sorted(folder.iterdir(), key=lambda p: (len(p.name), p.name)):
            token = path.name[3:-4]
            if not (6 <= len(token) <= 7 and token.isascii() and token.isdigit()):
                continue
            n = int(token)
            if not first <= n <= last or path.name != _name(n):
                continue
            if not _valid(path, size):
                damaged.append(n)
                continue
            if n > cursor:
                gaps.append([cursor, n-1])
            valid += 1
            cursor = n+1
    if cursor <= last:
        gaps.append([cursor, last])
    return dict(total=last-first+1, valid=valid,
                complete=not gaps, missing=gaps, damaged=damaged)
