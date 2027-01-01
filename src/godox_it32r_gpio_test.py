# /// script
# requires-python = ">=3.11"
# dependencies = ["unicorn==2.1.4"]
# ///
"""Replay the iT32R V1.02 GPIO, ADC and power decisions without a device.

The CPU runs the supplied lamp image. DMA samples, pin inputs and EXTI
pending bits are simulated. We log delay arguments and optical dispatch
instead of waiting or executing the common flash handler. Nothing here
measures current, temperature, voltage, optical output or wall-clock time.
"""

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

from godox_x5n_replay import L, R, board, check, put, run

PA, PC, PH = 0x40020000, 0x40020800, 0x40021C00
EXTI, ADC = 0x40013C00, 0x40012000
GPIO_INIT, ADC_INIT, DMA_INIT = 0x13694, 0x1355C, 0x13AE8
FILTER, USB, OPTICAL, BOOST = 0xCA20, 0x29960, 0xA874, 0xC5E4
MS, US, DISPATCH, SPI_BYTE = 0x2AB70, 0x2ABE0, 0xC058, 0x32468


def read(c, address, size=1):
    return int.from_bytes(c.mem_read(address, size), "little")


class Pins:
    def __init__(self, image):
        c = self.cpu = board(L, image)
        c.mem_map(0x10000000, 0x10000)  # CCM, initialized by the scatter loader
        c.mem_map(0xE0001000, 4096)
        c.mem_map(0xE000E000, 4096)
        run(c, L + 0x188, L + 0x262)
        for off, value in ((0xA4, 12), (0xAFB, 1), (0xB07, 20), (0xBB, 0)):
            put(c, R + off, value)
        for off in (GPIO_INIT, ADC_INIT, DMA_INIT):
            run(c, L + off)
        run(c, L + 0x49A92, L + 0x49A9E)

        self.events = []
        for off in (MS, US, DISPATCH, SPI_BYTE):
            c.hook_add(UC_HOOK_CODE, self.call, begin=L + off, end=L + off)
        for port in range(PA, PH + 1, 0x400):
            c.hook_add(UC_HOOK_MEM_WRITE, self.write, begin=port + 24, end=port + 24)

    def call(self, c, address, size, ctx):
        if address == L + SPI_BYTE:
            self.events.append(f"spi:{c.reg_read(UC_ARM_REG_R0):02x}")
            return  # observe the outgoing byte and let the GPIO driver send it
        if address == L + DISPATCH:
            check(read(c, R + 0xB7E) == 1, "missing optical dispatch flag")
            self.events.append("dispatch")
        else:
            unit = "ms" if address == L + MS else "us"
            self.events.append(f"{unit}:{c.reg_read(UC_ARM_REG_R0)}")
        c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

    def write(self, c, access, address, size, value, ctx):
        port = chr(ord("A") + (address - PA) // 0x400)
        for pin in range(16):
            if value & (0x10001 << pin):
                self.events.append(f"P{port}{pin}={value >> pin & 1}")

    def sample(self, pa0=474, pa1=620, pa6=333, pc0=444, pc3=555, pc4=495):
        # Unsorted extremes around two unequal middle readings exercise
        # each rank's sort and (middle1 + middle2) >> 3.
        for i in range(4):
            for j, count in enumerate((pa0, pa1, pa6, pc0, pc3, pc4)):
                raw = (4095, max(0, 4 * count - 1), 4 * count + 1, 0)[i]
                put(self.cpu, R + 0x1510 + 24 * i + 4 * j, raw, 4)
        run(self.cpu, L + FILTER)

    def step(self, off):
        self.events.clear()
        run(self.cpu, L + off)
        return list(self.events)


def adc_test(image):
    sim = Pins(image)
    c = sim.cpu
    for port, pin, mode in ((PA, 0, 3), (PA, 1, 3), (PA, 2, 1), (PA, 3, 1),
                            (PA, 4, 0), (PA, 6, 3), (PA, 7, 1), (PC, 0, 3),
                            (PC, 2, 1), (PC, 3, 3), (PC, 4, 3), (PC, 10, 1), (PH, 1, 0)):
        check(read(c, port, 4) >> (2 * pin) & 3 == mode, ("GPIO mode", hex(port), pin))
    check(read(c, 0x40013808, 4) >> 4 & 15 == 7 and read(c, EXTI) & 2
          and read(c, EXTI + 12) & 2 and not read(c, EXTI + 8) & 2
          and read(c, PH + 12) & 12 == 4, "PH1 pull-up and falling EXTI1")
    count = (read(c, ADC + 0x2C, 4) >> 20 & 15) + 1
    ranks = [read(c, ADC + 0x34, 4) >> (5 * i) & 31 for i in range(count)]
    check(ranks == [0, 1, 6, 10, 13, 14], ("ADC ranks", ranks))
    sim.sample(111, 222, 333, 444, 555, 666)
    values = [read(c, R + off, 2) for off in range(0xAD6, 0xAE2, 2)]
    check(values == [666, 222, 333, 555, 111, 444], ("DMA filter", values))
    for sample, target in ((474, 1), (475, 0)):
        sim.sample(pa0=sample)
        for i in range(41):
            sim.step(0x1BB4)
            check(read(c, R + 0xB80) == (target if i == 40 else 1 - target), ("PA0", i, sample))
    for value, ready in ((447, 0), (448, 1)):
        # Independent initial states. A running lamp has hysteresis.
        m = Pins(image)
        m.sample(pc4=value)
        m.step(0x30BA0)
        check(read(m.cpu, R + 0xB44, 2) == value and read(m.cpu, R + 0xB46) == ready,
              ("PC4 initial readiness", value))
    return dict(channels=ranks, filtered_ad6_to_ae0=values, pa0_switch_poll=41,
                pc4_initial_ready={"447": False, "448": True})


def usb_test(image):
    low = ["PC2=0", "ms:2", "PA2=0", "ms:3", "PA2=1"]
    normal = ["PC2=1", "PA2=1"]
    inhibited = [1, 4, 5, 6]
    for status in range(7):
        for sample in ((0, 570, 571, 620) if status == 0 else (620,)):
            sim = Pins(image)
            c = sim.cpu
            sim.sample(pa1=sample)
            put(c, R + 0xB6B, status)
            put(c, PA + 16, 0, 4)
            for poll in range(1, 35):
                events = sim.step(USB)
                check(bool(read(c, R + 0xA1) & 8) == (poll >= 25), ("PA4 insert", poll))
                if poll < 25 or status in inhibited:
                    expected = ["PA2=0"]
                elif poll == 25:
                    expected = ["PC2=1"]
                elif poll == 34:
                    expected = low if sample <= 570 else normal
                else:
                    expected = []
                check(events == expected, ("USB", status, sample, poll, events))
            put(c, PA + 16, 16, 4)
            for poll in range(1, 26):
                events = sim.step(USB)
                check(bool(read(c, R + 0xA1) & 8) == (poll < 25), ("PA4 remove", poll))
            check(events == ["PA2=0"], ("PA2 unplug", events))
    return dict(pa4_debounce_polls=25, active_poll=10, pa1_0_570=low, pa1_571_620=normal,
                pc3_inhibit_states=inhibited)


def battery_test(image):
    # +236B4 filters the DMA buffer four times before selecting the level.
    # These are initial display levels, distinct from USB and boost control.
    sim = Pins(image)
    c = sim.cpu
    levels = {}
    for usb, points in ((False, [749, 789, 818]), (True, [798, 827, 860])):
        put(c, R + 0xA1, 8 if usb else 0)
        for i, point in enumerate(points):
            for count, expected in ((point - 1, i), (point, i + 1)):
                sim.sample(pa1=count)
                sim.step(0x236B4)
                check(read(c, R + 0xAE6) == expected, ("PA1 level", usb, count))
        levels["usb" if usb else "battery"] = points
    return levels


def low_battery_test(image):
    """Drive the two power paths with historical PA1 counts, not volts.

    Cold start with equal DMA readings in all four groups. PC3 is nominal,
    keys released, PA3 readback low. The idle counter is kept at zero to
    isolate low-battery shutdown from the separate sleep/clock path.
    """
    def start(raw, usb):
        sim = Pins(image)
        c = sim.cpu
        c.mem_map(L - 4096, 4096)  # simulated configuration page
        put(c, R + 4, 0x40024000, 4)
        put(c, R + 0x1650, 0x40003000, 4)
        put(c, PA + 16, 0 if usb else 16, 4)
        put(c, PC + 16, 0x6002, 4)
        put(c, R + 0xA4, 8 if usb else 12)
        put(c, R + 0xBE7, 10 if usb else 0)
        put(c, R + 0xB6E, 0x7B)
        for i in range(4):
            for j, sample in enumerate((1760, raw, 1750, 1600, 2220, 0)):
                put(c, R + 0x1510 + 24*i + 4*j, sample, 4)
        sim.step(0x558B8)
        sim.step(0x236B4)
        check(read(c, R + 0xAD8, 2) == raw // 4, "PA1 filter")
        return sim

    records = {}
    for raw in (3091, 3054, 3038, 2932, 2915, 25, 183, 0, 2903, 2904, 2943, 2944, 2283, 2284):
        item = records[str(raw)] = {"filtered": raw // 4}
        for usb in (False, True):
            sim = start(raw, usb)
            c = sim.cpu
            initial = read(c, R + 0xAE6)
            count = 3026 if raw in (25, 2915) else 510 if usb else 25
            threshold = 2944 if usb else 2904
            for n in range(1, count + 1):
                put(c, R + 0x120, 0, 4)
                events = sim.step(0x30B74)
                if n in (24, 25, count):
                    check(read(c, R + 0xB69) == int(raw < threshold and n >= 25),
                          ("low battery", raw, usb, n))
                check(read(c, R + 0xAB4) == int(not usb and raw < threshold and n >= 3026),
                      ("shutdown request", raw, usb, n))
                if usb and n in (10, 260, 510):
                    expected = (["PC2=0", "ms:2", "PA2=0", "ms:3", "PA2=1"]
                                if raw < 2284 else ["PC2=1", "PA2=1"])
                    check(events == expected, ("USB output", raw, n, events))
                    item["usb_events"] = events
            item["usb" if usb else "battery"] = {
                "initial_bars": initial, "low": bool(read(c, R + 0xB69)),
                "polls": count, "shutdown_requested": bool(read(c, R + 0xAB4))}
            if not usb and raw == 25:
                sim.events.clear()
                run(c, L + 0x23180, L + 0x16AC8, count=2000000)
                off = [event for event in sim.events if event.startswith(("PA7=", "PA3=", "PC11=", "PC2="))]
                check(off == ["PA7=0", "PA3=0", "PC11=1", "PC2=0"], ("power off", off))
                item["power_off"] = off
    return {"condition": "Synthetic fixed PA1, normal PC3, no idle timeout, USB already present or battery only",
            "usb_polls_checked": [10, 260, 510], "pa1_raw": records}


def protection_test(image):
    # Sample each analog input independently to detect mistaken channel swaps.
    for pa6, pc3, a, b in ((131, 555, 1, 0), (132, 555, 0, 0), (971, 555, 2, 0),
                           (333, 182, 0, 5), (333, 183, 0, 1), (333, 286, 0, 0)):
        sim = Pins(image)
        sim.sample(pa6=pa6, pc3=pc3)
        for i in range(11):
            sim.step(0x28E68)
            sim.step(0x15B34)
            states = (read(sim.cpu, R + 0xB6A), read(sim.cpu, R + 0xB6B))
            check(states == ((a, b) if i == 10 else (0, 0)), ("thermal", pa6, pc3, i, states))
    for a, b, enabled in ((0, 0, 1), (5, 0, 0), (0, 5, 0)):
        sim = Pins(image)
        for off, value in ((0xB4B, 1), (0xB6E, 0x7B), (0xB6A, a), (0xB6B, b)):
            put(sim.cpu, R + off, value)
        check(sim.step(BOOST) == [f"PA3={enabled}"] and read(sim.cpu, R + 0xAED) == enabled,
              ("PA3 inhibit", a, b))
    return dict(thermal_poll=11, pa3_blocked_by=["B6A=5", "B6B=5"])


def optical_test(image):
    cases = ((0, 0, 0, False, 0), (1, 0, 0, True, 0), (1, 0, 2, False, 0),
             (2, 0, 0, False, 10000), (2, 9901, 0, False, 9901),
             (2, 9900, 0, True, 0), (2, 1, 0, True, 0))
    for mode, counter, level, fire, after in cases:
        sim = Pins(image)
        c = sim.cpu
        put(c, PH + 16, level, 4)
        put(c, EXTI + 20, 2, 4)
        put(c, R + 0x1570 + read(c, R + 0xD2), mode)
        put(c, R + 0xB66, counter, 2)
        events = sim.step(OPTICAL)
        check(events == ["us:1"] + (["dispatch"] if fire else []) and
              read(c, R + 0xB66, 2) == after and read(c, R + 0xB7E) == 0,
              ("PH1 optical", mode, counter, level, events))
        if mode == 2 and counter == 0:
            # Generate update interrupts in the same S2 instance. The DAC
            # shares this vector and needs its handle initialized as well.
            sim.step(0x13B88)
            sim.step(0x13638)
            irq = read(c, L + 70 * 4, 4)
            check(irq == L + 0x23C71, "TIM6/DAC vector")
            for tick in range(1, 101):
                put(c, 0x40001010, 1, 4)
                run(c, irq)
                check(read(c, R + 0xB66, 2) == 10000 - tick, ("TIM6", tick))
                if tick >= 99:
                    put(c, EXTI + 20, 2, 4)
                    events = sim.step(OPTICAL)
                    check(events == ["us:1"] + (["dispatch"] if tick == 100 else []),
                          ("S2 follow-up", tick, events))
            check(read(c, R + 0xB66, 2) == 0, "S2 rearm")
    return dict(ph1_exti=1, cases=len(cases), s2_initial=10000, s2_accept=[1, 9900],
                s2_min_timer_updates=100)


def direction_test(image):
    sim = Pins(image)
    c = sim.cpu
    c.reg_write(UC_ARM_REG_R0, 4)
    c.reg_write(UC_ARM_REG_R1, 1)
    rx = [e for e in sim.step(0x171EC) if not e.startswith("PA")]
    direction = rx.index("PD2=0")
    sequence = rx[direction:direction + 4]
    check(sequence == ["PD2=0", "PC10=1", "spi:3a", "spi:34"], ("RF receive", rx))
    c.mem_write(R + 0x863, bytes.fromhex("11223344"))
    tx = [e for e in sim.step(0x24B40) if not e.startswith("PA")]
    check(tx == ["PD2=1", "PC10=0", "spi:7f", "spi:11", "spi:22", "spi:33", "spi:44",
                 "spi:35", "us:600", "spi:3b", "PD2=0", "PC10=0"], ("RF transmit", tx))
    return dict(rx=sequence, tx=tx[:-2], idle=tx[-2:])


def test(image):
    return dict(synthetic=True, physical=False, adc=adc_test(image), usb=usb_test(image),
                initial_battery_levels=battery_test(image), low_battery=low_battery_test(image),
                protection=protection_test(image), optical=optical_test(image),
                rf_direction=direction_test(image))
