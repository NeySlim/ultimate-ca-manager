"""ZIP, TAR and TAR.GZ archives of an import, opened in memory: each file the import reads becomes a
part named after the archive and its path. Nothing is written to disk and no entry name is ever opened.

Sizes an archive announces only serve to refuse it early: what is kept is bounded on the bytes unpacked."""

import base64
import gzip
import io
import logging
import re
import stat
import struct
import tarfile
import unicodedata
import zipfile
import zlib
from collections import Counter
from typing import List, Optional, Tuple

from .file_kind import IMPORT_EXTENSIONS, import_text
from .parser import NOTHING_FOUND

logger = logging.getLogger(__name__)

ARCHIVE_EXTENSIONS = ('.zip', '.tar', '.tar.gz', '.tgz')
# Entries that hold files to extract first; a ZIP under another extension (.docx, .jar) is a file like any other
_INNER_ARCHIVES = {'.zip', '.tar', '.tgz', '.gz', '.7z', '.rar', '.bz2', '.tbz', '.tbz2', '.xz', '.txz'}
# Entries of all the archives of one import, folders and ignored files included
MAX_ARCHIVE_ENTRIES = 5000
# An unpacked TAR.GZ carries what the import skips too: bounded at this many times the content cap
TAR_STREAM_FACTOR = 4
# Extra field of one ZIP entry: zipfile copies what is left of it at each of its records
MAX_ZIP_EXTRA = 4 * 1024
# One TAR extension header (long name, PAX records, sparse map), read whole in memory
MAX_TAR_HEADER = 8 * 1024
# The global PAX headers of one TAR, all together: tarfile copies them into every entry
MAX_TAR_GLOBALS = 2 * 1024
# PAX records of all the archives of one import
MAX_PAX_RECORDS = 100_000
# Digits in a row in a PAX header: tarfile before Python 3.12.6 searches them in quadratic time (CVE-2024-6232)
_LONG_NUMBER = re.compile(rb'\d{101}')
# Extension headers an entry may carry (g, x, L, K); each one more counts as an entry
_ENTRY_HEADERS = 4
# Members of all the TAR.GZ of one import: a parallel compressor makes one per block of 64 KB or more
MAX_GZIP_MEMBERS = 2000
# Files named one by one among the errors, and among the warnings, of an archive; the others are counted
MAX_NAMED_WARNINGS = 100
# Unreadable files named in the refusal of an archive that holds nothing else
MAX_NAMED_UNREADABLE = 3

