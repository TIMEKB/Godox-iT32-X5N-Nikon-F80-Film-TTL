"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""
import os

from pathlib import Path

import shutil

import struct

import subprocess

import tempfile

def llvm_directory():
    """Prefer an explicit, complete toolchain over mixing multiple LLVM installs."""
    explicit = os.environ.get("LLVM_BIN")
    mc = shutil.which("llvm-mc")
    paths = ([Path(explicit)] if explicit else
             [p for p in (Path("/opt/homebrew/opt/llvm@20/bin"), Path("/usr/lib/llvm-20/bin"),
                          Path(mc).parent if mc else None) if p])
    for folder in paths:
        if all((folder / tool).is_file() for tool in ("clang", "llvm-mc", "llvm-readobj", "llvm-objcopy")):
            return folder.resolve()
    raise FileNotFoundError("Set LLVM_BIN to the LLVM 20.1.8 bin directory (including clang).")

def require(cond, msg):
    if not cond:
        raise RuntimeError(msg)

def patch_movw_movt(buf, pos, val):
    hw1, hw2 = struct.unpack_from("<HH", buf, pos)
    imm4 = (val >> 12) & 0xF
    i = (val >> 11) & 1
    imm3 = (val >> 8) & 0x7
    imm8 = val & 0xFF
    n_hw1 = (hw1 & 0xFBF0) | (i << 10) | imm4
    n_hw2 = (hw2 & 0x8F00) | (imm3 << 12) | imm8
    struct.pack_into("<HH", buf, pos, n_hw1, n_hw2)

def decode_movw_imm(hw1, hw2):
    imm4 = hw1 & 0xF
    i = (hw1 >> 10) & 1
    imm3 = (hw2 >> 12) & 0x7
    imm8 = hw2 & 0xFF
    return (imm4 << 12) | (i << 11) | (imm3 << 8) | imm8

