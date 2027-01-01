"""Offline release checks for both bodies. Only the Python standard library is required."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import subprocess
import sys

import godox_it32_clean_patch as delta

HERE = Path(__file__).resolve().parent
CLI = HERE.parent / "fttl.py"


def run(folder, *args, reject=False):
    p = subprocess.run([sys.executable, CLI, *args], cwd=folder, capture_output=True, text=True)
    if p.returncode != int(reject) or "Traceback" in p.stderr or (reject and not p.stderr):
        raise AssertionError((args, p.returncode, p.stdout, p.stderr))


def reject_patch(stock, patch, model, eng):
    try:
        delta.apply(stock, patch, model=model, engineering=eng)
    except ValueError:
        return
    raise AssertionError("Invalid delta accepted")


def test_body(folder, model, source):
    spec = delta.MODELS[model]
    other = "it32r" if model == "it32" else "it32"
    raw = delta.read_stock(source, model=model)
    original = folder / spec.trailer[:-10].decode("ascii")
    original.write_bytes(raw)
    mixed = folder / f"{model}-ambiguous.zip"
    with ZipFile(mixed, "w") as z:
        z.writestr(original.name, raw)
        z.writestr("extra.bin", raw)
    run(folder, "build", mixed, "--profile", "photo", reject=True)
    run(folder, "build", source, "--model", other, "--profile", "photo", reject=True)
    for eng in (False, True):
        args = ("--profile", delta.PROFILES[eng].lower())
        target = folder / spec.names[eng]
        if target.exists():
            raise AssertionError("Rejected build left an output")
        run(folder, "build", source, *args)
        result = target.read_bytes()
        delta.check_image(result, model=model, engineering=eng)
        run(folder, "check", target, *args)
        run(folder, "check", target, *args, "--model", other, reject=True)
        run(folder, "check", target, "--profile", delta.PROFILES[not eng].lower(), reject=True)
        run(folder, "build", original, *args, "-o", target, reject=True)
        explicit = folder / ("explicit-" + target.name)
        run(folder, "build", original, *args, "--model", spec.name, "-o", explicit)
        if explicit.read_bytes() != result or target.read_bytes() != result:
            raise AssertionError("ZIP and BIN builds differ")
        corrupt = bytearray(result)
        corrupt[0x200] ^= 1
        explicit.write_bytes(corrupt)
        run(folder, "check", explicit, *args, reject=True)
        patch = (HERE / spec.patches[eng]).read_bytes()
        crlf = patch.replace(b"\n", b"\r\n")
        if delta.apply(raw, crlf, model=model, engineering=eng) != result:
            raise AssertionError("Line ending conversion changed output")
        for invalid in ((HERE / delta.MODELS[other].patches[eng]).read_bytes(),
                        (HERE / spec.patches[not eng]).read_bytes(), patch[:-10]):
            reject_patch(raw, invalid, model, eng)
        print("PASS", target.name)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for name in delta.MODELS:
        parser.add_argument("--" + name, required=True, type=Path)
    with TemporaryDirectory() as tmp:
        for key, path in vars(parser.parse_args()).items():
            test_body(Path(tmp), key, path.resolve())