_CENTRAL_ENTRY = b'PK\x01\x02'
_ZIP_MAGIC = (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08')
_GZIP_MAGIC = b'\x1f\x8b'
_GZIP_MEMBER = _GZIP_MAGIC + b'\x08'
_OTHER_ARCHIVES = (
    (b'Rar!\x1a\x07', 'RAR'),
    (b'7z\xbc\xaf\x27\x1c', '7z'),
    (b'\xfd7zXZ\x00', 'xz'),
    (b'BZh', 'bzip2'),  # then its level and the mark of a block or of the end
)
_BZIP2_BLOCKS = (b'1AY&SY', b'\x17rE8P\x90')
_JAVA_KEYSTORES = (b'\xfe\xed\xfe\xed', b'\xce\xce\xce\xce')
_METHODS = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
_BLOCK = tarfile.BLOCKSIZE
_PAX_HEADERS = {tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.SOLARIS_XHDTYPE}
_TAR_EXTENSIONS = {*_PAX_HEADERS, tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK}
_CHUNK = 64 * 1024
_IGNORED_NAMES = {'.ds_store', 'thumbs.db'}
# What zipfile, tarfile and gzip raise on a damaged archive (RecursionError: chained TAR extension headers)
_DAMAGED = (zipfile.BadZipFile, tarfile.TarError, zlib.error, struct.error, EOFError, OSError,
            ValueError, IndexError, OverflowError, NotImplementedError, RuntimeError)


class ArchiveRefused(Exception):
    """An archive the import does not read, with the message and the HTTP status of the answer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class _TarEntry(tarfile.TarInfo):
    """An entry whose extension headers are bounded before they are read (_TarReader.bound_header)."""

    def _proc_member(self, archive):
        archive.bound_header(self)
        return super()._proc_member(archive)

    def _skip_sparse_map(self, member, *_):
        """A sparse file is not read: its map, of any length, is not either."""
        member.sparse = []

    _proc_gnusparse_00 = _proc_gnusparse_01 = _proc_gnusparse_10 = _skip_sparse_map


class _TarReader(tarfile.TarFile):
    """A TAR in memory, read one entry at a time under the bounds of *opener*."""

    def __init__(self, data: bytes, opener: 'ArchiveOpener'):
        self._opener, self._chained, self._globals_left = opener, 0, MAX_TAR_GLOBALS
        super().__init__(fileobj=io.BytesIO(data), mode='r', tarinfo=_TarEntry, encoding='utf-8',
                         errors='surrogateescape')

    def entries(self):
        while member := self.next():
            self.members.clear()
            self._chained = 0
            yield member

    def bound_header(self, header: tarfile.TarInfo) -> None:
        if header.type == tarfile.GNUTYPE_SPARSE:
            size = self._sparse_map_size(header)
        elif header.type in _TAR_EXTENSIONS:
            size = -(-header.size // _BLOCK) * _BLOCK  # tarfile reads the records of whole blocks
            self._chained += 1
            if self._chained > _ENTRY_HEADERS:
                self._opener.count_entries()
        else:
            return
        if header.type == tarfile.XGLTYPE:
            self._globals_left -= size
        if not 0 <= size <= MAX_TAR_HEADER or self._globals_left < 0:
            raise self._opener.oversized_headers()
        if header.type in _PAX_HEADERS and size > 0:
            start = self.fileobj.tell()
            records = self.fileobj.read(size)
            self.fileobj.seek(start)
            self._opener.count_records(records.count(b'\n'))
            if _LONG_NUMBER.search(records):
                raise self._opener.oversized_headers()

    def _sparse_map_size(self, header) -> int:
        """Bytes of the map blocks after a GNU sparse header, stopped past the bound."""
        start, size, more = self.fileobj.tell(), 0, header._sparse_structs[1]
        while more and size <= MAX_TAR_HEADER:
            block = self.fileobj.read(_BLOCK)
            size += _BLOCK
            more = len(block) == _BLOCK and block[504]
        self.fileobj.seek(start)
        return size


class ArchiveOpener:
    """Opens the archives of one import under one budget, shared with its other parts."""

    def __init__(self, max_bytes: int, max_parts: int, max_name: int, used_bytes: int = 0, used_parts: int = 0):
        self._max_bytes, self._max_parts, self._max_name = max_bytes, max_parts, max_name
        self._bytes_left = max_bytes - used_bytes
        self._parts_left = max_parts - used_parts
        self._packed_left = max_bytes
        self._stream_left = max_bytes * TAR_STREAM_FACTOR
        self._entries_left = MAX_ARCHIVE_ENTRIES
        self._records_left = MAX_PAX_RECORDS
        self._members_left = MAX_GZIP_MEMBERS

    def open(self, name: Optional[str], encoded: str) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
        """(parts, problems) of the base64 archive *name*: (label, text) as the import form sends a
        file, and the ('error' or 'warning', message) of each file left out."""
        self._name = clean_text(name or '') or 'archive'
        self._parts: List[Tuple[str, str]] = []
        self._problems: List[Tuple[str, str]] = []
        self._left_out = Counter()
        self._unread: List[str] = []
        data = self._decode(encoded)
        kind = archive_kind(data)
        if kind not in ('ZIP', 'TAR', 'gzip'):
            raise ArchiveRefused(
                f'{self._name} is a {kind} archive: only ZIP, TAR and TAR.GZ are read' if kind
                else f'{self._name} is not a ZIP, TAR or TAR.GZ archive')
        try:
            if kind == 'ZIP':
                self._read_zip(data)
            else:
                self._read_tar(self._gunzip(data) if kind == 'gzip' else data)
        except _DAMAGED as e:
            logger.info('Import archive refused: %s', type(e).__name__)
            raise ArchiveRefused(f'{self._name} is damaged or truncated') from None
        except MemoryError:
            logger.warning('Import archive refused: out of memory')
            raise ArchiveRefused(f'{self._name} needs more memory than the server has free', 413) from None
        if not self._parts:
            raise ArchiveRefused(
                f'{self._name} holds no file to import: no certificate, private key, CSR, PKCS#7 or PKCS#12 '
                f'in a file named {", ".join(IMPORT_EXTENSIONS)}{self._unreadable()}')
        for kind, count in self._left_out.items():
            if count > MAX_NAMED_WARNINGS:
                self._problems.append((kind, f'{self._name}: more files not imported: {count - MAX_NAMED_WARNINGS}'))
        return self._parts, self._problems

    def _unreadable(self) -> str:
        """The first files that should have been read, for the refusal that replaces their errors."""
        named = self._unread[:MAX_NAMED_UNREADABLE]
        more = self._left_out['error'] - len(named)
        return (f'. Could not be read: {", ".join(named)}' + (f' and {more} more' if more else '')) if named else ''

    # ---- bounds ------------------------------------------------------------------

    def _too_large(self) -> ArchiveRefused:
        return ArchiveRefused(
            f'{self._name} exceeds the maximum import size ({_megabytes(self._max_bytes)} MB unpacked, '
            'with the other files of the import)', 413)

    def _decode(self, encoded: str) -> bytes:
        encoded = encoded.replace('\n', '').replace('\r', '')
        if len(encoded) > (self._packed_left + 2) // 3 * 4:
            raise ArchiveRefused(f'{self._name} exceeds the maximum import size '
                                 f'({_megabytes(self._max_bytes)} MB of archives)', 413)
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise ArchiveRefused(f'{self._name}: the archive is not valid base64') from None
        self._packed_left -= len(data)
        return data

    def count_entries(self, count: int = 1) -> None:
        self._entries_left -= count
        if self._entries_left < 0:
            raise ArchiveRefused(f'{self._name} holds too many entries: at most {MAX_ARCHIVE_ENTRIES} '
                                 'per import, folders included', 413)

    def count_records(self, count: int) -> None:
        self._records_left -= count
        if self._records_left < 0:
            raise self.oversized_headers()

    def oversized_headers(self) -> ArchiveRefused:
        return ArchiveRefused(f'{self._name} is damaged or its headers are oversized')

    def _gunzip(self, data: bytes) -> bytes:
        """The TAR of a TAR.GZ, stopped at the first byte past the bound."""
        # A member opens on its magic and its method: counted before gzip reads any, an empty one unpacks nothing
        self._members_left -= data.count(_GZIP_MEMBER)
        if self._members_left < 0:
            raise ArchiveRefused(f'{self._name} holds too many gzip members: at most {MAX_GZIP_MEMBERS} per import', 413)
        out = bytearray()
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            while chunk := stream.read(_CHUNK):
                self._stream_left -= len(chunk)
                if self._stream_left < 0:
                    raise ArchiveRefused(
                        f'{self._name} exceeds the maximum import size '
                        f'({_megabytes(self._max_bytes * TAR_STREAM_FACTOR)} MB for an unpacked TAR.GZ, '
                        'files not imported included)', 413)
                out += chunk
        if archive_kind(out[:_BLOCK]) != 'TAR':
            raise ArchiveRefused(f'{self._name} is a gzip file that holds no TAR archive')
        return bytes(out)

    # ---- readers -----------------------------------------------------------------

    def _read_zip(self, data: bytes) -> None:
        # Each central directory entry opens on this signature: counted before zipfile allocates one object per entry
        self.count_entries(data.count(_CENTRAL_ENTRY))
        at = data.find(_CENTRAL_ENTRY)
        while at >= 0:
            if int.from_bytes(data[at + 30:at + 32], 'little') > MAX_ZIP_EXTRA:
                raise self.oversized_headers()
            at = data.find(_CENTRAL_ENTRY, at + 4)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            # Entries over the same bytes would have them read once each: zipfile reads compress_size at most
            if (sum(info.compress_size for info in entries) > len(data)
                    or len({info.header_offset for info in entries}) < len(entries)):
                raise zipfile.BadZipFile('overlapping entries')
            for info in entries:
                path = self._segments(info.filename)
                if info.filename.endswith(('/', '\\')) or _ignored(path):
                    continue
                label = self._label(path)
                if info.flag_bits & 0x1:
                    raise ArchiveRefused(f'{label} is encrypted in the archive: extract it before the import '
                                         '(the import password opens keys and PKCS#12, not archives)')
                if stat.S_ISLNK(info.external_attr >> 16):
                    self._warn(f'{label} is a link: it is not followed')
                    continue
                if info.compress_type not in _METHODS:
                    method = zipfile.compressor_names.get(info.compress_type, info.compress_type)
                    raise ArchiveRefused(f'{label} uses an unsupported compression method ({method}): '
                                         'only stored and deflated entries are read')

                def read(limit, info=info):
                    with archive.open(info) as entry:
                        content = entry.read(limit)
                    if len(content) < limit and len(content) != info.file_size:
                        raise zipfile.BadZipFile('announced size')
                    return content
                self._add(path, label, read)

    def _read_tar(self, data: bytes) -> None:
        with _TarReader(data, self) as archive:
            for member in archive.entries():
                self.count_entries()
                path = self._segments(member.name)
                if member.isdir() or _ignored(path):
                    continue
                label = self._label(path)
                if member.islnk() or member.issym():
                    self._warn(f'{label} is a link: it is not followed')
                    continue
                if not member.isreg() or member.issparse():
                    self._warn(f'{label} is not a regular file: it is not read')
                    continue
                start = member.offset_data
                self._add(path, label, lambda limit, at=start, stop=start + member.size: data[at:min(at + limit, stop)])
            # tarfile takes a header it cannot read for the end: the end is a block of zeros
            if data[archive.offset:archive.offset + _BLOCK] != bytes(_BLOCK):
                raise tarfile.ReadError('no end of archive')

    def _add(self, path: List[str], label: str, read) -> None:
        """Keep the file at *path* when the import form would take it; read(limit) gives its first bytes."""
        extension = _extension(path)
        wanted = extension in IMPORT_EXTENSIONS
        content = read(self._bytes_left + 1 if wanted else _BLOCK) if wanted or extension in _INNER_ARCHIVES else b''
        kind = archive_kind(content[:_BLOCK])
        if kind:
            raise ArchiveRefused(f'{label} is an archive ({kind}) inside the archive: extract it before the import')
        if not wanted:
            self._warn(f'{label} is not imported: the import reads {", ".join(IMPORT_EXTENSIONS)} files')
            return
        if len(content) > self._bytes_left:
            raise self._too_large()
        text = import_text(extension, content)
        # Measured as the other parts are, once wrapped in base64 when binary, and never below what was read
        self._bytes_left -= max(len(content), len((text or '').encode('utf-8', 'ignore')))
        if self._bytes_left < 0:
            raise self._too_large()
        if text is None:
            self._warn(f'{label}: {NOTHING_FOUND}', 'error')
            self._unread.append(label)
            return
        self._parts_left -= 1
        if self._parts_left < 0:
            raise ArchiveRefused(f'{self._name} holds too many files: at most {self._max_parts} per import', 413)
        self._parts.append((label, text))

    # ---- names -------------------------------------------------------------------

    def _warn(self, message: str, kind: str = 'warning') -> None:
        self._left_out[kind] += 1
        if self._left_out[kind] <= MAX_NAMED_WARNINGS:
            self._problems.append((kind, message))

    def _segments(self, name: str) -> List[str]:
        """The names along an entry path, for display and for the rules on names only. A path no label
        could show is cut first, whatever its length, but for its end."""
        if len(name) > 2 * self._max_name:
            name = '…' + name[-2 * self._max_name:]
        return [part for part in re.split(r'[/\\]', name) if part not in ('', '.', '..')]

    def _label(self, path: List[str]) -> str:
        """`archive.zip/folder/file.pem`, cut in its middle past the bound: the file name is its end."""
        label = '/'.join([self._name, *map(clean_text, path)])
        if len(label) <= self._max_name:
            return label
        head = self._max_name // 4
        return f'{label[:head]}…{label[head + 1 - self._max_name:]}'


def archive_kind(data: bytes) -> Optional[str]:
    """'ZIP', 'TAR', 'gzip' or the name of another archive format, by its signature; None for any other content."""
    head = bytes(data[:_BLOCK])
    if head.startswith(_ZIP_MAGIC):
        return 'ZIP'
    if head.startswith(_GZIP_MAGIC):
        return 'gzip'
    for magic, name in _OTHER_ARCHIVES:
        if head.startswith(magic) and (name != 'bzip2' or head[4:10] in _BZIP2_BLOCKS):
            return name
    # A TAR has no signature at its start: its first header holds its own checksum. A Java key store is none,
    # nor a DER value that long (length in the long form) without the mark TARs carry since 1988.
    if len(head) < _BLOCK or head.startswith(_JAVA_KEYSTORES) or (
            head[0] == 0x30 and head[1] >= 0x80 and head[257:262] != b'ustar'):
        return None
    try:
        tarfile.TarInfo.frombuf(head, 'utf-8', 'surrogateescape')
    except (tarfile.HeaderError, ValueError):
        return None
    return 'TAR'


def clean_text(name: str) -> str:
    """*name* without the characters that change how a line reads: controls, bidirectional marks, surrogates."""
    if name.isprintable():  # none of them is
        return name
    return ''.join('\ufffd' if unicodedata.category(c) in ('Cc', 'Cf', 'Cs', 'Zl', 'Zp') else c for c in name)


def _ignored(path: List[str]) -> bool:
    """What a file manager adds on its own, and a path that names nothing."""
    return not path or '__MACOSX' in path or path[-1].lower() in _IGNORED_NAMES or path[-1].startswith('._')


def _extension(path: List[str]) -> str:
    return '.' + path[-1].rsplit('.', 1)[-1].lower()


def _megabytes(size: int) -> str:
    return f'{size / (1024 * 1024):g}'
