#!/usr/bin/env python3
"""iT32 FTTL F1.18. Offline delta application and identity check, standard library only."""

import argparse
from hashlib import md5, sha256
from pathlib import Path
import re
import zipfile

FACTORY = "34667d1b2b9dabad7b368cd8c711ad56520b327eddf34e76273cef9985705dc2"
FACTORY_X5 = "e455149bd90a228e091c10e150c781dc9e9e323a9413eb75ede8d5e67ea533a3"
SIZE = 921640
CUT = 0xE1000
START = 0xA0000
END = 0xA8000
LABEL = b"iT32_V1.18.bin" + bytes.fromhex("0e00aa55669977882233")
REV = (0x16, 0x17)
PROFILES = ("Photo", "Engineering")
RELEASE = "F1.18"
NAMES = tuple(f"iT32_{RELEASE}_{p}.bin" for p in PROFILES)
DIGESTS = (
    "9aff5bfe96c3c3df4f3a9b62ffc5618cee7ff2c7b98d85e3c8d6354e6bfd8e0f",
    "ec46024730554a38419e8dca120906706639d623d5ff5908a8bb0725aa24cd4f",
)
SHOES = (
    "cfb193f265211c074810431ee0607fce3a6803684f5dc72c94089f3ef1162c02",
    "7a520117cb528adfbe2cb03665faa3f76be92ad119cddfd599f995869083b4bb",
)
PATCHES = tuple(p.lower() + ".patch.txt" for p in PROFILES)
# Contiguous rows keep the text patch under the same 128 KiB bound.
ROW_BYTES = 256
MAX_DELTA = 128 * 1024
# Every well-formed payload row has at least 10 ASCII bytes with a newline.
# Allow only the extra CRs that can fit, then enforce the normalised limit.
MAX_WIRE = MAX_DELTA + MAX_DELTA // 10 + 1


def check_image(image, *, engineering):
    """None for stock, False for Photo, True for Engineering."""
    if engineering is not None and type(engineering) is not bool:
        raise ValueError("Choose the profile explicitly")
    if len(image) != SIZE or image[CUT + 16 :] != LABEL:
        raise ValueError("Expected the rectangular iT32 V1.18 G3 file")
    if image[CUT : CUT + 16] != md5(image[:CUT], usedforsecurity=False).digest():
        raise ValueError("Bad G3 payload checksum")
    body, shoe, rev = (
        (FACTORY, FACTORY_X5, 4)
        if engineering is None
        else (DIGESTS[engineering], SHOES[engineering], REV[engineering])
    )
    if sha256(image[START:END]).hexdigest() != shoe:
        raise ValueError("Wrong X5 N payload for selected profile")
    if any(image[START + i : START + i + 2] != bytes((rev, 0x21)) for i in (0x3AB2, 0x4C1E)):
        raise ValueError("Wrong revision field")
    if sha256(image).hexdigest() != body:
        raise ValueError("Wrong firmware SHA-256")
    return body


def binary(path):
    path = Path(path)
    if not path.is_file() or path.suffix.lower() != ".bin" or path.stat().st_size != SIZE:
        raise ValueError("Required input is a 921640-byte BIN")
    with path.open("rb") as file:
        return file.read(SIZE + 1)


def read_stock(path):
    path = Path(path)
    if path.suffix.lower() == ".zip":
        if not path.is_file() or not 0 < path.stat().st_size <= 8 * 1024**2:
            raise ValueError("Invalid input ZIP")
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            bins = [x for x in members if x.filename.lower().endswith(".bin")]
            if len(members) > 64 or len(bins) != 1:
                raise ValueError("Use the original square V1.18 archive with exactly one BIN")
            info = bins[0]
            parts = info.filename.replace(chr(92), "/").split("/")
            if (
                info.file_size != SIZE
                or parts[-1] != "iT32_V1.18.bin"
                or any(s in ("", ".", "..") or ":" in s for s in parts)
                or info.flag_bits & 1
                or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            ):
                raise ValueError("Unexpected BIN inside archive")
            with archive.open(info) as stream:
                data = stream.read(SIZE + 1)
    else:
        data = binary(path)
    check_image(data, engineering=None)
    return data


def header(eng):
    return f"iT32-FTTL-{RELEASE} {PROFILES[eng]} BB{REV[eng]:02X} {FACTORY} {DIGESTS[eng]}"


def apply(stock, delta, *, engineering):
    check_image(stock, engineering=None)
    if type(engineering) is not bool or not 1 <= len(delta) <= MAX_WIRE:
        raise ValueError("Invalid target or delta length")
    delta = delta.replace(b"\r\n", b"\n")
    if len(delta) > MAX_DELTA or not re.fullmatch(rb"[\x20-\x7e\n]+", delta):
        raise ValueError("Invalid normalised patch length or non-text bytes")
    lines = delta.decode("ascii").split("\n")
    if lines[-1] == "":
        lines.pop()
    if lines[0] != header(engineering):
        raise ValueError("Unexpected patch identity")
    out = bytearray(stock)
    last = 0
    for row in lines[1:]:
        if len(row) > 7 + 2 * ROW_BYTES or not re.fullmatch(r"[0-9a-f]{6} (?:[0-9a-f]{2})+", row):
            raise ValueError("Malformed delta")
        start = int(row[:6], 16)
        payload = bytes.fromhex(row[7:])
        end = start + len(payload)
        if start < last or not (
            0x14C <= start < end <= 0x150
            or 0x188 <= start < end <= START
            or START + 0xB4 <= start < end <= END
        ):
            raise ValueError("Overlap or write outside the permitted application regions")
        if any(stock[start + i] == b for i, b in enumerate(payload)):
            raise ValueError("Delta includes an unchanged byte")
        out[start:end] = payload
        last = end
    out[CUT : CUT + 16] = md5(out[:CUT], usedforsecurity=False).digest()
    check_image(out, engineering=engineering)
    return bytes(out)


def export(path, image, *, engineering):
    path = Path(path)
    if type(engineering) is not bool or path.suffix.lower() != ".bin":
        raise ValueError("Choose a new .bin file and a Clean profile")
    check_image(image, engineering=engineering)
    with path.open("xb") as f:
        if f.write(image) != SIZE:
            raise OSError("Short write")
    check_image(binary(path), engineering=engineering)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for op in ("build", "check"):
        cmd = sub.add_parser(op)
        cmd.add_argument("input", type=Path)
        cmd.add_argument("--profile", choices=["photo", "engineering"], required=True)
        if op == "build":
            cmd.add_argument("-o", "--output", type=Path)
    a = parser.parse_args()
    eng = a.profile == "engineering"
    if a.action == "build":
        path = a.output or Path(NAMES[eng])
        with Path(__file__).with_name(PATCHES[eng]).open("rb") as f:
            delta = f.read(MAX_WIRE + 1)
        export(path, apply(read_stock(a.input), delta, engineering=eng), engineering=eng)
    else:
        path = a.input
    print(check_image(binary(path), engineering=eng), path)
    print(f"iT32 FTTL {RELEASE} {PROFILES[eng]}, X5 N target BB{REV[eng]:02X}. File check only.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        raise SystemExit(str(exc))
