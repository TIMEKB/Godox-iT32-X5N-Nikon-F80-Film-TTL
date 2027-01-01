#!/usr/bin/env python3
"""iT32 / iT32R FTTL F1.0. Offline delta application and identity check, standard library only."""

import argparse
from dataclasses import dataclass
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
REV = (0x18, 0x19)
PROFILES = ("Photo", "Engineering")
RELEASE = "F1.0"
NAMES = tuple(f"iT32_{RELEASE}_{p}.bin" for p in PROFILES)
DIGESTS = (
    "609f3f24789daf03efc01241efd3a604ae412fc3e1dfd2d9e18eaef5b214473b",
    "ec73a21be628c6c1402fd7ae74e7d09a07a87838624489ad8ee436a64f8a21fb",
)
SHOES = (
    "494b5abfe7935a3a3284f8fe6ff60e7d3bfd2b708b65f307a839a0546a965306",
    "e5739d0e4cdccf64bb6245737753bb6b8c1702a735e3c53007e7ba3163fb7d08",
)
PATCHES = tuple(p.lower() + ".patch.txt" for p in PROFILES)
ROUND_FACTORY = "42292e1dc1b80e85564af0d586e7eab08a2c671a1c4a756e5d561f5b1a4ddb13"
ROUND_NAMES = tuple(f"iT32R_{RELEASE}_{p}.bin" for p in PROFILES)
ROUND_DIGESTS = (
    "82e6d93a100b7b9de7ac03e7d94ede1ab7631866dcb17da744d2108947cadb50",
    "58642513e84f99e0aa506473b7f6ba8d63bda0486d853b4589a2a14357c35f99",
)


@dataclass(frozen=True)
class Model:
    name: str
    factory: str
    trailer: bytes
    names: tuple
    digests: tuple
    patches: tuple

    @property
    def size(self):
        return CUT + 16 + len(self.trailer)


MODELS = {
    "it32": Model("iT32", FACTORY, LABEL, NAMES, DIGESTS, PATCHES),
    "it32r": Model("iT32R", ROUND_FACTORY, b"iT32R_V1.02.bin" + bytes.fromhex("0f00aa55669977882233"),
                   ROUND_NAMES, ROUND_DIGESTS, tuple("round-" + p for p in PATCHES)),
}
ROW_BYTES = 256
MAX_DELTA = 136 * 1024
MAX_WIRE = MAX_DELTA + 4096  # allow CRLF transport


def identify(image, model=None):
    for key, spec in MODELS.items():
        if len(image) == spec.size and image[CUT + 16:] == spec.trailer:
            if model is not None and model != key:
                raise ValueError(f"File is for {spec.name}, not {model}")
            return key
    raise ValueError("Expected Godox iT32 V1.18 or iT32R V1.02 G3 file")


def check_image(image, *, engineering, model="it32"):
    """None for stock, False for Photo, True for Engineering."""
    if engineering is not None and type(engineering) is not bool:
        raise ValueError("Choose the profile explicitly")
    spec = MODELS[identify(image, model)]
    if image[CUT : CUT + 16] != md5(image[:CUT], usedforsecurity=False).digest():
        raise ValueError("Bad G3 payload checksum")
    body, shoe, rev = (
        (spec.factory, FACTORY_X5, 4)
        if engineering is None
        else (spec.digests[engineering], SHOES[engineering], REV[engineering])
    )
    if sha256(image[START:END]).hexdigest() != shoe:
        raise ValueError("Wrong X5 N payload for selected profile")
    if any(image[START + i : START + i + 2] != bytes((rev, 0x21)) for i in (0x3AB2, 0x4C1E)):
        raise ValueError("Wrong revision field")
    if sha256(image).hexdigest() != body:
        raise ValueError("Wrong firmware SHA-256")
    return body


