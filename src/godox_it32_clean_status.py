#!/usr/bin/env python3
"""Read-only iT32 and iT32R FTTL F1.0 USB monitor. A cached revision alone is not an upgrade receipt."""

import argparse
import json
from pathlib import Path
import struct
import time

import godox_it32_power_read as power

TAGS = {b"F100\x05\x18\x00\x00": "Photo", b"F100\x05\x19\x01\x00": "Engineering"}
GUARDS = ("B70", "B77", "B1C", "AE3", "ACA")
COMMON = {0, 1, 0x107, 0x108, 0x10A, 0x10E, 0x111, 0x113, 0x114, 0x115}
LAB = {*range(2, 9), *range(0x100, 0x107), 0x109, 0x10D, 0x110, 0x112, 0x116}
SHOT = "<IIIIIHHHHHBBBBBBI"


def rx_plan(word):
    """FTR4 carries the gate-relative deadline in tenths. SysTick is a backup."""
    if not 10 <= word <= 42720:
        raise ValueError("分体门控参数越界")
    return dict(ceiling_us=word / 10 if word % 10 else word // 10, timer_us=(word + 9) // 10)


def decode_status(p, *, revision):
    """FTR4. Read the actual RX limit separately from the last physical gate."""
    if len(p) != 64 or p[:4] != b"FTR4" or revision not in (0x18, 0x19) or p[4] != revision:
        raise ValueError(f"需要 BB{revision:02X} 的 FTR4 回包")
    bits = p[7]
    anchor, last, n, previous, armed, adc = struct.unpack_from("<IIIIHH", p, 8)
    next_cap, now_adc = struct.unpack_from("<HH", p, 60)
    next_plan = rx_plan(next_cap)
    prior_trim, trim = (adc >> 11) - 9, (now_adc >> 11) - 9
    adc, now_adc = adc & 2047, now_adc & 2047
    if abs(trim) > 9 or abs(prior_trim) > 9:
        raise ValueError("离机微调超出档位")

    def read_word(w, *, dock=False):
        reading = power.decode_power(w)
        if not reading or not reading["valid"]:
            return None
        if w >> 28 not in ((1, 2) if dock else (1, 2, 3, 4)):
            raise ValueError("闪光来源不符")
        return reading

    saved, actual = read_word(anchor, dock=True), read_word(last)
    if (
        bool(bits & 1) != bool(saved)
        or bool(bits & 2) != bool(actual)
        or bits & 8
        or (bits & 4 and ((bits & 0xE1) != 0x61 or p[6] != 4 or p[5] != p[4]))
        or (n and not armed)
    ):
        raise ValueError("功率锁定状态与门控记录不一致")
    result = {
        "expected_peer": f"BB{p[4]:02X}",
        "wire_peer": f"BB{p[5]:02X}",
        "paired": bool(bits & 64),
        "wireless": {0: "Wi-Off", 4: "RX"}.get(p[6], p[6]),
        "fttl": bool(bits & 32),
        "lcd_off": bool(bits & 16),
        "requires_confirmation": bool(bits & 128),
        "locked_rx": bool(bits & 4),
        "last_mounted": saved,
        "last_live": actual,
        "rx_arms": n,
        "trim_thirds": trim,
        "rx_ceiling_us": next_plan["ceiling_us"],
        "rx_timer_us": next_plan["timer_us"],
        "current_adc": now_adc,
        "last_rx_arm": {
            "reference": read_word(previous, dock=True),
            **rx_plan(armed),
            "trim_thirds": prior_trim,
            "adc": adc,
        }
        if n
        else None,
    }
    local, rf, lit, rejected, when, now, count, received, adc, samples = struct.unpack_from(
        "<HHHHIIIIHH", p, 28
    )
    result["wake"] = {
        "wired": local,
        "rf": rf,
        "lcd_requests": lit,
        "rf_rejected": rejected,
        "last_source": {1: "wired", 2: "rf"}.get(p[59]),
        "age_ms": (now - when) & 0xFFFFFFFF if p[59] else None,
        "contact_frames": count,
        "contact_age_ms": (now - received) & 0xFFFFFFFF if count else None,
        "last_magnetic_adc": adc if samples else None,
        "samples_mod65536": samples,
        "event_mod256": p[56],
        "hold": p[57],
        "adc_state": p[58],
    }
    return result


class ChangingSnapshot(ValueError):
    """A new event arrived during a group of reads."""


def gate_info(shot):
    width, clock = shot[1], shot[4]
    valid = shot[13] & 8 and clock in (56000000, 168000000) and 0 < width < 0xFFFFFFFF
    reason = power.EVENT.get(shot[11]) if shot[10] == 1 else None
    return dict(
        seq=shot[0],
        end=reason[1] if reason else "native_or_unknown",
        us=round(width * 1e6 / clock, 2) if valid else None,
    )


def rx_history(raw, total, shots):
    """Match plans by the shared meter cursor, not by the current wireless role.
    Counters are 32-bit and can wrap during a shot. Only the latest RX has
    individual DWT stamps. Earlier RX entries retain their own timer settings.
    """
    if len(raw) != 64 or raw[:4] != b"RXG4":
        raise ValueError("无效的分体计时页")
    n, seq, hz, cause, cursor, start, entered, load, left, decision, end, *plans = struct.unpack_from(
        "<11I8H", raw, 4
    )
    post_cycles, cause = divmod(cause, 256)
    if n != total or cursor >= 8 or cursor != n % 8:
        raise ChangingSnapshot("门控和计时页的序号不一致")
    history = []
    for offset, row in enumerate(shots):
        if row[0] != (total - offset) & 0xFFFFFFFF:
            raise ChangingSnapshot("闪光记录顺序已变")
        item = gate_info(row)
        armed = plans[(cursor - 1 - offset) % 8]
        if armed:
            plan = rx_plan(armed)
            if row[10] != 1 or row[11] not in (2, 3, 4) or (row[11] == 4 and plan["ceiling_us"] >= 4272):
                raise ValueError("分体计划与关断来源不符")
            item["rx_arm"] = plan
            if item["us"] is not None:
                item["error_us"] = round(item["us"] - plan["ceiling_us"], 2)
        history.append(item)
    if not cause:
        return history, None
    if cause not in (2, 3, 4):
        raise ValueError("未知的分体关断来源")
    rx = dict(seq=seq, end=power.EVENT[cause][1], clock_hz=hz, reload_cycles=load, entry_val=left)
    if hz in (56000000, 168000000):
        steps = [(b - a) & 0xFFFFFFFF for a, b in zip((start, entered, decision), (entered, decision, end))]
        scale = hz // 1000000
        if sum(steps) > 5000 * scale or not 1 <= load <= 4272 * scale or left > load:
            raise ValueError("分体计时快照越界")
        rx.update(
            gate_us=round(sum(steps) / scale, 3),
            reload_us=round(load / scale, 3),
            entry_us=round(steps[0] / scale, 3),
            wait_us=round(steps[1] / scale, 3),
            tail_us=round(steps[2] / scale, 3),
            gate_minus_reload_us=round((sum(steps) - load) / scale, 3),
        )
        if post_cycles != 0xFFFFFF:
            rx["after_gpio_us"] = round(post_cycles / scale, 3)
        if left and steps[0] >= load - left and steps[0] < load:
            rx["before_timer_est_us"] = round((steps[0] - load + left) / scale, 3)
    for item, row in zip(history, shots, strict=True):
        if item["seq"] == seq:
            if (
                "rx_arm" not in item
                or item["end"] != rx["end"]
                or (hz and row[1] != (end - start) & 0xFFFFFFFF)
            ):
                raise ChangingSnapshot("分体时序与逐发记录不一致")
            if hz and load != item["rx_arm"]["timer_us"] * (hz // 1000000):
                raise ValueError("分体定时器实际装载与计划值不符")
            rx["rx_arm"] = item["rx_arm"]
            if hz and item.get("us") is not None:
                goal = round(item["rx_arm"]["ceiling_us"] * 10)
                rx["deadline_cycles"] = (goal * (hz // 1000000) + 5) // 10
                rx["gate_error_us"] = round(((end - start) & 0xFFFFFFFF) / (hz // 1000000) - goal / 10, 3)
    return history, rx


class Reader:
    def __init__(self, dev, expected=None, *, round_body=False):
        tags = {b"R100\x01\x18\x00\x00": "Photo", b"R100\x01\x19\x01\x00": "Engineering"} if round_body else TAGS
        self.guards = ("B72", "B79", "B1E", "AE5", "ACC") if round_body else GUARDS
        self.dev = dev
        self.tag = None
        tag = self.page(0x114)
        if tag not in tags or (expected and tags[tag] != expected):
            raise ValueError("灯体身份不匹配，请检查型号、FTTL F1.0 版本和所选配置")
        self.tag = tag
        self.rev = tag[5]
        self.profile = tags[tag]

    def ctrl_transfer(self, direction, op, selector, index, size, timeout=1200):
        allowed = (
            selector == 0x114
            if self.tag is None
            else selector in COMMON
            or (self.rev == 0x19 and (selector in LAB or 0x8000 <= selector < 0x8000 + 1720))
        )
        if not allowed or (direction, op, index, size) != (0xC0, 0x51, 0, 64):
            raise ValueError("不允许写命令或不匹配的 USB 请求")
        return self.dev.ctrl_transfer(0xC0, 0x51, selector, 0, 64, timeout=timeout)

    def page(self, selector):
        return bytes(self.ctrl_transfer(0xC0, 0x51, selector, 0, 64))

    def check(self):
        if self.page(0x114) != self.tag:
            raise ValueError("灯体版本在读取途中发生变化")

    def raw(self, selector, fmt):
        return power.packet(self, selector, fmt)

    def startup(self):
        packet = self.raw(0x108, "<4sHH5I8B")
        if packet[:3] != (b"X5SH", 1, 36):
            raise ValueError("无效的升级记录")
        bb, ff, c4, stage, ms, reply, phase, wire, a10, a11, c4phase, payload, brand = packet[3:]
        return dict(
            bb=bb,
            ff=ff,
            last_wire=wire,
            reply=reply,
            phase=phase,
            a10=a10,
            a11=a11,
            c4=c4,
            nikon_c4_stage1=stage,
            c4_ms=ms,
            c4_phase=c4phase,
            c4_payload=payload,
            brand_before=brand,
        )

    def live(self):
        p = self.raw(0, "<IHHIHHBBBBIII")
        if p[:3] != (0x4D465449, 1, 40) or p[9] > (8 if self.rev == 0x19 else 1):
            raise ValueError("计量回包不符")
        return p

    def state(self):
        p = self.raw(0x115, "<4s12BII")
        if p[:2] != (b"C15S", 1):
            raise ValueError("未知状态页")
        return p

    @staticmethod
    def _key(state, ref):
        """Track mode, guards, anchor, last RX plan and trim, not ticking counters or live ADC."""
        if len(ref) != 64:
            raise ValueError("功率回包不完整")
        return state[2:13], ref[:28], ref[63] & 0xF8

    def snapshot(self):
        return self._snapshot()[0]

    def _diagnostics(self):
        info = power.status(self, idle=True, stop=True, revision=self.rev)
        if self.tag[:4] == b"R100":
            # BB19 on both models uses PA6 on the X5 N. Only the lamp side
            # of the shared diagnostic protocol moved from PB15 to PB5.
            names = dict(zip(GUARDS, self.guards, strict=True))
            info["inhibits"] = [names[key] for key in info["inhibits"]]
            info["last_pb5_inhibits"] = [names[key] for key in info.pop("last_pb15_inhibits")]
            for record in (info, info["stop"]):
                if "pb15_count" in record:
                    record["pb5_count"] = record.pop("pb15_count")
        return info

    def _snapshot(self):
        for _ in range(4):
            self.check()
            a = self.state()
            before = self.live()
            p = self.page(0x113)
            fa = decode_status(p, revision=self.rev)
            shot = self.raw(1, SHOT) if before[9] else None
            reference = power.read_power(self)
            boot = self.startup()
            details = (
                self._diagnostics() if self.rev == 0x19 else None
            )
            live = self.live()
            z = self.state()
            end = self.page(0x113)
            self.check()
            if (
                a[:13] != z[:13]
                or before[3] != live[3]
                or p[:28] != end[:28]
                or len(end) != 64
                or (p[63] & 0xF8) != (end[63] & 0xF8)
                or (shot and shot[0] != live[3])
                or z[11]
            ):
                continue
            native, role, film, brand, flag, peer, wire, ready, bits, _, phase, d0, e1 = z[2:]
            if (
                p[5] != peer
                or p[6] != role
                or fa["fttl"] != (film == 1)
                or fa["requires_confirmation"] != (film == 2)
                or ready != live[6]
            ):
                continue
            match = flag == 1 and wire == peer == self.rev and fa["paired"]
            if film not in (0, 1, 2) or ready > 1 or flag > 1:
                raise ValueError("灯体状态字段超出范围")
            mode = ("TTL", "M", "Multi", "?")[native & 3]
            if film == 2:
                mode = "PROFILE ERROR"
            elif film == 1 and mode == "TTL":
                mode = "FTTL" if match and not native & 0x10 else "FTTL OFF"
            inhibit = [guard for n, guard in enumerate(self.guards) if bits & (1 << n)]
            if film == 2:
                inhibit.append("PROFILE ERROR")
            elif film == 1 and not (native & 3):
                if not match:
                    inhibit.append("CHECK X5 FW" if flag and peer != self.rev else "PAIR X5 N")
                if native & 0x10:
                    inhibit.append("TURN H OFF")
            gate = gate_info(shot) if shot else None
            result = dict(
                profile=self.profile,
                marker=self.tag.hex(),
                target=self.rev,
                peer=peer,
                wire=wire,
                paired=match,
                brand=brand,
                role=role,
                phase=phase,
                d0=d0,
                e1=e1,
                mode=mode,
                ready=bool(ready),
                hss=bool(native & 0x10),
                inhibits=inhibit,
                clock=live[11],
                filtered=live[4],
                raw_adc=live[5] if live[12] & 1 else None,
                shots=live[3],
                last_shot=gate,
                last_film_reference=reference,
                reference=fa,
                boot=boot,
                engineering=details,
            )
            return result, self._key(z, end)
        raise ChangingSnapshot("连续四次读到变化中的状态，未关联两发数据")

    def capture(self):
        """Keep engineering bytes separate from the interpreted PA6 evidence.
        A previous X5 trace can remain in RAM after a later wireless shot.
        """
        if self.rev != 0x19:
            return self.snapshot()
        for _ in range(3):
            header = self.page(0x100)
            s, key = self._snapshot()
            h = self.live()
            if h[3] != s["shots"]:
                continue
            history = [self.raw(i, SHOT) for i in range(1, h[9] + 1)]
            if any(row[0] != (h[3] - i) & 0xFFFFFFFF for i, row in enumerate(history)):
                continue
            if len(header) != 56 or header[:6] != b"ITDX\1\0":
                raise ValueError("无效的底座快照")
            parts = [0x106, 0x107, 0x108, 0x109, 0x10A, 0x10D, 0x10E, 0x110, 0x112, 0x113, 0x115, 0x116]
            if header[6:8] == b"\x1f\0":
                parts.extend(range(0x101, 0x106))
            raw = {i: self.page(i) for i in parts}
            state = struct.unpack("<4s12BII", raw[0x115])
            if state[:2] != (b"C15S", 1):
                raise ValueError("底座状态页标记不符")
            if (
                self._key(state, raw[0x113]) != key
                or self._key(self.state(), self.page(0x113)) != key
                or h[3] != self.live()[3]
                or header != self.page(0x100)
            ):
                continue
            pages = {f"{i:03x}": data.hex() for i, data in raw.items()}
            self.check()
            pages["100"] = header.hex()
            try:
                decoded, rx = rx_history(bytes.fromhex(pages["116"]), h[3], history)
            except ChangingSnapshot:
                continue
            s["engineering"].update(
                history=decoded,
                rx_timing=rx,
                raw_shots=[struct.pack(SHOT, *row).hex() for row in history],
                raw_last_pages=pages,
            )
            return s
        raise ChangingSnapshot("采集期间闪光序号或热靴快照变化，未合并不同时刻的数据")

    def _screen_frame(self, check_context):
        def read(indices):
            chunks = [self.page(0x8000 + i) for i in indices]
            if any(len(chunk) != 64 for chunk in chunks):
                raise ValueError("屏幕数据缺块")
            return chunks

        if not self.tag.startswith(b"R100"):
            return b"".join(read(range(1720)))

        # iT32R redraws the live RGB565 buffer while USB is reading it.
        # Keep the animated battery bars in one vertical strip. Elsewhere
        # reread one scanline at a time, spacing duplicate reads by 10 USB
        # transfers so both don't land in the same transient clear.
        columns = 10  # 320 pixels / 32 pixels per 64-byte transfer
        top = 20 * columns
        groups = [range(x, top, columns) for x in range(columns)]
        groups.extend(range(i, i + columns) for i in range(top, 1720, columns))
        tiles = [None] * 1720
        for n, indices in enumerate(groups):
            if n and n % 20 == 0:
                check_context()
            previous = read(indices)
            for _ in range(8):
                current = read(indices)
                if current == previous:
                    for i, data in zip(indices, current):
                        tiles[i] = data
                    break
                previous = current
            else:
                raise ChangingSnapshot("屏幕局部持续变化，本次没有保存")
        return b"".join(tiles)

    def screen(self, path):
        if self.rev != 0x19 or path.suffix.lower() != ".png":
            raise ValueError("仅工程版支持读屏，文件名须以 .png 结尾")
        if path.exists() or path.is_symlink():
            raise ValueError("请指定新的 PNG 文件名")

        # Catch a dial move, detach or shutter event even if a redraw is delayed.
        # A blinking icon can make A/B/A the first matching pair. Never assemble
        # a screenshot by voting on tiles from unrelated frames.
        def context():
            self.check()
            header = self.raw(0x110, "<IHHHHIII16s16s")
            if header[:6] != (0x314B4344, 1, 56, 320, 172, 1):
                raise ValueError("显示缓冲区未就绪或尺寸不匹配")
            state = self.state()
            if state[11]:
                raise ChangingSnapshot("灯体正在闪光，取消读屏")
            return header[:8], self._key(state, self.page(0x113)), self.live()[3]

        initial = context()

        def check_context():
            if context() != initial:
                raise ChangingSnapshot("读屏期间状态发生变化，本次没有保存")

        frames = set()
        attempts = 4 if self.tag.startswith(b"R100") else 3
        for _ in range(attempts):
            frame = self._screen_frame(check_context)
            check_context()
            if frame in frames:
                png = power.rgb565_png(frame, 320, 172)
                with path.open("xb") as f:
                    f.write(png)
                return
            frames.add(frame)
        raise ChangingSnapshot("多次读屏未取得两幅相同画面，本次没有保存")


def confirmed(first, now):
    def docked(s):
        return (
            s["paired"]
            and s["role"] == 0
            and s["brand"] == 2
            and s["phase"] in (0, 3)
            and s["target"] == s["peer"] == s["wire"] == s["boot"]["last_wire"]
            and s["reference"]["wire_peer"] == s["reference"]["expected_peer"]
        )

    return (
        docked(first)
        and docked(now)
        and first["marker"] == now["marker"]
        and all(now[k] > first[k] for k in ("d0", "e1"))
    )


def at_max_duration(reading):
    """Use the saved FTTL reference and ADC. Never infer a limit merely from 1/1."""
    if not reading or not reading.get("valid") or reading.get("approx_manual") != "1/1":
        return False
    adc = reading["pre_filtered"]
    ceiling = 3500 * 495**2 // adc**2 if 448 <= adc < 495 else 3500
    return reading["gate_us"] >= ceiling


def brief(s):
    gate = s["last_shot"]
    causes = {
        "radio_stop": "无线 STOP",
        "dock_release": "合体同步线释放",
        "timer_limit": "灯内超时停止",
        "reference_cap": "达到设定功率",
    }
    end = "无"
    if gate:
        t = f"{gate['us']} µs" if gate["us"] is not None else "时长未知"
        end = f"{causes.get(gate['end'], '普通或来源未知')} {t}"
    ref = s["reference"]
    last = ref.get("last_live")
    if (gate and gate["us"] is not None and at_max_duration(last)
            and gate["end"] == last["cause"] and abs(gate["us"] - last["gate_us"]) <= 0.06):
        end = f"已达最大闪光时长 {t}"
    base = ref["last_mounted"]
    details = ""
    if s["mode"] == "FTTL":
        details = "  合体基准 " + ((base["approx_manual"] or "<1/128") if base else "暂无")
        if s["role"] == 4:
            trim = ref["trim_thirds"]
            if ref["locked_rx"]:
                details += f"  微调 {trim / 3:+.1f} 档"
            details += f"  分体目标 {ref['rx_ceiling_us']} µs  备用定时器 {ref['rx_timer_us']} µs"
    fault = ",".join(s["inhibits"]) or "无"
    model = "iT32R" if s.get("marker", "").startswith("52313030") else "iT32"
    return (
        f"{model} FTTL F1.0 {s['profile']}  X5 读数 BB{s['peer']:02X}  模式 {s['mode']}  "
        f"就绪 {int(s['ready'])}  拦截 {fault}  D0 {s['d0']}  E1 {s['e1']}  "
        f"C4/阶段1 {s['boot']['nikon_c4_stage1']}  已记录 {s['shots']} 发  上发 {end}{details}"
    )


def idle_check(first, previous, now):
    if now["shots"] != first["shots"]:
        raise ValueError("静置期间出现新的门控记录，请停止测试")
    if previous["ready"] and not now["ready"]:
        raise ValueError("静置期间失去就绪，请检查现场")
    if previous["filtered"] - now["filtered"] >= 20 or (
        previous["raw_adc"] is not None
        and now["raw_adc"] is not None
        and previous["raw_adc"] - now["raw_adc"] >= 80
    ):
        raise ValueError("静置期间电容读数骤降，请停止测试")


def verify(reader, seconds, *, fresh=False, emit=print, clock=time.monotonic, pause=time.sleep):
    start = clock()
    first = prev = reader.snapshot()
    emit(brief(first))
    if fresh and (first["shots"] or first["last_shot"] or first["reference"]["rx_arms"]):
        raise ValueError("首次读数已有门控或分体启动记录，不能确认开机静置，请核实现场")
    since = None
    candidate = first
    last = start
    while True:
        pause(0.12)
        now = reader.snapshot()
        tick = clock()
        idle_check(first, prev, now)
        if since is None:
            if confirmed(candidate, now) and now["ready"] and not now["inhibits"]:
                emit("已确认合体版本和新的 D0、E1。开始静置观察，请从侧后方留意墙面反光。")
                since = tick
                last = tick
                base = now
            elif tick - start > 25:
                raise ValueError("未确认匹配的合体回包、回电就绪和无拦截。请检查状态，先不要试闪")
            elif (
                candidate["peer"] != now["peer"]
                or candidate["phase"] != now["phase"]
                or candidate["brand"] != now["brand"]
                or not candidate["paired"]
                or candidate["role"] != now["role"]
                or candidate["boot"]["last_wire"] != reader.rev
            ):
                candidate = now
        elif (
            not now["paired"]
            or not now["ready"]
            or now["inhibits"]
            or now["role"] != 0
            or now["phase"] not in (0, 3)
            or now["brand"] != 2
            or now["boot"]["last_wire"] != reader.rev
            or now["d0"] < prev["d0"]
            or now["e1"] < prev["e1"]
        ):
            raise ValueError("核验期间就绪、拦截、底座身份或计数异常")
        elif tick - last >= min(15, seconds) or tick - since >= seconds:
            if not confirmed(base, now):
                if tick - last >= min(15, seconds):
                    raise ValueError("底座回包停止更新")
            else:
                emit(brief(now))
                if tick - since >= seconds:
                    emit(f"已观察 {seconds} 秒，未发现新增门控或电容骤降。请另行确认现场没有意外强光。")
                    return now
                last = tick
                base = now
        prev = now


def record(reader, path, seconds, *, clock=time.monotonic, pause=time.sleep, emit=print):
    if path.suffix.lower() != ".jsonl":
        raise ValueError("请指定新的 .jsonl 文件名")
    start = clock()
    previous = None
    with path.open("x", encoding="utf-8") as stream:
        while clock() - start < seconds:
            try:
                s = reader.capture()
            except ChangingSnapshot as exc:
                s = dict(skipped=str(exc))
            s["host_elapsed_s"] = round(clock() - start, 6)
            stream.write(json.dumps(s, ensure_ascii=False) + "\n")
            stream.flush()
            if "shots" in s and previous != s["shots"]:
                emit(brief(s))
                previous = s["shots"]
            pause(0.15)
    if previous is None:
        raise ValueError("没有完整的 USB 记录")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--once", action="store_true")
    group.add_argument("--screen", type=Path)
    group.add_argument("--log", type=Path, help="正常运行时只读记录到新 .jsonl 文件")
    group.add_argument("--verify", action="store_true", help="仅在关机装稳底座后做只读静置检查")
    ap.add_argument("--fresh", action="store_true", help="写入后核验，首帧必须没有本次开机的门控或分体启动")
    ap.add_argument("--profile", choices=tuple(TAGS.values()))
    ap.add_argument("--wait", type=int, default=0)
    ap.add_argument("--seconds", type=int, default=180)
    ap.add_argument("--it32r", action="store_true", help="仅连接 iT32R 圆头 F1.0")
    args = ap.parse_args()
    identity = ("iT32R Film Meter", "IT32RF01") if args.it32r else ("iT32 Film Meter", "IT32FM01")
    if args.fresh and not args.verify:
        ap.error("--fresh 只能配合 --verify")
    if not 0 <= args.wait <= 600 or not 15 <= args.seconds <= 3600:
        ap.error("请使用 0 到 600 秒等待和 15 到 3600 秒观察")
    import usb.core
    import usb.util

    limit = time.monotonic() + args.wait
    while True:
        units = [
            d
            for d in usb.core.find(find_all=True, idVendor=0x1209, idProduct=1)
            if (d.product, d.serial_number) == identity
        ]
        if units or time.monotonic() >= limit:
            break
        time.sleep(0.6)
    if len(units) != 1:
        raise SystemExit("需要一台正常启动且型号匹配的灯，未操作任何设备")
    try:
        reader = Reader(units[0], args.profile, round_body=args.it32r)
        if args.verify:
            verify(reader, args.seconds, fresh=args.fresh)
        elif args.log:
            record(reader, args.log, args.seconds)
        elif args.screen:
            reader.screen(args.screen)
        else:
            print(json.dumps(reader.capture(), indent=2, ensure_ascii=False))
    finally:
        usb.util.dispose_resources(units[0])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, struct.error) as exc:
        raise SystemExit(f"核验未完成。{exc}")
