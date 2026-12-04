"""Server-side validation of uploaded media. Never trust extension or client MIME type alone."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import defusedxml.ElementTree as DET  # noqa: N814
import mido
import mutagen
from defusedxml import DefusedXmlException
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.wave import WAVE

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".mp3": "mp3",
    ".wav": "wav",
    ".flac": "flac",
    ".mid": "midi",
    ".midi": "midi",
    ".musicxml": "musicxml",
    ".xml": "musicxml",
    ".mxl": "mxl",
}
FORMAT_KIND = {
    "mp3": "audio",
    "wav": "audio",
    "flac": "audio",
    "midi": "midi",
    "musicxml": "musicxml",
    "mxl": "musicxml",
}
FORMAT_MIME = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "midi": "audio/midi",
    "musicxml": "application/vnd.recordare.musicxml+xml",
    "mxl": "application/vnd.recordare.musicxml",
}
MXL_MAX_UNCOMPRESSED = 60 * 1024 * 1024
MXL_MAX_ENTRIES = 500


class MediaRejected(Exception):
    def __init__(self, code: str, detail: str) -> None:
        self.code, self.detail = code, detail
        super().__init__(detail)


@dataclass
class MediaInfo:
    kind: str
    format: str
    mime_type: str
    duration_s: float | None = None
    sample_rate: int | None = None
    channels: int | None = None


def format_from_filename(filename: str) -> str:
    ext = PurePosixPath(filename.lower()).suffix
    if ext not in ALLOWED_EXTENSIONS:
        raise MediaRejected(
            "UNSUPPORTED_FORMAT", f"Unsupported file type '{ext or '?'}'. Allowed: MP3, WAV, FLAC, MIDI, MusicXML"
        )
    return ALLOWED_EXTENSIONS[ext]


def sniff(head: bytes) -> str | None:
    if head.startswith(b"fLaC"):
        return "flac"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mp3"
    if head.startswith(b"MThd"):
        return "midi"
    if head.startswith(b"PK\x03\x04"):
        return "mxl"
    text = head.lstrip(b"\xef\xbb\xbf").lstrip()
    if text.startswith((b"<?xml", b"<score-partwise", b"<score-timewise", b"<!DOCTYPE")):
        return "musicxml"
    return None


def _check_musicxml_root(data_or_path) -> None:
    try:
        root = DET.parse(data_or_path).getroot()
    except (DET.ParseError, DefusedXmlException) as e:
        raise MediaRejected("CORRUPT_FILE", f"Invalid or unsafe MusicXML: {type(e).__name__}") from None
    tag = root.tag.rsplit("}", 1)[-1]
    if tag not in ("score-partwise", "score-timewise"):
        raise MediaRejected("CORRUPT_FILE", "XML file is not a MusicXML score")


def _check_mxl(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > MXL_MAX_ENTRIES or sum(i.file_size for i in infos) > MXL_MAX_UNCOMPRESSED:
                raise MediaRejected("CORRUPT_FILE", "Compressed MusicXML archive is too large")
            names = {i.filename for i in infos}
            rootfile = None
            if "META-INF/container.xml" in names:
                with zf.open("META-INF/container.xml") as f:
                    container = DET.parse(f).getroot()
                for el in container.iter():
                    if el.tag.rsplit("}", 1)[-1] == "rootfile" and el.get("full-path"):
                        rootfile = el.get("full-path")
                        break
            if rootfile is None:
                candidates = [n for n in names if n.endswith((".xml", ".musicxml")) and not n.startswith("META-INF")]
                rootfile = candidates[0] if candidates else None
            if rootfile is None or rootfile not in names:
                raise MediaRejected("CORRUPT_FILE", "MXL archive has no MusicXML root file")
            with zf.open(rootfile) as f:
                _check_musicxml_root(f)
    except zipfile.BadZipFile:
        raise MediaRejected("CORRUPT_FILE", "Invalid MXL archive") from None


def inspect_file(path: Path, filename: str, max_duration_s: int) -> MediaInfo:
    declared = format_from_filename(filename)
    with path.open("rb") as f:
        head = f.read(64)
    if not head:
        raise MediaRejected("CORRUPT_FILE", "File is empty")
    sniffed = sniff(head)
    if sniffed != declared:
        raise MediaRejected(
            "UNSUPPORTED_FORMAT", f"File content ({sniffed or 'unknown'}) does not match extension ({declared})"
        )
    info = MediaInfo(kind=FORMAT_KIND[declared], format=declared, mime_type=FORMAT_MIME[declared])

    if info.kind == "audio":
        try:
            audio = mutagen.File(path)
        except mutagen.MutagenError:
            audio = None
        expected = {"mp3": MP3, "wav": WAVE, "flac": FLAC}[declared]
        if audio is None or not isinstance(audio, expected) or not getattr(audio.info, "length", 0):
            raise MediaRejected("CORRUPT_FILE", "Audio file could not be decoded")
        info.duration_s = round(float(audio.info.length), 3)  # type: ignore[attr-defined]
        info.sample_rate = int(getattr(audio.info, "sample_rate", 0)) or None
        info.channels = int(getattr(audio.info, "channels", 0)) or None
    elif declared == "midi":
        try:
            mf = mido.MidiFile(path, clip=True)
            info.duration_s = round(float(mf.length), 3) if mf.type != 2 else None
        except (OSError, EOFError, ValueError, KeyError, IndexError):
            raise MediaRejected("CORRUPT_FILE", "MIDI file could not be parsed") from None
    elif declared == "musicxml":
        _check_musicxml_root(str(path))
    elif declared == "mxl":
        _check_mxl(path)

    if info.duration_s is not None:
        if info.duration_s < 1.0:
            raise MediaRejected("DURATION_TOO_SHORT", "File is shorter than 1 second")
        if info.duration_s > max_duration_s:
            raise MediaRejected(
                "DURATION_TOO_LONG", f"Duration {info.duration_s:.0f}s exceeds the limit of {max_duration_s}s"
            )
    return info
