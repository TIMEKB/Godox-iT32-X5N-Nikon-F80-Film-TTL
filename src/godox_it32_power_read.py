"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""



import struct



import zlib

M_US = (29, 31, 34, 37, 41, 45, 49, 54, 62, 69, 78,
        92, 106, 125, 152, 180, 218, 288, 365, 490, 900, 3500)

EVENT = {1: ("D", "dock_release"), 2: ("L", "timer_limit"),
         3: ("R", "radio_stop"), 4: ("C", "reference_cap")}

def decode_power(word):
    """Match the foreground ARM rounding, low-end indication and tie break."""
    if not word:
        return None
    reason, adc, t = word >> 28, (word >> 16) & 0xfff, word & 0xffff
    if reason not in EVENT or not 0 < adc <= 1023 or not 0 < t <= 20000:
        return {"text": "FTTL --", "valid": False}
    mark, kind = EVENT[reason]
    v = min(495, adc)
    times = [10 * min(5500, d * 495**2 // (v * v)) for d in M_US]
    if t < times[0]:
        text = f"FTTL {mark} LO"
        power = None
    else:
        i = min(range(len(times)), key=lambda k: abs(times[k]-t))
        denominator = 128 >> (i // 3)
        fraction = ("", "+.3", "+.7")[i % 3]
        power = f"1/{denominator}{fraction}"
        text = f"FTTL {mark}{power}"
    return {"text": text, "valid": True, "cause": kind, "gate_us": t / 10,
            "pre_filtered": adc, "approx_manual": power}

def packet(dev, selector, fmt):
    data = bytes(dev.ctrl_transfer(0xC0, 0x51, selector, 0, 64, timeout=1200))
    if len(data) != struct.calcsize(fmt):
        raise ValueError(f"Unexpected USB packet length for selector {selector:#x}")
    return struct.unpack(fmt, data)

def read_power(dev):
    magic, abi, length, last, dock = packet(dev, 0x111, "<4sHHII")
    if (magic, abi, length) != (b"FT11", 1, 16):
        raise ValueError("This lamp does not report the BB11 power protocol")
    return {"body_protocol": "FT11", "last_fttl": decode_power(last),
            "last_dock_release": decode_power(dock)}

def read_idle(dev):
    magic, valid, clock, previous, op, radio, lcd, standby = packet(dev, 0x112, "<4sH6B")
    if magic != b"FSQ2" or (op and not 0xB1 <= op <= 0xB9):
        raise ValueError("This lamp does not report the BB11 RC2 idle protocol")
    return {"policy": "FSQ2", "lcd_clock_holds": lcd, "auto_standby_skips": standby,
            "last_hold_wireless": {0:"Wi-Off", 4:"RX"}.get(radio, radio) if lcd or standby else None,
            "valid_digital_frames": valid, "last_digital_opcode": f"{op:02X}" if op else None,
            "last_digital_low_clock": clock == 1 if op else None,
            "previous_ae3": previous if op else None}

def stop_snapshot(dev, live, dock, *, revision=0x11):
    """Read one latest event. A release cause alone cannot identify the PA6 input."""
    irq, gates, now, last = dock
    if not live[9]:
        return {"state": "no_shot"}
    shot = packet(dev, 1, "<IIIIIHHHHHBBBBBBI")
    sequence, ticks, _, _, clock = shot[:5]
    mode, reason, _, flags = shot[10:14]
    if sequence != live[3]:
        return {"state": "changing"}
    if mode != 1 or reason not in EVENT:
        return {"state": "not_fttl"}
    if clock not in (56000000, 168000000) or not flags & 8 or ticks in (0, 0xffffffff):
        return {"state": "invalid_width"}
    result = {"shot": sequence, "gate_us": round(ticks * 1e6 / clock, 2),
              "end": EVENT[reason][1], "state": "unpaired"}
    if reason in (3, 4) or now[2] == 4:
        result["state"] = "radio_stop" if reason == 3 else "no_dock_timing"
        return result
    # A late repeat of an old snapshot must not turn a missed firing into a STOP.
    if (not irq or gates != sequence or now[2] or now[3:6] != bytes((2,1,revision)) or
            last[0] != 1 or last[1] & 0x13 or last[2] or last[3:7] != bytes((2,1,revision,1))
            or any(last[7:12]) or not last[12] & 0x80 or last[14]):
        return result
    fmt = "<IHHIIIIIIIIII4BI"
    h = packet(dev, 0x100, fmt)
    if h[:2] != (0x58445449, 1) or h[2] not in (0, 31):
        raise ValueError("Bad trace header")
    # IRQ, gate and DWT stamps must describe a plausible single short pulse.
    latency = (h[9] - h[7] - ticks) & 0xffffffff
    if (not h[2] or h[5] != irq or h[8] != gates or h[13] != reason or h[14]
            or h[17] != clock or latency > clock // 2000):
        return result
    pages = [packet(dev, 0x101 + i, "<III24s") for i in range(5)]
    if packet(dev, 0x100, fmt)[:10] != h[:10]:
        return result
    for i, page in enumerate(pages):
        if (page[:3] != pages[0][:3] or page[2] != irq or page[3][0] != 0xd0+i
                or page[3][1] != page[0]):
            return result
    wire = b"".join(p[3][2:23] for p in pages)
    (x, _, _, pa, pb, _, pa_end, _, cause, d1, qa, valid, short_q, start, _, release, short_end, _) = (
        struct.unpack_from("<8H4B6H", wire))
    state = qa >> 4
    if (not x or pa & 0x840 != 0x40 or pb & 0x100 or not d1 & 0x80 or qa & 7 != 4
            or valid & 0x98 != 0x98 or not state
            or start > release or release == 0xffff):
        return result
    # A fast STOP can finish entirely inside the interrupt. Only the deferred
    # observer needs the extended, 24-bit AA/01 fields in diagnostic page D4.
    if wire[96:98] == b"\xaa\x01":
        value = int.from_bytes(wire[98:101], "little")
        q = None if value == 0xffffff else value
        value = int.from_bytes(wire[101:104], "little")
        until = None if value == 0xffffff else value
    elif not any(wire[96:104]):
        q = None if short_q == 0xffff else short_q
        until = None if short_end == 0xffff else short_end
    else:
        return result
    result.update(x_count=x, pb15_count=irq, x_to_pa6_us=q,
                  x_to_release_us=release, observed_us=until,
                  time_is_upper_bound=state in (9, 10), timing_code=state)
    if state == 2 and cause == 9 and q is not None and start <= q <= release and not pa_end & 0x840:
        result["state"] = "stop_and_release" if reason == 1 else "pa6_seen_body_timeout"
    elif state in (4, 5) and q is not None and q >= release:
        result["state"] = "pa6_low_after_release"
    elif state in (9, 10) and q is not None:
        result["state"] = "edge_observed_later"
    elif state == 6 and q is None and until is not None and until >= 2000000:
        result["state"] = "no_pa6_in_2s"
    elif state == 1:
        result["state"] = "observing"
    elif state == 7:
        result["state"] = "interrupted"
    else:
        result["state"] = "inconclusive"
    return result

def status(dev, *, idle=False, stop=False, revision=0x11):
    for _ in range(3):
        a = packet(dev, 0, "<IHHIHHBBBBIII")
        hint = read_power(dev)
        magic, abi, length, w, h, _, irq, gates, now, last = packet(dev, 0x110, "<IHHHHIII16s16s")
        if (magic, abi, length, w, h) != (0x314B4344, 1, 56, 320, 172):
            raise ValueError("Unexpected iT32 DockScreen protocol")
        if idle:
            hint["idle"] = read_idle(dev)
        if stop:
            hint["stop"] = stop_snapshot(dev, a, (irq, gates, now, last), revision=revision)
            after = packet(dev, 0x110, "<IHHHHIII16s16s")
            if after[6:] != (irq, gates, now, last) or hint["stop"]["state"] == "changing":
                continue
        b = packet(dev, 0, "<IHHIHHBBBBIII")
        if a[:3] != (0x4D465449, 1, 40) or b[:3] != a[:3]:
            raise ValueError("Wrong lamp telemetry format")
        if a[3] == b[3] and (not idle or a[11] == b[11]):
            if idle:
                guard_names = ("B70", "B77", "B1C", "AE3", "ACA")
                hint.update(clock_hz=b[11], pb15_count=irq, gate_count=gates,
                            inhibits=[n for n, v in zip(guard_names, now[7:12]) if v],
                            last_pb15_inhibits=[n for n, v in zip(guard_names, last[7:12]) if v])
            return {"shot_count": b[3], "last_peer": f"BB{now[5]:02X}" if now[4] else None,
                    "fttl_selected": now[0] == 1,
                    "mode": ("TTL", "M", "Multi", "unknown")[now[1] & 3],
                    "wireless": {0: "Wi-Off", 4: "RX"}.get(now[2], now[2]),
                    "hss": bool(now[1] & 0x10), "ready": now[6] == 1, **hint}
    raise ValueError("The shot counter changed during all three reads")

def rgb565_png(pixels, width, height):
    """Encode a complete RGB565 rectangle, including replayed LVGL frames."""
    def chunk(name, data):
        return (struct.pack(">I", len(data)) + name + data +
                struct.pack(">I", zlib.crc32(name + data)))
    if len(pixels) != width * height * 2:
        raise ValueError("Short iT32 header read")
    scan = bytearray()
    stride = width * 2
    for y in range(height):
        scan.append(0)
        for value, in struct.iter_unpack("<H", pixels[stride*y:stride*(y+1)]):
            r, g, b = value >> 11, (value >> 5) & 63, value & 31
            scan.extend(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(scan)) + chunk(b"IEND", b""))
