"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""

import hashlib


import zipfile

from pathlib import Path

MAIN = "34667d1b2b9dabad7b368cd8c711ad56520b327eddf34e76273cef9985705dc2"

X5N = "e455149bd90a228e091c10e150c781dc9e9e323a9413eb75ede8d5e67ea533a3"

SIZE = 0x8000

LIMIT = 32 * 1024 * 1024

G3_MAGIC = bytes.fromhex("aa55669977882233")

SHOE_OFFSET = 0xA0000

BODY_SITES = {
    "external sync interrupt": 0xA86C,
    "TTL short flash": 0xA72C,
    "TTL dispatch": 0xC330,
    "single-flash entry": 0x1320C,
    "flash on": 0x13444,
    "flash cutoff wait": 0x134C0,
    "flash ISR cleanup": 0x134EC,
    "charge/ADC update": 0x30BE8,
    "X5 image selector": 0x32714,
}

SHOE_SITES = {
    "X5 sync interrupt": 0xF10,
    "X5 sync selection": 0xF2C,
    "X5 direct trigger": 0xF74,
    "X5 connection sampling": 0x428C,
}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def images(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for item in z.infolist():
                if item.filename.startswith("__MACOSX/") or Path(item.filename).name.startswith("._"):
                    continue
                if item.filename.lower().endswith(".bin") and 0 < item.file_size <= LIMIT:
                    yield item.filename, z.read(item)
    elif 0 < path.stat().st_size <= LIMIT:
        yield path.name, path.read_bytes()

def g3_label(data):
    """Parse the trailer used by the observed iT32 packages. MD5 checks integrity only."""
    if len(data) < 28 or not data.endswith(G3_MAGIC):
        raise ValueError("unrecognized G3 trailer")
    n = int.from_bytes(data[-10:-8], "little")
    if not 0 < n < len(data) - 26:
        raise ValueError("invalid internal name length")
    if hashlib.md5(data[:-26-n]).digest() != data[-26-n:-10-n]:
        raise ValueError("payload MD5 mismatch")
    label = data[-10-n:-10].decode("utf-8")
    if "\x00" in label:
        raise ValueError("unexpected NUL in internal name")
    return label
