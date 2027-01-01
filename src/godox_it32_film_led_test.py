"""Offline square iT32 LED2 replay. Run native key scan, LVGL, DAC and gate code."""

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

import godox_it32_clean_native as t
import godox_it32_clean_rx_test as rx
from godox_x5n_replay import L, R, check, put, run
from godox_x5n_receiver_test import val


def _call(c, offset, *args):
    for i, arg in enumerate(args):
        c.reg_write(UC_ARM_REG_R0 + i, arg)
    return run(c, L + offset, count=90000000)


def _panel(image, wifi, *, film=True):
    c = t.cold(image)
    c.mem_map(0xE0001000, 4096)
    t.v.prepare_exposure(c, 0, 495)
    t.timing_fixture(c)
    t.lamp_init(c, wifi)
    put(c, t.FILM_MODE, int(film))
    put(c, t.BODY_SHOE_BRAND, 0 if wifi else 2)
    put(c, t.S, rx.mounted(1060), 4)
    put(c, R + 0x160C, 0x40003000, 4)  # LVGL timer watchdog
    put(c, 0x40020010, 0xFFFF, 4)  # release PA8 and PA9
    for off, n in ((0x109, 1), (0x10A, 0), (0xB8, 0), (0xA03, 3), (0xA4, 14), (0xAE9, 4)):
        put(c, R + off, n)
    # Native DAC and LVGL initialization. Only skip the panel transport.
    for entry in (0x1360C, 0x3DCD8, 0x44320, 0x44374, 0x4B4AC):
        _call(c, entry)
    t.stub(c, L + 0x2AC88, lambda cpu, *_: cpu.reg_write(UC_ARM_REG_PC, L + 0x36F49))
    _call(c, 0x47D50)
    _ticks(c, 2)
    return c


def _ticks(c, count, pressed=False):
    put(c, 0x40020810, 0xEFFF if pressed else 0xFFFF, 4)  # PC12 active low
    for _ in range(count):
        _call(c, 0x47410, 20)
        _call(c, 0x120F4)
        _call(c, 0x4748C)


def _dispatch(c):
    _call(c, 0x231A8)  # patched foreground, then the factory screen task
    _call(c, 0x47D50)
    _ticks(c, 26)
    _call(c, 0x47D50)


def _short(c):
    _ticks(c, 6, True)
    _ticks(c, 3)
    _dispatch(c)


def _shot(c, wifi):
    # Use the same CPU that owns the visible page. Never inject the shot counter.
    check(not val(c, R + 0x1FC00), "spurious shot before shutter")
    # Release the radio fixture's GPIOC read hook before sampling PC12 again.
    with rx.transient(c):
        if wifi:
            radio = rx.Radio(c, 12, t.wire(0xE2, 3))
            rx.radio_input(c, t.wire(0xE1, 3))
            check(radio.edges == [(1, 0), (65536, radio.elapsed)], "missing RX flash")
        else:
            shot = t.v.lamp(c, 12, expected_limit=3500)
            check(shot["ticks"] == 12, "missing wired flash")
    check(val(c, R + 0x1FC00) == 1, "missing shot record")
    _dispatch(c)


def _roundtrip(image, wifi):
    c = _panel(image, wifi)
    home = 2 if wifi else 0
    outputs = {}

    def byte(off):
        return val(c, R + off, 1)

    def expect(page, on, level):
        state = (byte(0xBE3), byte(0x973), byte(0xAE8), byte(0x153D), byte(0xAE9) + 1)
        want = (page, page, on, on, level)
        check(state == want, ("LED state", wifi, state, want))
        check(val(c, t.FILM_MODE, 1) == 1 and byte(0x828) == wifi and not byte(0xAF9), "lost FTTL")
        if page == 11:
            label = val(c, R + 0x1EE0)
            actual = bytes(c.mem_read(val(c, label + 36), 4)).split(b"\0")[0]
            check(not val(c, label + 28) & 1 and actual == str(level).encode(),
                  ("wrong LED readout", level, actual))
        # Native gradual DAC ramp takes two calls per increment.
        for _ in range(210):
            _call(c, 0x14AC4)
        dac = val(c, 0x4000741C)
        check(dac == (50 + level * 5 if on else 0), ("DAC", on, level, dac))
        if on:
            outputs[level] = dac

    def half(seq, *, stale=False, held=False):
        if wifi:
            rx.radio_input(c, t.wire(0xE3, seq))
            if stale:
                _call(c, 0x47410, 351)
        else:
            put(c, t.CONTACT, seq + int(held), 4)
            put(c, t.CONTACT + 4, (val(c, t.TIME) - 501 * stale) & 0xFFFFFFFF, 4)
            for off, n in ((12, 0xA5), (18, seq), (19, 1), (22, 1)):
                put(c, t.CONTACT + off, n)
        _dispatch(c)

    _ticks(c, 6, True)
    check(byte(0xBE3) == home and not byte(0xAE8), "LED before release")
    _ticks(c, 3)
    _dispatch(c)
    expect(11, 1, 5)
    level = 5
    for step in [1] * 6 + [-1] * 10 + [1]:
        put(c, R + 0x94, step & 0xFFFFFFFF, 4)
        _ticks(c, 2)
        level = min(10, max(1, level + step))
        expect(11, 1, level)
    _short(c)
    expect(home, 0, level)
    _short(c)
    expect(11, 1, level)
    half(1, stale=True)
    expect(11, 1, level)
    half(2)
    expect(home, 1, level)
    _short(c)
    expect(11, 1, level)
    half(2, held=True)
    expect(11, 1, level)
    _shot(c, wifi)
    expect(home, 1, level)
    _short(c)
    expect(11, 1, level)
    _short(c)
    expect(home, 0, level)
    _short(c)
    expect(11, 1, level)
    put(c, R + 0xB67, 1)
    _call(c, 0x14AC4)
    check(not byte(0xAE8) and not val(c, 0x4000741C), "low battery did not stop LED")
    return dict(dac_1_to_10=[outputs[i] for i in range(1, 11)], set_off=True,
                half_keeps_light=True, shot_keeps_light=True, stale_and_held_ignored=True,
                reopened_level=level, low_battery_stop=True)


def test(image, engineering):
    with t.target(image, engineering):
        report = {}
        for name, wifi in (("dock", 0), ("rx", 4)):
            report[name] = _roundtrip(image, wifi)
        for case in ("ttl", "low"):
            c = _panel(image, 0, film=case != "ttl")
            if case == "low":
                put(c, R + 0xB67, 1)
            _short(c)
            check(not val(c, R + 0xAE8, 1) and not val(c, R + 0x153D, 1), ("unwanted LED", case))
            if case == "ttl":
                check(not val(c, R + 0xBE3, 1) and val(c, R + 0xB1A, 1) == 6, "stock TTL SET lost")
            report[case] = True
        return report