def binary(path, *, model="it32"):
    path = Path(path)
    if not path.is_file() or path.suffix.lower() != ".bin":
        raise ValueError("Expected a BIN file")
    with path.open("rb") as file:
        data = file.read(max(x.size for x in MODELS.values()) + 1)
    identify(data, model)
    return data


def read_stock(path, *, model="it32"):
    path = Path(path)
    if path.suffix.lower() == ".zip":
        if not path.is_file() or not 0 < path.stat().st_size <= 8 * 1024**2:
            raise ValueError("Invalid input ZIP")
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            bins = [x for x in members if x.filename.lower().endswith(".bin")]
            if len(members) > 64 or len(bins) != 1:
                raise ValueError("Use the original Godox archive with exactly one BIN")
            info = bins[0]
            parts = info.filename.replace(chr(92), "/").split("/")
            if (
                not any(info.file_size == x.size and parts[-1] == x.trailer[:-10].decode("ascii")
                        for x in MODELS.values())
                or any(s in ("", ".", "..") or ":" in s for s in parts)
                or info.flag_bits & 1
                or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            ):
                raise ValueError("Unexpected BIN inside archive")
            with archive.open(info) as stream:
                data = stream.read(info.file_size + 1)
    else:
        data = binary(path, model=model)
    check_image(data, engineering=None, model=model)
    return data


def header(eng, model="it32"):
    spec = MODELS[model]
    return (f"{spec.name}-FTTL-{RELEASE} {PROFILES[eng]} BB{REV[eng]:02X} "
            f"{spec.factory} {spec.digests[eng]}")


def apply(stock, delta, *, engineering, model="it32"):
    check_image(stock, engineering=None, model=model)
    if type(engineering) is not bool or not 1 <= len(delta) <= MAX_WIRE:
        raise ValueError("Invalid target or delta length")
    delta = delta.replace(b"\r\n", b"\n")
    if len(delta) > MAX_DELTA or not re.fullmatch(rb"[\x20-\x7e\n]+", delta):
        raise ValueError("Invalid normalised patch length or non-text bytes")
    lines = delta.decode("ascii").split("\n")
    if lines[-1] == "":
        lines.pop()
    if lines[0] != header(engineering, model):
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
    check_image(out, engineering=engineering, model=model)
    return bytes(out)


def export(path, image, *, engineering, model="it32"):
    path = Path(path)
    if type(engineering) is not bool or path.suffix.lower() != ".bin":
        raise ValueError("Choose a new .bin file and an FTTL profile")
    check_image(image, engineering=engineering, model=model)
    with path.open("xb") as f:
        if f.write(image) != len(image):
            raise OSError("Short write")
    check_image(binary(path, model=model), engineering=engineering, model=model)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for op in ("build", "check"):
        cmd = sub.add_parser(op)
        cmd.add_argument("input", type=Path)
        cmd.add_argument("--model", type=str.lower, choices=tuple(MODELS), help="enforce a specific lamp (default: auto)")
        cmd.add_argument("--profile", choices=["photo", "engineering"], required=True)
        if op == "build":
            cmd.add_argument("-o", "--output", type=Path)
    a = parser.parse_args()
    eng = a.profile == "engineering"
    if a.action == "build":
        stock = read_stock(a.input, model=a.model)
        model = identify(stock, a.model)
        spec = MODELS[model]
        path = a.output or Path(spec.names[eng])
        with Path(__file__).with_name(spec.patches[eng]).open("rb") as f:
            delta = f.read(MAX_WIRE + 1)
        image = apply(stock, delta, engineering=eng, model=model)
        export(path, image, engineering=eng, model=model)
    else:
        path = a.input
        image = binary(path, model=a.model)
        model = identify(image, a.model)
        spec = MODELS[model]
    print(check_image(image, engineering=eng, model=model), path)
    print(f"{spec.name} FTTL {RELEASE} {PROFILES[eng]}, X5 N target BB{REV[eng]:02X}. File check only.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        raise SystemExit(str(exc))