def compile_hal(*, source, vma):
    clang = str(llvm_directory() / 'clang')
    with tempfile.NamedTemporaryFile(suffix=".o", delete=False) as f:
        obj = f.name
    try:
        subprocess.run([
            clang, "--target=thumbv7em-none-eabi", "-mcpu=cortex-m4",
            "-Os", "-ffreestanding", "-nostdlib", "-fno-builtin", "-fno-jump-tables",
            "-Wall", "-Wextra", "-Werror",
            "-c", source, "-o", obj
        ], check=True)
        elf = Path(obj).read_bytes()
    finally:
        if os.path.exists(obj):
            os.unlink(obj)

    require(elf[:6] == b"\x7fELF\x01\x01" and struct.unpack_from("<HH", elf, 16) == (1, 40),
            "Expected a relocatable, little-endian 32-bit ARM ELF")
    e_shoff = struct.unpack_from("<I", elf, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf, 46)
    shdrs = [list(struct.unpack_from("<10I", elf, e_shoff + i * e_shentsize)) for i in range(e_shnum)]
    shstr_off, shstr_sz = shdrs[e_shstrndx][4], shdrs[e_shstrndx][5]
    shstr = elf[shstr_off:shstr_off + shstr_sz]
    names = [shstr[s[0]:].split(b"\x00", 1)[0].decode("ascii", "replace") for s in shdrs]

    # Unconditionally enforce ZERO writable allocated sections (.data / .bss)
    for idx, name in enumerate(names):
        sh_flags, sh_size = shdrs[idx][2], shdrs[idx][5]
        if (sh_flags & 0x2) and (sh_flags & 0x1) and sh_size > 0:
            raise RuntimeError(f"Writable section {name} ({sh_size}B) not allowed in the meter")

    sec_vma, sec_off = {}, {}
    buf = bytearray()
    for idx, name in enumerate(names):
        if name == ".text.entry":
            sec_vma[idx] = vma + len(buf)
            sec_off[idx] = len(buf)
            buf.extend(elf[shdrs[idx][4]:shdrs[idx][4] + shdrs[idx][5]])
    for idx, name in enumerate(names):
        if name != ".text.entry" and (name == ".text" or name.startswith(".text.") or name == ".rodata" or name.startswith(".rodata.")):
            if shdrs[idx][5] == 0:
                continue
            al = max(4, shdrs[idx][8])
            while len(buf) % al != 0:
                buf.append(0)
            sec_vma[idx] = vma + len(buf)
            sec_off[idx] = len(buf)
            buf.extend(elf[shdrs[idx][4]:shdrs[idx][4] + shdrs[idx][5]])
            print(f"  SEC {name:24s} -> 0x{sec_vma[idx]:08X} ({shdrs[idx][5]}B)")

    sym_idx = names.index(".symtab")
    sym_off, sym_sz, sym_ent = shdrs[sym_idx][4], shdrs[sym_idx][5], shdrs[sym_idx][9]
    syms = [struct.unpack_from("<IIIBBH", elf, sym_off + i) for i in range(0, sym_sz, sym_ent)]
    str_idx = names.index(".strtab")
    strtab = elf[shdrs[str_idx][4]:shdrs[str_idx][4] + shdrs[str_idx][5]]

    rel_count = 0
    for idx, sh in enumerate(shdrs):
        if sh[1] != 9 or sh[7] not in sec_off:
            continue
        for r in range(0, sh[5], 8):
            r_off, r_info = struct.unpack_from("<II", elf, sh[4] + r)
            r_type, r_sym = r_info & 0xFF, r_info >> 8
            st_name, st_val, st_sz, st_info, st_oth, st_shndx = syms[r_sym]
            sym_name = strtab[st_name:].split(b"\x00", 1)[0].decode("ascii", "replace")
            require(st_shndx in sec_vma, f"Unresolved symbol {sym_name!r} (shndx={st_shndx}, reloc={r_type})")
            st_type = st_info & 0x0F
            # Per ARM ELF ABI: separate Thumb T-bit for STT_FUNC (2) before adding addend
            T = (st_val & 1) if st_type == 2 else 0
            S_addr = sec_vma[st_shndx] + (st_val & ~1 if st_type == 2 else st_val)
            P = sec_vma[sh[7]] + r_off
            pos = sec_off[sh[7]] + r_off
            if r_type in (10, 30):  # R_ARM_THM_CALL (10), R_ARM_THM_JUMP24 (30)
                hw1, hw2 = struct.unpack_from("<HH", buf, pos)
                S_bit = (hw1 >> 10) & 1
                J1 = (hw2 >> 13) & 1
                J2 = (hw2 >> 11) & 1
                I1 = 1 ^ (J1 ^ S_bit)
                I2 = 1 ^ (J2 ^ S_bit)
                A = (S_bit << 24) | (I1 << 23) | (I2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
                if S_bit:
                    A -= (1 << 25)
                target = S_addr + A
                off = target - P
                require(-(1 << 24) <= off < (1 << 24), f"Branch out of range: {off}")
                ns = (off >> 24) & 1
                ni1 = (off >> 23) & 1
                ni2 = (off >> 22) & 1
                nj1 = 1 ^ (ni1 ^ ns)
                nj2 = 1 ^ (ni2 ^ ns)
                n_hw1 = 0xF000 | (ns << 10) | ((off >> 12) & 0x3FF)
                n_hw2 = (hw2 & 0xD000) | (nj1 << 13) | (nj2 << 11) | ((off >> 1) & 0x7FF)
                struct.pack_into("<HH", buf, pos, n_hw1, n_hw2)
            elif r_type == 47:  # R_ARM_THM_MOVW_ABS_NC: ((S + A) | T) & 0xFFFF
                hw1, hw2 = struct.unpack_from("<HH", buf, pos)
                A = decode_movw_imm(hw1, hw2)
                if A & 0x8000: A -= 0x10000
                patch_movw_movt(buf, pos, ((S_addr + A) | T) & 0xFFFF)
            elif r_type == 48:  # R_ARM_THM_MOVT_ABS: ((S + A) >> 16) & 0xFFFF
                hw1, hw2 = struct.unpack_from("<HH", buf, pos)
                A = decode_movw_imm(hw1, hw2)
                if A & 0x8000: A -= 0x10000
                patch_movw_movt(buf, pos, ((S_addr + A) >> 16) & 0xFFFF)
            elif r_type == 2:   # R_ARM_ABS32: (S + A) | T
                A = struct.unpack_from("<I", buf, pos)[0]
                struct.pack_into("<I", buf, pos, ((S_addr + A) | T) & 0xFFFFFFFF)
            else:
                raise RuntimeError(f"Unsupported reloc {r_type} for {sym_name}")
            rel_count += 1
    print(f"  Applied {rel_count} ELF relocations cleanly")
    return bytes(buf)
