"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""


from struct import pack, unpack, unpack_from

from unicorn import (
    UC_HOOK_CODE,
    UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE,
    UC_PROT_EXEC,
    UC_PROT_READ,
    UC_PROT_WRITE,
)

from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R11,
)

from godox_f80_native_menu import check_native_menu as check_tcm_menu

from godox_f80_status_link import sync_native_menu_to_shoe

from godox_f80_ttl_lab import check_menu_glyphs, direct_route, lamp, prepare, sync_edge, word

from godox_it32_body_build import FILM_LIMIT_1MS_US

from godox_it32_shoe_build import FILM_SHOE_REVISION, TRACE_CONTACT_REVISION, TRACE_MAIN_REVISION, FTTL_CAMERA_DETECT_REVISION, FTTL_SPLIT_MODE_REVISION, TRACE_SPLIT_FTTL_REVISION, TRACE_WAKE_REVISION, WIRELESS_FTTL_REVISION


from godox_x5n_replay import A, B, L, R, X, board, check, put, replay, run

X5_START = 0xA0000

X5_SIZE = 0x8000

BODY_SETTING = R + 0x1D180

BODY_CAPABILITY = BODY_SETTING + 2

BODY_SHOE_REVISION = BODY_SETTING + 3

BODY_PROBE_DEADLINE = BODY_SETTING + 4

BODY_MILLIS = R + 0x1104

SHOE_STATUS = R + 0x31F

SHOE_POLL_GPIO = X + 0x7360

SHOE_REVISION = R + 0xA21

def check_native_menu(cpu, changes, **options):
    if cpu.mem_read(L + 0x506BC, 4) == bytes.fromhex("00f009bd"):
        from godox_it32_fttl_ui import check_fttl_menu

        return check_fttl_menu(cpu, changes, **options)
    return check_tcm_menu(cpu, changes, **options)

def protect_code(cpu, base, length):
    cpu.mem_protect(base, (length + 4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_protect(R, 0x20000, UC_PROT_READ | UC_PROT_WRITE)

def test_initialization(body, shoe):
    for image, base, addr, size, entry, end in [
        (body, L, BODY_SETTING, 3, 0x188, 0x262),
        (shoe, X, SHOE_STATUS, 1, 0xB4, 0x11C),
    ]:
        cpu = board(base, image)
        protect_code(cpu, base, len(image))
        if base == L:
            cpu.mem_map(0x10000000, 0x10000, UC_PROT_READ | UC_PROT_WRITE)
        cpu.mem_write(addr, bytes([0xFF]) * size)
        run(cpu, base + entry, base + end)
        check(
            bytes(cpu.mem_read(addr, size)) == bytes(size), "startup did not clear mode"
        )

def status_poll(u, link, corrupt=False):
    # Negative test: corrupt the last wire bit after the transmitting ARM has
    # computed the original frame. Both processors still execute their own code.
    def flip_bit(cpu, access, addr, size, value, context):
        if link.flag and link.frame == b"\xd0" and link.rx == 192:
            put(cpu, addr, word(cpu, addr, 4) ^ 0x20, 4)

    hook = None
    start = len(link.transactions)
    if corrupt:
        hook = u.hook_add(UC_HOOK_MEM_READ, flip_bit, begin=B + 16, end=B + 16)
    try:
        ok = sync_native_menu_to_shoe(u, link)
    finally:
        if hook is not None:
            u.hook_del(hook)
    check(ok != corrupt, "unexpected status checksum result")
    polls = [frame for frame in link.transactions[start:] if frame[0] == b"\xd0"]
    check(len(polls) == 1, "incomplete status poll")
    _, reply, bits = polls[0]
    check(bits == 192 and len(reply) == 24, "incomplete status reply")
    check((0xD1 + sum(reply[:-1])) & 255 == reply[-1], "unexpected sender checksum")
    return bytes(reply)

def make_pair(body, shoe):
    u, link = replay(shoe, body, b"", initialize_lamp=True)
    protect_code(u, X, len(shoe))
    protect_code(link.lamp, L, len(body))
    link.lamp.mem_map(0xE0001000, 4096, UC_PROT_READ | UC_PROT_WRITE)
    # Replay the BA/BB startup exchange first, then enter the normal operating
    # phase before the caller requests D0 diagnostics or simulates an exposure.
    put(link.lamp, R + 0xA03, 3)
    return u, link

def prepare_exposure(v, mode, voltage):
    for offset, value in [(0xA4, 12), (0xAF9, mode), (0xB05, 20), (0xBB, 0)]:
        put(v, R + offset, value)
    prepare(v, voltage)

def test_menu_and_exposure(body, shoe, film_limit):
    for changes, stop, special_route, expected in [
        ([], 10, False, 0),
        ([], 10, True, 26),
        ([True], 10, False, 10),
        ([True], 10, True, 10),
        ([True, False], 42, True, 26),
        ([True, False, True], 42, False, 42),
        ([True], 0, False, 0),
        ([True], None, False, film_limit),
        ([True], film_limit + 40, False, film_limit),
    ]:
        u, link = make_pair(body, shoe)
        v = link.lamp
        # replay() selects a special native trigger route to isolate its own
        # byte exchange. Also run the ordinary route with both native flags 0.
        put(v, R + 0x9F2, int(special_route))
        check(word(v, R + 0xA23, 1) == 0, "native route fixture A23")
        enabled = changes[-1] if changes else False
        check(word(v, BODY_SETTING, 1) == 0, "film mode already enabled before UI")
        check(
            check_native_menu(v, changes, onboard_setting=BODY_SETTING) == changes,
            "menu event sequence",
        )
        check_menu_glyphs(v)
        check(word(v, BODY_SETTING, 1) == int(enabled), "native menu state")
        check(word(u, SHOE_STATUS, 1) & 128 == 0, "shoe changed before its poll")
        response = status_poll(u, link)
        expected_status = 9 if special_route else 0
        check(response[2] == (expected_status | int(enabled) << 7), "lamp mode encoding")
        check(bool(word(u, SHOE_STATUS, 1) & 128) == enabled, "shoe mode after poll")
        prepare_exposure(v, 0, 495)
        original_timer = word(v, R + 0xB5C)
        edges = sync_edge(u, link, stop, None, True, True, sample_pc=SHOE_POLL_GPIO)
        if edges:
            if enabled and stop is not None:
                check(edges[-1][1] == stop, "shoe did not release on requested sample")
            limit = film_limit if enabled else 26
            release = edges[-1][1] if enabled else None
            result = lamp(v, release, expected_limit=limit)
            ticks = result["ticks"]
        else:
            check(enabled and stop == 0, "unexpected missing trigger")
            ticks = 0
        check(
            ticks == expected,
            f"menu {changes}, STOP {stop}, got {ticks}, want {expected}",
        )
        check(word(v, R + 0xB5C) == original_timer, "stock duration not restored")
        check(word(v, BODY_SETTING + 1, 1) == 0, "film gate remained active")
        print(
            f"Menu {changes}, special route {special_route}, STOP {stop}, "
            f"gate {ticks} model samples"
        )

    for voltage, mode, ready, ticks in (
        (400, 0, 0, 0),
        (435, 0, 0, 0),
        (450, 0, 1, 10),
        (495, 0x10, 1, 0),
    ):
        u, link = make_pair(body, shoe)
        v = link.lamp
        check_native_menu(v, [True], onboard_setting=BODY_SETTING)
        put(v, R + 0x9F2, 0)
        prepare_exposure(v, mode, voltage)
        response = status_poll(u, link)
        check(bool(response[2] & 128) == (mode == 0), "HSS film status guard")
        check(word(v, R + 0xB44, 1) == ready, "unexpected factory ready state")
        edges = sync_edge(u, link, 10, None, True, True, sample_pc=SHOE_POLL_GPIO)
        expected_edges = [(0, 0), (1, 10 if mode == 0 else 0)]
        check(edges == expected_edges, "unexpected shoe pulse in inhibited lamp test")
        budget = 3500 * 495**2 // 450**2 if film_limit == 3500 and voltage == 450 else film_limit
        pulse = lamp(v, 10, expected_limit=budget)
        check(
            pulse["ticks"] == ticks
            and bool(pulse["gate"]) == bool(ticks)
            and bool(pulse["timer"]) == bool(ticks),
            f"unexpected gate for voltage={voltage} mode={mode:#x}",
        )

    for guard in (0xB70, 0xB77, 0xB1C, 0xAE3, 0xACA):
        u, link = make_pair(body, shoe)
        v = link.lamp
        check_native_menu(v, [True], onboard_setting=BODY_SETTING)
        put(v, R + 0x9F2, 0)
        prepare_exposure(v, 0, 495)
        status_poll(u, link)
        put(v, R + guard, 1)
        edges = sync_edge(u, link, 10, None, True, True, sample_pc=SHOE_POLL_GPIO)
        check(edges == [(0, 0), (1, 10)], "missing shoe pulse in lamp interlock test")
        pulse = lamp(v, 10, expected_limit=film_limit)
        check(not pulse["gate"] and not pulse["timer"], f"lamp interlock {guard:#x} failed")

    for brand in (1, 3):
        _, link = make_pair(body, shoe)
        check(
            check_native_menu(link.lamp, [], onboard_setting=BODY_SETTING, brand=brand)
            == [],
            f"unexpected film control on non-Nikon subpage {brand}",
        )
    print(
        "PASS: cap readiness, HSS, stock busy interlocks and two non-Nikon subpages"
    )

def test_shoe_interlocks(body, shoe, *, split_routing=False):
    for corrupt, recover, input_mode, exti6, connected, expected in (
        (True, False, 0, False, True, []),
        (True, True, 0, False, True, [(0, 0), (1, 10)]),
        (False, False, 2, False, True, []),
        (False, False, 0, True, True, []),
        (False, False, 0, False, False, []),
    ):
        if split_routing and not connected:
            continue  # Detached routing is compared against the stock image.
        u, link = make_pair(body, shoe)
        check_native_menu(link.lamp, [True], onboard_setting=BODY_SETTING)
        status_poll(u, link)
        check(word(u, SHOE_STATUS, 1) & 0xC0 == 0x80, "shoe did not arm")
        if corrupt:
            status_poll(u, link, corrupt=True)
            check(
                word(u, SHOE_STATUS, 1) & 0xC0 == 0xC0,
                "bad frame did not inhibit Film TTL",
            )
        if recover:
            status_poll(u, link)
            check(word(u, SHOE_STATUS, 1) & 0xC0 == 0x80, "valid frame did not re-arm")
        direct_route(u)
        moder = word(u, A, 4)
        put(u, A, (moder & ~(3 << 12)) | (input_mode << 12), 4)
        if exti6:
            put(u, 0x40010400, word(u, 0x40010400, 4) | 64, 4)
        edges = sync_edge(
            u, link, 10, None, connected, True, setup=False, sample_pc=SHOE_POLL_GPIO
        )
        check(
            edges == expected,
            f"shoe interlock failed: {corrupt=} {recover=} {input_mode=} {exti6=} {connected=}",
        )

    print(
        "PASS: bad checksum inhibits trigger, valid frame restores it, "
        "PA6 alternate function, EXTI6 and disconnected shoe inhibit trigger"
    )

def test_shoe_revision(
    body, shoe, stock_shoe, film_limit, *, trace=False, trace_main=False, trace_late=False,
    trace_retry=False, trace_final=False, trace_latch=False, probe_revision=None,
):
    if probe_revision is not None:
        expected_revision = probe_revision
    elif trace_latch:
        from godox_it32_shoe_build import TRACE_LATCH_REVISION

        expected_revision = TRACE_LATCH_REVISION
    elif trace_final:
        from godox_it32_shoe_build import TRACE_LATE_FINAL_REVISION

        expected_revision = TRACE_LATE_FINAL_REVISION
    elif trace_retry:
        from godox_it32_shoe_build import TRACE_LATE_RETRY_REVISION

        expected_revision = TRACE_LATE_RETRY_REVISION
    elif trace_late:
        from godox_it32_shoe_build import TRACE_LATE_REVISION

        expected_revision = TRACE_LATE_REVISION
    else:
        expected_revision = TRACE_MAIN_REVISION if trace_main else FILM_SHOE_REVISION
    native_payloads = []
    for image, revision, expected_ticks in (
        (shoe, expected_revision, 10),
        (stock_shoe, 4, 0),
    ):
        u, link = make_pair(body, image)
        v = link.lamp
        check(
            link.transactions[1]
            == (bytes([0xBB, revision, 0xBC + revision]), (0xBB,), 8),
            "shoe BB identification",
        )
        matched = revision == expected_revision
        check(word(v, SHOE_REVISION, 1) == 4, "native shoe revision changed")
        if probe_revision is not None:
            check(word(v, BODY_SHOE_REVISION, 1) == revision, "wrong raw shoe revision")
        check(word(v, BODY_CAPABILITY, 1) == int(matched), "shoe capability mismatch")
        if matched:
            check_native_menu(v, [True], onboard_setting=BODY_SETTING)
        else:
            check_native_menu(v, [], onboard_setting=BODY_SETTING, expect_film=False)
            # An earlier compatible shoe could have left the preference enabled.
            put(v, BODY_SETTING, 1)
        response = status_poll(u, link)
        status = bytearray(response[:-1])
        status[2] &= 0x7F
        if trace:
            check(bool(status[3] & 0x80) == matched, "X5 diagnostic capability advertise")
            status[3] &= 0x7F
        native_payloads.append(bytes(status))
        prepare_exposure(v, 0, 495)
        edges = sync_edge(u, link, 10, None, True, True, sample_pc=SHOE_POLL_GPIO)
        check(response[2] == (9 | int(matched) << 7), "unexpected native status mode")
        check(edges == [(0, 0), (1, 10 if matched else 0)], "shoe revision pulse")
        pulse = lamp(
            v, 10 if matched else None, expected_limit=film_limit if matched else 26
        )
        check(pulse["ticks"] == expected_ticks, "unmatched shoe armed the body Film TTL gate")

    check(native_payloads[0] == native_payloads[1], "shoe ID changed native D1 status")
    print("PASS: native version exchange, menu visibility and stale preference with an unmatched shoe")

def stock_pulse(body, shoe, mode, selection=None):
    u, link = make_pair(body, shoe)
    v = link.lamp
    if selection is not None:
        check_native_menu(v, [selection], onboard_setting=BODY_SETTING)
    prepare_exposure(v, mode, 495)
    response = status_poll(u, link)
    check(not response[2] & 128, "ordinary mode advertised Film TTL")
    edges = sync_edge(u, link, 0, None, True, True, sample_pc=SHOE_POLL_GPIO)
    check(len(edges) == 2, "ordinary trigger missing")
    budget = 26 if mode == 0 else word(v, R + 0xB5C)
    # In the factory route this edge count does not measure the stock delay.
    pulse = lamp(v, None, expected_limit=budget)
    return pulse["ticks"], pulse["timer"], pulse["gate"][-1][2]

def test_meter_path(body, shoe, film_limit):
    from godox_it32_telemetry_build import START

    u, link = make_pair(body, shoe)
    v = link.lamp
    check_native_menu(v, [True], onboard_setting=BODY_SETTING)
    status_poll(u, link)
    prepare_exposure(v, 0, 495)
    put(v, 0x20000BD8, 168_000_000, 4)
    put(v, 0xE000EDFC, 1 << 24, 4)
    put(v, 0xE0001000, 1, 4)
    put(v, 0xE0001004, 1000, 4)
    put(v, 0x4002641C, R + 0x14CC, 4)
    put(v, 0x40026414, 15, 4)
    put(v, R + 0x14CC + 8 * 4, 1980, 4)
    edges = sync_edge(u, link, 10, None, True, True, sample_pc=SHOE_POLL_GPIO)
    check(edges == [(0, 0), (1, 10)], "meter shot not triggered")

    def advance_counter(cpu, access, address, size, value, context):
        if value == 0x10000:
            put(cpu, 0xE0001004, 1500, 4)

    hook = v.hook_add(
        UC_HOOK_MEM_WRITE, advance_counter, begin=0x40020018, end=0x40020018
    )
    try:
        check(lamp(v, 10, expected_limit=film_limit)["ticks"] == 10, "changed STOP")
        put(v, 0xE0001004, 2000, 4)
        put(v, 0x40026414, 0, 4)
        put(v, R + 0x14CC + 14 * 4, 1520, 4)
        put(v, R + 0x14CC + 20 * 4, 1600, 4)
        run(v, L + START + 28, L + 0x7EE)
    finally:
        v.hook_del(hook)

    fields = unpack("<IIIIIHHHHHBBBBBBI", v.mem_read(0x2001FC28, 40))
    seq, width, first_age, min_age, clock, before, first, minimum = fields[:8]
    mode, reason, samples, flags = fields[10:14]
    check(seq == 1 and 0 < width < 5000 and clock == 168_000_000, "meter gate timing")
    check(0 < first_age <= min_age and before == 1980, "meter pre-flash sample")
    check(first == minimum == 1520, "meter post-flash sample")
    check(mode == reason == 1 and samples == 2 and flags & 0x0B == 0x0B, "meter shot source")
    print("PASS: measured gate transitions, pre/post DMA samples and early sync-release reason")

def test_trace_bridge(body, shoe, film_limit):
    from godox_x5n_trace import TRACE_RAM

    u, link = make_pair(body, shoe)
    v = link.lamp
    # First use the native digital receive path. The next phase independently
    # models a film shot after the stock transition to a GPIO-only hot shoe.
    rx_ready = 0x40013008
    rx_data = 0x4001300C
    rx_hook = u.hook_add(
        UC_HOOK_MEM_READ, lambda cpu, *_: put(cpu, rx_ready, 0, 4),
        begin=rx_data, end=rx_data,
    )
    try:
        for byte in bytes.fromhex("d3084200"):
            put(u, rx_ready, 1, 4)
            put(u, rx_data, byte, 4)
            run(u, X + 0x403C)
    finally:
        u.hook_del(rx_hook)
    check(
        any(frame[0].startswith(bytes.fromhex("b6010042")) for frame in link.transactions),
        "camera D3 did not reach native path",
    )
    put(v, R + 0xAE3, 0)
    check_native_menu(v, [True], onboard_setting=BODY_SETTING)
    prepare_exposure(v, 0, 495)
    status_poll(u, link)
    direct_route(u)
    put(u, B + 16, 0, 4)
    put(u, A + 16, 0x40, 4)
    put(u, 0x40010414, 1 << 11, 4)
    polls = 0

    def assert_q(cpu, pc, size, context):
        nonlocal polls
        polls += 1
        if polls == 10:
            put(cpu, A + 16, 0, 4)

    hook = u.hook_add(UC_HOOK_CODE, assert_q, begin=SHOE_POLL_GPIO, end=SHOE_POLL_GPIO)
    try:
        run(u, X + 0xF10)
    finally:
        u.hook_del(hook)
    check(link.pb7 == [0, 1] and polls == 10, "X5 diagnostic Q did not release sync")
    check(lamp(v, 10, expected_limit=film_limit)["ticks"] == 10, "body did not observe release")

    expected = bytes(u.mem_read(TRACE_RAM, 96))
    check(expected[16] == 9 and expected[19] & 24 == 24, "X5 trace cause or PB7")
    check(expected[32:40:2] == bytes.fromhex("d3084200"), "camera bytes missing")
    verify_trace_snapshot(u, link, expected)
    print("PASS: actual X5 ARM capture, five wire pages, body native ACK and raw camera bytes")

def verify_trace_snapshot(u, link, expected):
    put(u, A + 16, 0x840, 4)
    put(u, B + 16, 0, 4)
    start = len(link.transactions)
    for _ in range(40):
        status_poll(u, link)
    frames = [part for part in link.transactions[start:]
              if part[0][:1] == b"\xe8" and 0xD0 <= part[0][1] <= 0xD4]
    # A snapshot frozen before the test may still have pages in flight.
    first_page = next(
        (i for i, (packet, _, _) in enumerate(frames) if packet[1:2] == b"\xd0"),
        len(frames),
    )
    frames = frames[first_page:]
    check(len(frames) >= 5, "X5 diagnostic transport did not send all pages")
    snapshot = bytearray()
    generation = frames[0][0][2]
    for index, (packet, ack, bits) in enumerate(frames[:5]):
        check(
            len(packet) == 25 and packet[1:3] == bytes([0xD0 + index, generation])
            and (1 + sum(packet[:-1])) & 255 == packet[-1]
            and ack == (0xE8,) and bits == 8,
            "diagnostic page checksum, order or native ACK",
        )
        snapshot.extend(packet[3:-1])
    check(snapshot[:len(expected)] == expected, "X5 diagnostic snapshot changed in transit")
    check_trace_published(link, expected, generation)

def check_trace_published(link, expected, generation):
    v = link.lamp
    front, published_generation, present = v.mem_read(0x2001FE80 + 122, 3)
    check(
        front <= 1 and present == 1 and published_generation == generation,
        "body failed to publish the expected X5 generation",
    )
    bank = (0x2001FB80, 0x2001FE80)[front]
    published = bytes(v.mem_read(bank, 96))
    if len(expected) > 96:
        published += bytes(v.mem_read(0x2001FDB0 + 8 * front, 8))
    check(published == expected, "body published incorrect X5 trace data")

def test_trace_retry(body, shoe):
    from godox_x5n_trace import TRACE_RAM

    for mask_replies, corrupt_first_pass in ((False, False), (True, False), (False, True)):
        u, link = make_pair(body, shoe)
        put(u, A + 16, 0x840, 4)
        put(u, B + 16, 0, 4)
        put(u, TRACE_RAM, 0x1234, 2)
        put(u, TRACE_RAM + 92, 0x95A3C407, 4)
        expected = bytes(u.mem_read(TRACE_RAM, 96))
        hidden_bits = 0
        dropped = False

        def mask_e8_reply(cpu, access, addr, size, val, ctx):
            nonlocal hidden_bits
            if link.flag and link.frame[0:1] == b"\xe8":
                put(cpu, addr, word(cpu, addr, 4) | 32, 4)
                hidden_bits += 1

        def corrupt_page_checksum(frame):
            nonlocal dropped
            if dropped or len(frame) != 25 or frame[:2] != b"\xe8\xd2":
                return False
            dropped = True
            return True

        if mask_replies:
            u.hook_add(UC_HOOK_MEM_READ, mask_e8_reply, begin=B + 16, end=B + 16)
        if corrupt_first_pass:
            link.flip_bit = corrupt_page_checksum

        start = len(link.transactions)
        for _ in range(36):
            status_poll(u, link)
        frames = [part for part in link.transactions[start:] if part[0][:1] == b"\xe8"]
        pages_expected = 10 if mask_replies or corrupt_first_pass else 5
        check(
            len(frames) == pages_expected,
            f"unbounded or incomplete X5 retry: {len(frames)} pages, expected "
            f"{pages_expected}, mask replies={mask_replies}, corrupt page={corrupt_first_pass}",
        )
        if mask_replies:
            check(hidden_bits == 8 * pages_expected, "fixture did not mask all E8 ACK bits")
            check(all(ack == (0xE8,) for _, ack, _ in frames), "body did not ACK valid frames")
        if corrupt_first_pass:
            check(dropped and frames[2][1] == (), "fixture did not drop a committed page")

        generation = frames[0][0][2]
        for start in range(0, pages_expected, 5):
            burst = frames[start : start + 5]
            payload = bytearray()
            for index, (packet, _, bits) in enumerate(burst):
                check(
                    len(packet) == 25 and bits == 8
                    and packet[1:3] == bytes([0xD0 + index, generation])
                    and (1 + sum(packet[:-1])) & 255 == packet[-1],
                    "retry did not send one clean full generation",
                )
                payload.extend(packet[3:-1])
            check(payload[:96] == expected, "retry changed frozen snapshot data")
            check(not any(payload[96:]), "retry wrote into the padding")
            generation = (generation + 1) & 255
        check_trace_published(link, expected, (generation - 1) & 255)

    print("PASS: clean E8 needs one pass, all ACKs hidden or one CRC failure needs two")

def test_late_stop(body, shoe, film_limit, *, stable=False, latch=False, long_stop=False, active_polls=5000):
    from godox_x5n_trace import TRACE_RAM

    # Virtual 2 probes/us for legacy, 4 probes/us for the faster stress model.
    # A count-to-time mapping here is only the explicit test clock.
    probes = 4 if active_polls == 20_000 else 2
    wire_end = active_polls // probes
    check(wire_end > film_limit, "X5 poll window shorter than the reference pulse")

    # Emulate TIM17 CNT at 1 MHz, independent of the active PB7 poll counter.
    timer = 0x40014800
    counter = timer + 0x24
    timer_status = timer + 0x10
    timer_event = timer + 0x14
    pending = 0x40010414

    def run_case(
        stop_at, x_end, state, release_at, *, finish_at=None,
        latched=False, latched_during_pulse=False, clock=48_000_000,
    ):
        u, link = make_pair(body, shoe)
        v = link.lamp
        check_native_menu(v, [True], onboard_setting=BODY_SETTING)
        prepare_exposure(v, 0, 495)
        status_poll(u, link)
        direct_route(u)
        put(u, R + 0x2E0, clock, 4)
        if latch:
            put(u, 0x40021018, word(u, 0x40021018, 4) | 1, 4)
        put(u, 0x4001040C, word(u, 0x4001040C) | 64, 4)
        put(u, B + 16, 0, 4)
        put(u, pending, 1 << 11, 4)
        elapsed = 0
        iterations = 0
        edges = []
        update_sources_at_ug = []
        update_sources_at_start = []
        urs_selected = False
        software_update_pending = False

        def timer_ticks(cpu):
            origin = word(cpu, TRACE_RAM + 124, 4) if long_stop else 0
            return (elapsed - origin) // 32 if origin else elapsed

        def load_counter(cpu, access, addr, size, val, ctx):
            put(cpu, addr, timer_ticks(cpu) & 0xFFFF, 4)

        def camera_pins(cpu, access, addr, size, val, ctx):
            nonlocal elapsed, iterations
            if cpu.reg_read(UC_ARM_REG_PC) == SHOE_POLL_GPIO:
                iterations += 1
                elapsed = iterations // probes
                if latched_during_pulse and elapsed >= 100:
                    put(cpu, pending, 64, 4)
            q_high = stop_at is None or elapsed < stop_at
            x_high = x_end is not None and elapsed >= x_end
            put(cpu, addr, (int(q_high) << 6) | (int(x_high) << 11), 4)

        def record_output(cpu, access, addr, size, val, ctx):
            if addr in (B + 24, B + 40) and val & 128:
                edges.append((addr == B + 24, elapsed))

        def timer_write(cpu, access, addr, size, val, ctx):
            nonlocal urs_selected, software_update_pending
            if addr == timer:
                urs_selected = bool(val & 4)
                if val & 1:
                    update_sources_at_start.append(urs_selected)
            if addr == timer_event and val & 1:
                update_sources_at_ug.append(urs_selected)
                software_update_pending = not urs_selected

        def timer_read_status(cpu, access, addr, size, val, ctx):
            # The software-generated update can arrive after the startup SR clear.
            put(cpu, addr, int(software_update_pending or timer_ticks(cpu) >= 65536), 4)

        if stable:
            u.hook_add(UC_HOOK_MEM_WRITE, timer_write, begin=timer, end=timer_event)
            u.hook_add(
                UC_HOOK_MEM_READ, timer_read_status, begin=timer_status, end=timer_status
            )

        u.hook_add(UC_HOOK_MEM_READ, load_counter, begin=counter, end=counter)
        camera_hook = u.hook_add(UC_HOOK_MEM_READ, camera_pins, begin=A + 16, end=A + 16)
        u.hook_add(UC_HOOK_MEM_WRITE, record_output, begin=B + 24, end=B + 40)
        run(u, X + 0xF10)
        trace = bytes(u.mem_read(TRACE_RAM, 96))
        if release_at is None:
            check(not edges, "pre-existing PA6 low caused a PB7 output pulse")
        else:
            check(edges == [(False, 0), (True, release_at)], "X5 live PB7 pulse changed")
            check(
                lamp(v, release_at, expected_limit=film_limit)["ticks"]
                == min(release_at, film_limit),
                "late sampling altered the body gate limit",
            )
        if finish_at is not None:
            check(trace[18] >> 4 == 1, "post-flash PA6 sampling was not armed")
            switched = long_stop and finish_at > 20_000 and state != 7
            if switched:
                elapsed = 20_000
                put(u, pending, 0, 4)
                run(u, X + 0x5768, X + 0x576E)
                check(word(u, TRACE_RAM + 124, 4) == elapsed, "TIM17 slow-clock origin")
                check(word(u, timer + 40, 4) == (clock // 1_000_000) * 32 - 1,
                      "TIM17 slow-clock prescaler")
                check(word(u, TRACE_RAM + 18, 1) >> 4 == 1, "PA6 window ended at rate change")
            put(u, pending, 64 if latched or latched_during_pulse else 0, 4)
            if state == 6:
                elapsed = finish_at - 1
                run(u, X + 0x5768, X + 0x576E)
                check(word(u, TRACE_RAM + 18, 1) >> 4 == 1, "PA6 window ended early")
            elapsed = finish_at
            run(u, X + 0x5768, X + 0x576E)
            trace = bytes(u.mem_read(TRACE_RAM, 96))
            check(
                edges == [(False, 0), (True, release_at)],
                "post-flash sampler wrote PB7",
            )

        q_us, assert_us, release_sample, release_us, observed_us = unpack_from("<5H", trace, 20)
        check(trace[19] & 128 and trace[18] >> 4 == state, "wrong X5 PA6 timing state")
        expected_q = (
            (finish_at if finish_at is not None else stop_at)
            if state in (2, 3, 4, 5, 9, 10)
            else 0xFFFF
        )
        check(q_us == expected_q & 0xFFFF, f"wrong X-to-Q time: {q_us} expected {expected_q}")
        if release_at is not None and state != 8:
            check(
                assert_us == 0 and release_us == release_at,
                f"wrong X-to-PB7 time: {assert_us}/{release_us}, expected 0/{release_at}",
            )
        if stable and state == 7:
            check(release_sample >> 12 == 3, "true TIM17 overflow was not diagnosed")
            check(observed_us == release_at, "overflow replaced the valid observation time")
        elif finish_at is not None:
            check(observed_us == finish_at & 0xFFFF, "wrong post-flash observation deadline")
            if long_stop:
                extension = bytes(u.mem_read(TRACE_RAM + 96, 8))
                check(extension[:2] == b"\xaa\x01", "missing long STOP extension tag")
                check(int.from_bytes(extension[2:5], "little")
                      == (0xFFFFFF if state == 6 else expected_q), "wrong extended STOP time")
                check(int.from_bytes(extension[5:8], "little") == finish_at,
                      "wrong extended observation deadline")
                if switched and state in (6, 10):
                    verify_trace_snapshot(u, link, trace + extension)
        if stable:
            expected_urs = [] if state == 8 else [True] * (2 if finish_at and switched else 1)
            check(
                update_sources_at_ug == update_sources_at_start == expected_urs,
                "TIM17 startup UG could create a delayed false overflow",
            )
            check(word(u, timer, 4) == 0, "TIM17 kept running after its final observation")
        u.hook_del(camera_hook)
        return u, link, trace

    run_case(120, None, 2, 120)
    run_case(600, None, 2, 600)
    run_case(400, 400, 3, 400)  # Q and X release first observed in the same read.
    run_case(0, None, 0, None)  # Q was low before the active branch.
    run_case(120, None, 2, 120, clock=24_000_000)
    run_case(120, None, 8, 120, clock=6_000_000)
    run_case(None, 8_000, 6, wire_end, finish_at=2_000_000 if long_stop else 20_000)
    if long_stop:
        run_case(462, None, 2, 462)
        if active_polls == 20_000:
            for edge in (1001, 2800, 3499, 3500, 3501, 4272, wire_end - 1):
                run_case(edge, None, 2, edge)
        run_case(None, 8_000, 10, wire_end, finish_at=1_500_000, latched=True)
        run_case(1_500_000, 8_000, 5, wire_end, finish_at=1_500_000)
    if not latch:
        run_case(None, 8_000, 6, wire_end, finish_at=20_000, latched_during_pulse=True)
    run_case(850, 400, 5, 400, finish_at=870)
    run_case(None, None, 9, wire_end, finish_at=wire_end + 510, latched=True)
    run_case(None, 400, 10, 400, finish_at=870, latched=True)
    if stable:
        run_case(wire_end + 1500, None, 7, wire_end, finish_at=68_000)
    u, link, trace = run_case(wire_end + 500, None, 4, wire_end, finish_at=wire_end + 520)

    check(trace[16] == 13, "late Q retroactively changed X5 release cause")
    put(u, A + 16, 0, 4)
    start = len(link.transactions)
    status_poll(u, link)
    check(
        not any(frame[0][:1] == b"\xe8" for frame in link.transactions[start:]),
        "X5 diagnostic transport sent while X was active",
    )
    verify_trace_snapshot(u, link, trace)
    print("PASS: X-to-Q timing before and after PB7 release, unchanged body gate and no-Q deadline")
    if stable:
        print("PASS: startup UG does not set UIF, real TIM17 overflow reports reason 3")

def test_latched_stop(body, shoe, stock_shoe, film_limit, *, long_stop=False, active_latch=False, active_polls=5000):
    from godox_x5n_trace import TRACE_RAM

    # Virtual 2 probes/us for legacy, 4 probes/us for the faster stress model.
    # A count-to-time mapping here is only the explicit test clock.
    probes = 4 if active_polls == 20_000 else 2
    wire_end = active_polls // probes
    check(wire_end > film_limit, "X5 poll window shorter than the reference pulse")

    exti = 0x40010400
    route = 0x4001000C
    rising, falling, software, pending = exti + 8, exti + 12, exti + 16, exti + 20
    q_pin, x_pin, other_pin = 1 << 6, 1 << 11, 1 << 15
    cnt = 0x40014824

    def capture(*, shared=False, stale=False, wrong_route=False, borrowed=False,
                detach=False, during=False, remapped=False, software_edge=False):
        u, link = make_pair(body, shoe)
        v = link.lamp
        check_native_menu(v, [True], onboard_setting=BODY_SETTING)
        prepare_exposure(v, 0, 495)
        status_poll(u, link)
        direct_route(u)
        put(u, R + 0x2E0, 48_000_000, 4)
        put(u, 0x40021018, word(u, 0x40021018, 4) | 1, 4)
        initial_falling = other_pin | (q_pin if borrowed or wrong_route else 0)
        put(u, B + 16, 4, 4)
        put(u, rising, other_pin, 4)
        put(u, falling, initial_falling, 4)
        put(u, route, int(wrong_route) << 8, 4)
        exti_pending = x_pin | (q_pin if stale else 0)
        w1c_writes = []
        port_writes = []
        elapsed = 0
        polls = 0
        during_edge_latched = False

        def gpio_sample(cpu, access, addr, size, val, ctx):
            nonlocal elapsed, polls, exti_pending, during_edge_latched
            if cpu.reg_read(UC_ARM_REG_PC) == SHOE_POLL_GPIO:
                polls += 1
                elapsed = polls // probes
                if during and elapsed == 100 and not during_edge_latched:
                    during_edge_latched = True
                    if word(cpu, falling, 4) & q_pin:
                        exti_pending |= q_pin
            # Preserve a GPIOA bit unrelated to Q and X in the raw snapshots.
            put(cpu, addr, q_pin | (x_pin if shared and elapsed > wire_end else 0) | 2, 4)

        def pending_read(cpu, access, addr, size, val, ctx):
            put(cpu, addr, exti_pending, 4)

        def pending_write(cpu, access, addr, size, val, ctx):
            nonlocal exti_pending
            w1c_writes.append(val)
            exti_pending &= ~val

        def port_write(cpu, access, addr, size, val, ctx):
            port_writes.append((addr, val))

        def load_counter(cpu, *_):
            origin = word(cpu, TRACE_RAM + 124, 4) if long_stop else 0
            value = (elapsed - origin) // 32 if origin else elapsed
            put(cpu, cnt, value & 0xFFFF, 4)

        u.hook_add(UC_HOOK_MEM_READ, load_counter, begin=cnt, end=cnt)
        gpio_hook = u.hook_add(UC_HOOK_MEM_READ, gpio_sample, begin=A + 16, end=A + 16)
        u.hook_add(UC_HOOK_MEM_READ, pending_read, begin=pending, end=pending)
        u.hook_add(UC_HOOK_MEM_WRITE, pending_write, begin=pending, end=pending)
        run(u, X + 0xF10)
        trace = bytes(u.mem_read(TRACE_RAM, 96))
        if during:
            # BB15 Clean releases PB7 as soon as the active loop sees PR6.
            # Earlier versions recorded it only on exit from the full wait.
            expected = 100 if active_latch else wire_end
            check(trace[18] == 0x9C, "sub-poll PA6 edge was not recorded")
            check(
                unpack_from("<H", trace, 20)[0] == expected
                and link.pb7 == [0, 1] and polls == expected * probes,
                "latched edge released PB7 at the wrong sample",
            )
            check(
                not exti_pending & q_pin and q_pin in w1c_writes,
                "native W1C missed a previously captured PA6 pending bit",
            )
            check(word(u, falling, 4) == initial_falling, "native X exit left FTSR changed")
            return
        check(trace[18] >> 4 == 1, "late PA6 latch fixture did not arm timing")
        armed = not stale and not wrong_route
        check(bool(trace[18] & 4) == armed, "unexpected temporary PA6 latch ownership")
        check(
            word(u, falling, 4) == (initial_falling | (q_pin if armed else 0)),
            "latch modified unrelated falling triggers or claimed an invalid PA6 input",
        )
        check(word(u, rising, 4) == other_pin, "latch modified rising triggers")
        check(not word(u, exti, 4) & q_pin, "diagnostic unmasked the PA6 IRQ")
        check(link.pb7 == [0, 1], "latch modified the active PB7 route")
        check(
            unpack_from("<H", trace, 26)[0] == wire_end
            and lamp(v, wire_end, expected_limit=film_limit)["ticks"] == film_limit,
            "diagnostic increased the lamp limit or changed PB7 duration",
        )

        w1c_writes.clear()
        u.hook_add(UC_HOOK_MEM_WRITE, port_write, begin=A, end=B + 0x28)
        elapsed = wire_end + 500
        run(u, X + 0x5768, X + 0x576E)
        # A short falling/rising pulse occurs between TIM14 samples. Only the
        # trigger/latch models its presence: the next GPIO read is still high.
        if not stale and word(u, falling, 4) & q_pin:
            exti_pending |= q_pin
        exti_pending |= other_pin
        elapsed = wire_end + 565
        if detach:
            put(u, B + 16, 1 << 8, 4)
        if remapped:
            put(u, route, 1 << 8, 4)
        if software_edge:
            put(u, software, q_pin, 4)
        if shared:
            run(u, X + 0xF10)
        else:
            run(u, X + 0x5768, X + 0x576E)
        if stale or wrong_route or software_edge:
            check(word(u, TRACE_RAM + 18, 1) >> 4 == 1, "stale or non-PA6 latch false STOP")
            elapsed = 20_000
            run(u, X + 0x5768, X + 0x576E)
            if long_stop:
                check(word(u, TRACE_RAM + 18, 1) >> 4 == 1, "late detector stopped at 20 ms")
                elapsed = 2_000_000
                run(u, X + 0x5768, X + 0x576E)
        trace = bytes(u.mem_read(TRACE_RAM, 96))
        timing, = unpack_from("<H", trace, 20)
        release_sample, = unpack_from("<H", trace, 24)
        state = (
            7 if detach or remapped else 6 if stale or wrong_route or software_edge
            else 10 if shared else 9
        )
        check(trace[18] >> 4 == state, "wrong PA6 latch-only outcome")
        check(timing == (wire_end + 565 if state in (9, 10) else 0xFFFF), "wrong PA6 latch upper bound")
        check(bool(trace[18] & 8) == shared, "wrong shared IRQ latch marker")
        if state in (9, 10):
            terminal_pins, = unpack_from("<H", trace, 10)
            check(
                release_sample & (1 << 10)
                and terminal_pins == (q_pin | 2 | (x_pin if shared else 0)),
                f"raw GPIOA at the latched sample was not preserved: "
                f"release={release_sample:#06x}, pins={terminal_pins:#06x}",
            )
        if detach or remapped:
            check(release_sample >> 12 == (4 if detach else 8), "missing invalidation reason")
        if shared:
            check(not exti_pending & q_pin and q_pin in w1c_writes, "native W1C did not run")
        elif not borrowed and state == 9:
            check(w1c_writes == [q_pin], "TIM14 did not clear only the diagnostic PA6 latch")
            check(exti_pending == other_pin, "diagnostic cleared another EXTI line")
        elif borrowed or stale or wrong_route or detach or remapped or software_edge:
            check(not w1c_writes, "diagnostic cleared a pending bit it did not own")
        expected_falling = initial_falling | (q_pin if remapped else 0)
        check(word(u, falling, 4) == expected_falling, "PA6 trigger was not restored")
        check(not port_writes and link.pb7 == [0, 1], "post-flash latch drove a GPIO")
        check(
            unpack_from("<H", trace, 6)[0] == unpack_from("<H", trace, 12)[0] == (q_pin | 2),
            "raw GPIOA endpoints were not preserved through the diagnostic capture",
        )
        check(
            unpack_from("<H", trace, 8)[0] == unpack_from("<H", trace, 14)[0] == 4,
            "raw GPIOB endpoints were not preserved through the diagnostic capture",
        )
        u.hook_del(gpio_hook)
        return u, link, trace

    u, link, trace = capture()
    verify_trace_snapshot(u, link, trace)
    capture(shared=True)
    capture(stale=True)
    capture(wrong_route=True)
    capture(borrowed=True)
    capture(detach=True)
    capture(during=True)
    capture(remapped=True)
    capture(software_edge=True)

    def native_quench(image):
        u, link = make_pair(body, image)
        check(not status_poll(u, link)[2] & 128, "Film TTL unexpectedly enabled")
        direct_route(u)
        exti_pending = q_pin
        exti_writes = []
        prepare_calls = []

        def read_pending(cpu, access, addr, size, val, ctx):
            put(cpu, addr, exti_pending, 4)

        def capture_exti(cpu, access, addr, size, val, ctx):
            nonlocal exti_pending
            exti_writes.append((addr, val))
            if addr == pending:
                exti_pending &= ~val

        u.hook_add(UC_HOOK_MEM_READ, read_pending, begin=pending, end=pending)
        u.hook_add(UC_HOOK_MEM_WRITE, capture_exti, begin=exti, end=pending)
        u.hook_add(
            UC_HOOK_CODE, lambda *_: prepare_calls.append(True),
            begin=X + 0x0D70, end=X + 0x0D70,
        )
        run(u, X + 0xF10)
        check(len(prepare_calls) == 1 and not exti_pending, "native PA6 IRQ did not return")
        return exti_writes

    check(native_quench(shoe) == native_quench(stock_shoe), "Film-off PA6 changed native EXTI")
    print("PASS: ARM EXTI6 latch sampling, native IRQ clear and GPIO-neutral restoration")

USB_TEST_BASE = 0x50000000

def usb_test_setup(cpu, body, kind, request, value, *, index=0, length=0):
    from godox_it32_telemetry_build import USB_VECTOR

    usb = USB_TEST_BASE
    entry = unpack_from("<I", body, USB_VECTOR)[0] & ~1
    # The packet already passed through the DWC2 RX FIFO. Deliver the
    # setup-done interrupt to the on-image USB endpoint handler.
    cpu.mem_write(0x2001FE00 + 36, pack("<BBHHH", kind, request, value, index, length))
    for offset, register in (
        (0x014, 1 << 19), (0x018, (1 << 19) | (1 << 12)),
        (0x818, 1 << 16), (0x81C, 1 << 16), (0xB08, 8), (0x900, 0),
    ):
        put(cpu, usb + offset, register, 4)
    run(cpu, entry)
    return not bool(word(cpu, usb + 0x900, 4) & (1 << 21))

def test_dock_screen(body, shoe, *, peer_revision=FTTL_CAMERA_DETECT_REVISION):
    """Use the actual EP0 handler and D1 assembler. No host mock of the ARM code."""
    from hashlib import shake_256

    u, link = make_pair(body, shoe)
    v = link.lamp
    v.mem_map(USB_TEST_BASE, 0x2000)
    response = bytearray()
    fifo = USB_TEST_BASE + 0x1000
    v.hook_add(UC_HOOK_MEM_WRITE,
               lambda cpu, a, addr, size, value, ctx: response.extend(pack("<I", value)),
               begin=fifo, end=fifo)

    def read(sel, *, allowed=True, index=0, length=64, kind=0xC0):
        response.clear()
        ok = usb_test_setup(v, body, kind, 0x51, sel, index=index, length=length)
        check(ok == allowed and (ok or not response), f"unexpected USB data for {sel:#x}")
        return bytes(response)

    def status(valid):
        data = unpack("<IHHHHIII16s16s", read(0x110))
        check(data[:6] == (0x314B4344, 1, 56, 320, 172, valid), "bad dock status")
        return data[6:]

    check(usb_test_setup(v, body, 0, 9, 1), "USB did not configure for dock test")
    check(status(0)[0:2] == (0, 0), "stale shutter at boot")
    read(0x8000, allowed=False)
    check_native_menu(v, [True], onboard_setting=BODY_SETTING)
    prepare_exposure(v, 0, 495)
    put(v, R + 0xB44, 1)
    for wifi in (0, 4, 1, 0, 4):
        put(v, R + 0x828, wifi)
        d1 = status_poll(u, link)
        now = status(0)[2]
        check(now[:7] == bytes((1, 0, wifi, 2, 1, peer_revision, 1)), f"dock fields {now.hex()}")
        check(now[12:14] == bytes(d1[2:4]) and bool(now[12] & 128) == (wifi == 0),
              "D1 observation disagrees with transmitted payload")
    put(v, 0x40013C14, 0x8000, 4)
    put(v, 0x40020410, 0, 4)
    run(v, L + 0xA86C, L + 0xA870)
    put(v, R + 0x828, 0)
    put(v, R + 0xB70, 1)
    put(v, 0x40020410, 0x8000, 4)
    irq, gates, live, last = status(0)
    check((irq, gates, live[2], live[7], live[14]) == (1, 0, 0, 1, 1) and
          last[:14] == now[:14] and last[14] == 0, "PB15 inputs did not stay latched")

    base = R + 0x1F94
    framebuffer = shake_256(b"iT32 DockScreen").digest(320 * 172 * 2)
    v.mem_write(base, framebuffer)
    v.mem_write(R + 0x1F28, pack("<4I", base, 0, base, 320 * 172))
    v.mem_write(R + 0x1F44, pack("<6I", (172 << 16) | 320, 0, 0, R + 0x1F28, 2, 0x08036C89))
    status(1)
    tiles = len(framebuffer) // 64
    check(b"".join(read(0x8000 + tile) for tile in range(tiles)) == framebuffer,
          "USB screen differs from RGB565 framebuffer")
    check(v.mem_read(base, len(framebuffer)) == framebuffer, "capture changed pixels")
    for selector in (0x8000 + tiles, 0xFFFF):
        read(selector, allowed=False)
    for variant in (dict(index=1), dict(length=63), dict(length=65), dict(kind=0x40)):
        read(0x8000, allowed=False, **variant)
    for addr in (0x1F28, 0x1F2C, 0x1F30, 0x1F34, 0x1F44, 0x1F50, 0x1F54, 0x1F58):
        original = word(v, R + addr, 4)
        put(v, R + addr, original ^ 2, 4)
        status(0)
        read(0x8000, allowed=False)
        put(v, R + addr, original, 4)
    print("PASS: actual D1, PB15 live/latched inputs, 1720 USB LCD tiles and screen bounds")

def test_fttl_normal_sync(body, shoe, *, peer_revision=FTTL_CAMERA_DETECT_REVISION):
    """Exercise FTTL selection, actual H tile, profile updates and mounted STOP."""
    from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R8, UC_ARM_REG_SP
    from godox_it32_fttl_ui import (
        FILM_MODE, NATIVE_MODE, QUICK_MODE_TILE, QUICK_OBJECTS, SYNC_SELECTOR, SYNC_SITES,
        WIRELESS_MODE, _mode_fixture,
    )

    u, link = make_pair(body, shoe)
    v = link.lamp
    put(v, R + 0x9F2, 0)
    styles = []
    sync_label = R + 0x14400

    def observe_style(cpu, addr, size, context):
        if cpu.reg_read(UC_ARM_REG_R2) == sync_label:
            styles.append(word(cpu, cpu.reg_read(UC_ARM_REG_SP) + 16, 4))

    v.hook_add(UC_HOOK_CODE, observe_style, begin=0x08015F50, end=0x08015F50)
    click, labels, _, mode_label, main_label = _mode_fixture(v)
    tile = word(v, QUICK_OBJECTS + QUICK_MODE_TILE, 4)
    put(v, QUICK_OBJECTS + 0x94, tile + 0x40, 4)
    put(v, QUICK_OBJECTS + 0x9C, sync_label, 4)

    def state():
        return tuple(word(v, addr, 1) for addr in (NATIVE_MODE, SYNC_SELECTOR, FILM_MODE))

    # This is the fault state actually read on the square lamp. Injecting H
    # after selection must still inhibit D1. Never bypass the IRQ interlock.
    put(v, FILM_MODE, 1)
    put(v, NATIVE_MODE, 0x10)
    put(v, SYNC_SELECTOR, 1)
    check(not status_poll(u, link)[2] & 128, "unexpected D1 with active HSS")
    put(v, FILM_MODE, 0)
    put(v, NATIVE_MODE, 0x12)
    click()
    check(state() == (0, 0, 1) and styles == [0], f"stale H on FTTL entry {state()}, {styles}")
    check(labels.get(mode_label) == labels.get(main_label) == b"FTTL", "FTTL caption lost")
    put(v, QUICK_OBJECTS + 0x94, tile, 4)
    for _ in range(3):
        click()
        check(state() == (0, 0, 1) and styles[-1] == 0, "H button re-enabled on FTTL")
    check(len(styles) == 4, "sync style did not follow quick tile")
    check(status_poll(u, link)[2] == 0x80 and word(u, SHOE_STATUS, 1) == 0x80,
          "mounted D1 did not enter FTTL")
    prepare_exposure(v, 0, 495)
    check(sync_edge(u, link, 10, None, True, True, sample_pc=SHOE_POLL_GPIO) == [(0, 0), (1, 10)],
          "mounted sync after H suppression")
    check(lamp(v, 10, expected_limit=3500 if peer_revision in (0x18,0x19) else FILM_LIMIT_1MS_US)["ticks"] == 10,
          "mounted STOP after H suppression")
    put(v, QUICK_OBJECTS + 0x94, tile + 0x40, 4)
    click()
    check(state() == (0, 0, 0), "could not return to ordinary TTL")
    put(v, QUICK_OBJECTS + 0x94, tile, 4)
    click()
    check(state() == (0x10, 1, 0) and styles[-1] == 1, "ordinary TTL lost H button")
    click()
    check(state() == (0, 0, 0), "ordinary TTL cannot leave H")

    # Replay the five native setting writers under each relevant profile.
    # Reference values are for the native register immediately after its AND.
    # A fresh CPU keeps the four-byte stop boundaries separate from cached
    # basic blocks previously compiled for the whole quick-panel callback.
    v = board(L, body)
    reg_id = {"r0": UC_ARM_REG_R0, "r1": UC_ARM_REG_R1, "r8": UC_ARM_REG_R8}
    cur = peer_revision
    for film, native, wireless, brand, peer, rev, suppress in (
        (1, 0, 0, 2, 1, cur, True), (1, 0, 4, 2, 1, cur, True),
        (0, 0, 0, 2, 1, cur, False), (1, 1, 0, 2, 1, cur, False),
        (1, 2, 0, 2, 1, cur, False), (1, 0, 3, 2, 1, cur, False),
        (1, 0, 0, 1, 1, cur, False), (1, 0, 0, 2, 0, cur, False),
        (1, 0, 4, 2, 1, cur - 1, False), (0, 0, 4, 2, 1, cur, False),
    ):
        for address, value in ((FILM_MODE, film), (NATIVE_MODE, native), (WIRELESS_MODE, wireless),
                               (R + 0xBC, brand), (BODY_CAPABILITY, peer), (BODY_SHOE_REVISION, rev)):
            put(v, address, value)
        for offset, _, reg in SYNC_SITES:
            put(v, SYNC_SELECTOR, 1)
            v.reg_write(UC_ARM_REG_R2, SYNC_SELECTOR - 14)
            v.reg_write(UC_ARM_REG_R3, NATIVE_MODE)
            if reg:
                v.reg_write(reg_id[reg], native | 0x80)
            sp = v.reg_read(UC_ARM_REG_SP)
            run(v, L + offset, L + offset + 4)
            check(word(v, SYNC_SELECTOR, 1) == int(not suppress), f"sync mirror at {offset:#x}")
            if reg:
                expected = native | 0x80 | (0 if suppress else 0x10)
                check(v.reg_read(reg_id[reg]) == expected, f"sync writer at {offset:#x}")
            else:
                check(v.reg_read(UC_ARM_REG_R0) == int(not suppress), "stale selector replay")
            check(v.reg_read(UC_ARM_REG_SP) == sp and v.reg_read(UC_ARM_REG_R3) == NATIVE_MODE,
                  "sync hook damaged stack or pointer")
    print("PASS: FTTL H button and style, 50 sync writer cases, native HSS restore, D1 and STOP")

def test_upgrade_handshake(body, shoe, probe_revision, *, boot_rx_fast=False):
    u, link = make_pair(body, shoe)
    v = link.lamp
    usb = USB_TEST_BASE
    usb_fifo = usb + 0x1000
    upgrade_selector = 0x108
    boot_phase = R + 0xA03
    body_brand = R + 0xBC
    loader_ready = R + 0xA4C
    usb_frame = bytearray()

    v.mem_map(usb, 0x2000)
    v.hook_add(
        UC_HOOK_MEM_WRITE,
        lambda cpu, access, address, size, value, ctx: usb_frame.extend(pack("<I", value)),
        begin=usb_fifo, end=usb_fifo,
    )

    def usb_read(selector, size):
        usb_frame.clear()
        check(usb_test_setup(v, body, 0xC0, 0x51, selector, length=64),
              f"USB upgrade diagnostic selector {selector:#x} stalled")
        check(len(usb_frame) == size, f"wrong selector {selector:#x} response size")
        return bytes(usb_frame)

    def observe():
        raw = usb_read(upgrade_selector, 36)
        header = unpack_from("<IHH", raw)
        check(header == (0x48533558, 1, 36), "unexpected X5 upgrade trace ABI")
        return unpack_from("<5I8B", raw, 8)

    def send(opcode, payload, checksum_ok=True):
        # Use the actual X5 magnetic sender. Corrupt only the final bit on the
        # simulated link after the native sender constructed a valid frame.
        link.flip_bit = lambda frame: not checksum_ok and len(frame) == 3
        u.reg_write(UC_ARM_REG_R0, opcode)
        u.reg_write(UC_ARM_REG_R1, payload)
        result = run(u, X + 0x512C)
        _, ack, bits = link.transactions[-1]
        check(bits == 8, "native X5 sender did not read a byte response")
        return result, ack

    check(usb_test_setup(v, body, 0, 9, 1), "USB configuration for upgrade trace")
    if probe_revision in (0x16,0x18):
        check(not usb_test_setup(v, body, 0xC0, 0x51, 0x100, length=64),
              "photo exposed extended upgrade trace")
    else:
        check(usb_read(0x100, 56)[51] & 0x20, "USB upgrade trace capability missing")
    check(observe() == (1, 0, 0, 0, 0, 0xBB, 1, probe_revision, 0, 0, 0, 0, 0),
          "first BB echo or empty C4 record did not match initialization")

    for phase, a10, a11, expected in ((1, 0, 0, 0xBB), (2, 1, 0, 0xFF), (3, 0, 1, 0xFF)):
        put(v, boot_phase, phase)
        put(v, R + 0xA10, a10)
        put(v, R + 0xA11, a11)
        counts_before = observe()[:2]
        result, ack = send(0xBB, 8)
        check((result, ack) == (int(expected == 0xFF), (expected,)),
              "native version reply changed with the trace installed")
        record = observe()
        delta = tuple(value - initial for value, initial in zip(record[:2], counts_before))
        check(delta == (int(expected == 0xBB), int(expected == 0xFF)),
              "USB grouped the native BB and FF responses incorrectly")
        check(record[5:10] == (expected, phase, 8, a10, a11),
              "USB missed the native BB response or recorded the normalized revision")

    snapshot = observe()
    check(send(0xBB, 8, checksum_ok=False) == (1, ()), "bad BB checksum was acknowledged")
    check(send(0xBA, 0x20) == (0, (0xBA,)), "unrelated BA reply changed under upgrade trace")
    status_poll(u, link)
    check(observe() == snapshot, "bad BB checksum or unrelated command changed upgrade trace")

    for phase in (1, 2, 3):
        stamp = 500 + phase
        put(v, BODY_MILLIS, stamp, 4)
        put(v, boot_phase, phase)
        put(v, body_brand, 0)
        put(v, loader_ready, 0)
        check(send(0xC4, 2) == (0, (0xC4,)), "verified native C4 acknowledgement changed")
        check(word(v, loader_ready, 1) == (phase == 1), "native C4 gate changed")
        record = observe()
        check(record[2:5] == (phase, 1, stamp) and record[10:13] == (phase, 2, 0),
              "USB missed the valid C4 bytes or sampled the phase after dispatch")
        check(record[:2] == snapshot[:2] and record[5:10] == snapshot[5:10],
              "C4 changed the BB response history")

    if boot_rx_fast:
        put(v, R + 0xA07, 1)
        check(send(0xBB, 9) == (1, ()), "busy receiver acknowledged a BB frame")
        put(v, R + 0xA07, 0)
        magic, abi, length, busy, checksum = unpack_from("<IHHHH", usb_read(0x10A, 12))
        check((magic, abi, length) == (0x46523558, 1, 12), "unexpected boot RX fault ABI")
        check((busy, checksum) == (1, 1), "wrong counts for busy and bad-checksum BB frames")

        marker_shoe, marker_link = make_pair(body, shoe)
        marker_body = marker_link.lamp
        put(marker_body, BODY_MILLIS, 1000, 4)
        put(marker_body, BODY_PROBE_DEADLINE, 2000, 4)
        contact_revisions = (
            TRACE_WAKE_REVISION, TRACE_CONTACT_REVISION, TRACE_SPLIT_FTTL_REVISION,
            WIRELESS_FTTL_REVISION, FTTL_CAMERA_DETECT_REVISION, FTTL_SPLIT_MODE_REVISION,
        )
        run_marker = 0x80 if probe_revision in contact_revisions + (0x16,0x17,0x18,0x19) else 0xC0
        for phase, marker in ((1, 0), (2, 0), (3, run_marker)):
            put(marker_body, boot_phase, phase)
            actual = status_poll(marker_shoe, marker_link)[3] & 0xC0
            check(actual == marker, f"phase {phase} D0 diagnostic marker {actual:#04x}, expected {marker:#04x}")
        print("PASS: exact BB fault counters and D0 diagnostics deferred until operation")

    snapshot = observe()
    put(v, boot_phase, 1)
    put(v, loader_ready, 0)
    check(send(0xC4, 2, checksum_ok=False) == (1, ()), "bad C4 checksum was acknowledged")
    check(not word(v, loader_ready, 1) and observe() == snapshot,
          "invalid C4 changed loader readiness or the diagnostic record")
    print("PASS: native BB/FF SPI replies, validated C4 boot phases, and on-image USB readback")

def test_x5_loader_gate(body, *, automatic=False, cold_send=True):
    def boot_fixture(*, chord, pb_low_after=None, loader_brand=0):
        cpu = board(L, body)
        put(cpu, 0x40020010, 0 if chord else 0x300, 4)
        put(cpu, 0x40020810, (1 << 12) | (1 << 13), 4)
        put(cpu, 0x40021C10, 1, 4)
        put(cpu, 0x40020410, 0x8000, 4)
        put(cpu, R + 0xA03, 1)
        put(cpu, R + 0xBC, 1)
        events = {"delay": 0, "delay_us": 0, "pulse": 0, "gate": 0, "send": 0}

        def factory(c, address, size, context):
            kind = addresses[address]
            events[kind] += 1
            if kind in ("delay", "delay_us") and events[kind] == pb_low_after:
                put(c, 0x40020410, 0, 4)
            if kind == "delay" and loader_brand and events["gate"]:
                put(c, R + 0xA4C, 1)
                put(c, R + 0xBC, loader_brand)
            if kind == "gate":
                c.reg_write(UC_ARM_REG_R0, word(c, R + 0xA4C, 1))
            c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

        addresses = {
            0x08036BB8: "delay", 0x08036C28: "delay_us", 0x0803E6B0: "pulse",
            0x0801D728: "gate", 0x0803E714: "send",
        }
        for address in addresses:
            cpu.hook_add(UC_HOOK_CODE, factory, begin=address, end=address)
        return cpu, events

    cpu, events = boot_fixture(chord=False)
    cpu.reg_write(UC_ARM_REG_R1, 0x8000)
    run(cpu, L + 0x49B82, L + 0x49B8C)
    check(events["pulse"] == events["delay"] == 0, "ordinary high PB15 changed")

    cpu, events = boot_fixture(chord=False)
    cpu.reg_write(UC_ARM_REG_R1, 0)
    run(cpu, L + 0x49B82, L + 0x49B8C)
    check(events["pulse"] == 1, "ordinary factory low pulse missing")

    cpu, events = boot_fixture(chord=True)
    cpu.reg_write(UC_ARM_REG_R1, 0x8000)
    run(cpu, L + 0x49B82, L + 0x49B8C)
    check(events["pulse"] == 0, "recovery drove the factory pulse against high PB15")
    check(word(cpu, 0x40020800, 4) == 0, "weak test changed PC13 output mode")
    check(word(cpu, 0x4002080C, 4) == 0, "weak test did not restore PC13 pull")

    cpu, events = boot_fixture(chord=True)

    def floating_pc13(c, access, address, size, value, context):
        pull = (word(c, 0x4002080C, 4) >> 26) & 3
        put(c, address, (1 << 12) | (int(pull != 2) << 13), 4)

    cpu.hook_add(
        UC_HOOK_MEM_READ, floating_pc13, begin=0x40020810, end=0x40020810
    )
    cpu.reg_write(UC_ARM_REG_R1, 0x8000)
    run(cpu, L + 0x49B82, L + 0x49B8C)
    check(word(cpu, 0x2001FE58, 4) & (1 << 16), "floating weak pattern not detected")
    check(events["pulse"] == 0 and word(cpu, 0x40020800, 4) == 0, "strong output in weak path")
    check(word(cpu, 0x4002080C, 4) == 0, "weak test did not restore PC13 pull")

    for brand, allow in ((2, 1), (3, 0)):
        cpu, events = boot_fixture(chord=True, pb_low_after=3, loader_brand=brand)
        cpu.reg_write(UC_ARM_REG_R1, 0x8000)
        run(cpu, L + 0x49B82, L + 0x49B8C)
        check(events["delay"] == 3 and events["pulse"] == 1, "missed PB15-low window")
        run(cpu, L + 0x49C22, L + 0x49C2A)
        check(word(cpu, R + 0xA53, 1) == allow, "late genuine Nikon C4 qualification")
        put(cpu, R + 0xA03, 2)
        run(cpu, L + 0x49C96, L + 0x49C9A)
        check(events["send"] == 0, "recovery bypassed the factory image flag")
        put(cpu, R + 0xB6C, 0x7B)
        run(cpu, L + 0x49C96, L + 0x49C9A)
        check(events["send"] == (allow if cold_send else 0),
              "wrong native updater dispatch during initial startup")
    if automatic:
        cpu, events = boot_fixture(chord=False, pb_low_after=3)
        put(cpu, R + 0xBC, 2)
        cpu.reg_write(UC_ARM_REG_R1, 0x8000)
        run(cpu, L + 0x49B82, L + 0x49B8C)
        check(word(cpu, 0x2001FE58, 4) & (1 << 19), "identified Nikon auto recovery not armed")
        check(events["delay_us"] == 3 and events["pulse"] == 1, "short PB15 sample missed")
    print("PASS: stock wake guard, recovery PB15-low window and genuine Nikon C4 gating")

def test_extended_upgrade_window(body, probe_revision, *, cold_send=True):
    boot_phase, bb_inhibit = R + 0xA03, R + 0xA10
    switch_phase = L + 0x49C36
    loader_ready = R + 0xA4C
    sender_latch = R + 0xA53
    image_flag = R + 0xB6C
    boot_flags = R + 0x1FE58
    boot_wait_intervals = R + 0x1FE70
    spi_reply = 0x4000380C

    def exercise(arrivals, expected_delay, expected_replies, *, ready=False, brand=0):
        cpu = board(L, body)
        protect_code(cpu, L, len(body))
        cpu.mem_map(0x10000000, 0x10000)
        cpu.mem_map(0xE0001000, 4096)
        run(cpu, L + 0x188, L + 0x262)
        put(cpu, boot_phase, 1)
        put(cpu, R + 0xBC, brand)
        put(cpu, boot_flags, 9, 4)  # battery boot and SET released
        put(cpu, R + 0xA05, 0)     # begin at a magnetic packet boundary
        put(cpu, R + 0x9EC + 6, 1)  # normal receive path
        put(cpu, R + 0x1638, 0x40003800, 4)
        put(cpu, 0x40003808, 2, 4)
        cpu.reg_write(UC_ARM_REG_R11, 1)  # stock transition inhibits BB after the gate
        delays, gates, sends, pulses = [], [], [], []
        replies, gpio_writes = [], []
        pending = None

        def gate(c, address, size, context):
            gates.append(word(c, loader_ready, 1))
            if gates[-1] == 0:
                # Skip the native GPIO polling while nothing has replied.
                # On genuine readiness let its original fast path return 1.
                c.reg_write(UC_ARM_REG_R0, 0)
                c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

        def wait(c, address, size, context):
            nonlocal pending
            check(word(c, boot_phase, 1) == 1, "phase changed during extended loader wait")
            check(word(c, bb_inhibit, 1) == 0, "native BB inhibited during extended wait")
            delays.append(c.reg_read(UC_ARM_REG_R0))
            pending = arrivals.get(len(delays))
            if pending is not None:
                c.emu_stop()
            else:
                c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

        def sender(c, address, size, context):
            sends.append(word(c, image_flag, 1))
            c.reg_write(UC_ARM_REG_R0, 0)
            c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

        for address, hook in ((0x0801D728, gate), (0x08036BB8, wait), (0x0803E714, sender)):
            cpu.hook_add(UC_HOOK_CODE, hook, begin=address, end=address)
        cpu.hook_add(UC_HOOK_CODE, lambda *_: pulses.append(True),
                     begin=0x0803E6B0, end=0x0803E6B0)
        cpu.hook_add(UC_HOOK_MEM_WRITE, lambda c, a, addr, s, value, d: replies.append(value),
                     begin=spi_reply, end=spi_reply)
        cpu.hook_add(UC_HOOK_MEM_WRITE, lambda c, a, addr, s, value, d: gpio_writes.append(addr),
                     begin=0x40020800, end=0x4002082C)

        entry = L + 0x49C22
        while True:
            cpu.emu_start(entry | 1, switch_phase, count=800_000)
            if pending is None:
                break
            # Pause the main loop at the delay and deliver the simulated SPI
            # interrupt through the real checksum parser on the same ARM.
            context = cpu.context_save()
            for byte in pending:
                cpu.reg_write(UC_ARM_REG_R0, byte)
                run(cpu, L + 0x1C9B8)
            cpu.context_restore(context)
            entry = cpu.reg_read(UC_ARM_REG_LR)
            pending = None

        check(cpu.reg_read(UC_ARM_REG_PC) == switch_phase, "extended loader gate did not return")
        check(delays == [5] * expected_delay, "wrong extended loader deadline")
        check(word(cpu, boot_wait_intervals, 4) >> 16 == expected_delay,
              "boot telemetry did not preserve the actual loader wait")
        check(replies == expected_replies,
              f"native boot responses {replies!r} vs {expected_replies!r} on {arrivals!r}")
        check(gates == ([0, 1] if ready else [0]), "wrong original loader gate recheck")
        check(word(cpu, boot_phase, 1) == 2 and word(cpu, bb_inhibit, 1) == 1,
              "ordinary phase change did not follow the extended gate")
        check(word(cpu, sender_latch, 1) == int(ready), "wrong genuine-loader eligibility")
        check(not pulses and not gpio_writes, "extended wait drove wake GPIO")
        extended = bool(word(cpu, boot_flags, 4) & (1 << 24))
        check(extended == bool(expected_delay), "wrong boot extension eligibility")
        if not extended:
            return
        run(cpu, L + 0x49C96, L + 0x49C9A)
        check(not sends, "sender started without the stock image flag")
        put(cpu, image_flag, 0x7B)
        run(cpu, L + 0x49C96, L + 0x49C9A)
        check(sends == ([0x7B] if ready and cold_send else []), "wrong dispatch after extended loader wait")

    def version_frame(revision):
        return bytes((0xBA, 0x20, 0xDB, 0xBB, revision, 0xBC + revision))

    upgradeable = version_frame(probe_revision - 1)
    current = version_frame(probe_revision)
    clean_profile=probe_revision in (0x16,0x17,0x18,0x19)
    if probe_revision == FTTL_SPLIT_MODE_REVISION or clean_profile:
        last_supported=0x19 if probe_revision in (0x18,0x19) else 0x17 if clean_profile else probe_revision
        for revision in range(2, last_supported+1):
            if revision==probe_revision:continue
            exercise({120: version_frame(revision), 180: bytes.fromhex("c4 02 c7")}, 180,
                     [0xBA, 0xBB, 0xC4], ready=True)
            exercise({120: version_frame(revision), 180: bytes.fromhex("c4 02 c6")}, 1000, [0xBA, 0xBB])
        # Native BB parser refuses to downgrade a newer X5 N (FF).
        exercise({120: version_frame(1)}, 120, [0xBA, 0xBB])
        exercise({120: version_frame(last_supported + 1)}, 120, [0xBA, 0xFF])
        exercise({120: version_frame(4)}, 1000, [0xBA, 0xBB])
        print(f"PASS: BB02..BB{last_supported:02X} except current BB{probe_revision:02X}, including factory BB04, require C4")
    exercise({120: upgradeable, 180: bytes.fromhex("c4 02 c7")}, 180, [0xBA, 0xBB, 0xC4], ready=True)
    if clean_profile or probe_revision in (WIRELESS_FTTL_REVISION, FTTL_CAMERA_DETECT_REVISION, FTTL_SPLIT_MODE_REVISION):
        contact_test_revision = version_frame(TRACE_CONTACT_REVISION)
        exercise({120: contact_test_revision, 180: bytes.fromhex("c4 02 c7")}, 180,
                 [0xBA, 0xBB, 0xC4], ready=True)
    exercise({120: upgradeable, 180: bytes.fromhex("c4 02 c6")}, 1000, [0xBA, 0xBB])
    exercise({120: upgradeable, 180: bytes.fromhex("c4 03 c8")}, 180, [0xBA, 0xBB, 0xC4])
    exercise({120: current}, 120, [0xBA, 0xBB])
    exercise({}, 0, [], brand=3)
    dispatch = "native update dispatch" if cold_send else "native cold-start sender held for USB control"
    print(f"PASS: bounded phase-1 wait, late genuine C4, and {dispatch}")

def test_idle_policy(body, stock, shoe, revision):
    """Run the real LCD tail, automatic standby and the first post-idle exposure."""
    from unicorn.arm_const import UC_ARM_REG_SP
    from godox_x5n_wake_trace import WAKE_RAM
    photo = revision in (0x16,0x18)
    if photo:
        from godox_x5n_clean import LAYOUT
        WAKE_RAM = LAYOUT[False].store

    def hooks(cpu):
        calls = []
        def peripheral(v, pc, size, _):
            calls.append(pc)
            v.reg_write(UC_ARM_REG_PC, v.reg_read(UC_ARM_REG_LR))
        for pc in (0x08015670, 0x080156A0, 0x0803D8C8, 0x0803B9DC):
            cpu.hook_add(UC_HOOK_CODE, peripheral, begin=pc, end=pc)
        return calls

    def set_timer(v, interval=90, setting=0):
        for offset, val in ((0xD4, 7), (0xD5, 8), (0xD6, 9), (0x152C + 7, setting),
                            (0x152C + 8, 1), (0x152C + 9, {90:1, 120:2, 180:3}[interval]),
                            (0x112, 0), (0x9EC, 0), (0xB70, 0), (0xB83, 0)):
            put(v, R + offset, val)
        put(v, R + 0xB6E, interval * 50 - 1, 2)

    def timed_run(v, entry):
        sp = v.reg_read(UC_ARM_REG_SP)
        run(v, entry)
        check(v.reg_read(UC_ARM_REG_SP) == sp, "idle policy unbalanced stack")

    def sample(image, mode, radio, pref, peer, brand, rev, interval, setting=0):
        v = board(L, image)
        calls = hooks(v)
        set_timer(v, interval, setting)
        for off, val in ((0x1D180, pref), (0x1D182, peer), (0x1D183, rev),
                         (0xBC, brand), (0x828, radio), (0xAF9, mode), (0xAB4, 1)):
            put(v, R + off, val)
        put(v, R + 0x104, 168, 4)
        timed_run(v, 0x0800D354)
        check(calls[0] == 0x08015670 and word(v, R + 0x9D, 1) & 0x10, "LCD stayed on")
        timed_run(v, 0x0802F254)
        diag = tuple(v.mem_read(R + 0x1D1A1, 3))
        return calls, bytes(v.mem_read(R, 0x1800)), diag

    # Compare the complete low SRAM page range, not just the ready bit.
    cases = [(m, w, 1, 1, 2, revision) for m in (0, 1, 2, 3, 16) for w in (0, 1, 2, 3, 4)]
    cases += [(0, w, p, c, b, r) for w in (0, 4) for p, c, b, r in (
        (0,1,2,revision), (1,0,2,revision), (1,1,1,revision), (1,1,2,revision-1))]
    clean = revision in (0x16,0x17,0x18,0x19)
    if clean:
        cases += [(0, w, 1, c, 0, r) for w in (0,4) for c,r in (
            (1,revision),(0,revision),(1,revision-1))]
    for interval in (90, 120, 180):
        for i, case in enumerate(cases):
            original = sample(stock, *case, interval)
            updated = sample(body, *case, interval)
            if i in (0, 4) or (clean and case==(0,4,1,1,0,revision)):
                calls, data, diag = updated
                check(calls == [0x08015670] and data[0xBB] == 0 and data[0x104] == 168,
                      "FTTL changed clock on LCD timeout")
                check(data[0x9EC] == data[0xB70] == 0 and diag == ((0,0,0) if photo else (case[1], 1, 1)),
                      "standby transition or missing idle counters")
                check(original[1][0xBB] == 1 and original[1][0x104] == 56,
                      "stock clock control did not enter low speed")
                if i == 0:
                    check(original[1][0x9EC] == 1, "stock idle timeout control not exercised")
            else:
                check(original == updated, f"unrelated standby changed: {case}, {interval}")
    print(f"PASS: LCD-off, full FTTL clock and stock idle decisions in {len(cases)*3} cases")

    for radio in (0, 4):
        u, c = make_pair(body, shoe)
        v = c.lamp
        calls = hooks(v)
        put(v, R + 0x9F2, 0)
        check_native_menu(v, [True], onboard_setting=BODY_SETTING)
        prepare_exposure(v, 0, 495)
        set_timer(v)
        put(v, R + 0x828, radio)
        if clean and radio==4:
            put(v, R + 0xBC, 0)
        put(v, R + 0xAB4, 1)
        put(v, R + 0x104, 168, 4)
        timed_run(v, 0x0800D354)
        # Force successive ordinary timeouts while the screen remains off.
        for _ in range(3):
            put(v, R + 0xB6E, 4499, 2)
            timed_run(v, 0x0802F254)
            timed_run(v, 0x0802EE38)
        check(calls == [0x08015670] and not word(v, R + 0xB70, 1), "slept with screen off")
        if radio == 0:
            reply = status_poll(u, c)
            check(reply[2] & 128 and reply[3] & 128, "lost status after idle")
            edges = sync_edge(u, c, 10, None, True, True, sample_pc=SHOE_POLL_GPIO)
            check(edges == [(0, 0), (1, 10)], "first X failed after idle")
            check(lamp(v, 10, expected_limit=3500 if revision in (0x18,0x19) else 1000)["ticks"] == 10, "first STOP failed after idle")
        # The stock power-off path, low supply code and already-pending deep
        # sleep request must remain reachable even with the FTTL flag set.
        put(v, R + 0xAB2, 1)
        run(v, 0x0802F1A8, 0x0802295C)
        put(v, R + 0xB70, 1)
        run(v, 0x0802EE38, 0x0802EE4E)
    for pc, size in ((0x08057C18, 64), (0x080400CA, 236), (0x0801E448, 48), (0x0802295C, 48)):
        check(body[pc-L:pc-L+size] == stock[pc-L:pc-L+size], "power protection code changed")
    print("PASS: first X/STOP after idle and existing low battery, off and pending sleep paths")

    # Force the low-speed fallback. A synchronized D1 is still required,
    # but the X5 must not send diagnostic E8s until the clock recovers.
    u, c = make_pair(body, shoe)
    v = c.lamp
    put(v, R + 0x9F2, 0)
    check_native_menu(v, [True], onboard_setting=BODY_SETTING)
    prepare_exposure(v, 0, 495)
    put(u, A + 16, 0x8840, 4)  # released X/PA6, gate idle
    put(u, B + 16, 0x81, 4)    # dock sense low, PB7 and PB0 high
    put(v, R + 0xBB, 1)
    start = len(c.transactions)
    for index in range(4):
        put(u, WAKE_RAM, 512 * (index+1), 4)
        reply = status_poll(u, c)
        check(reply[2] & 128 and not reply[3] & 192, "wrong 56 MHz D1")
    check(all(f[0][0] != 0xE8 for f in c.transactions[start:]), "E8 during fallback")
    put(v, R + 0xBB, 0)
    for _ in range(12):
        check(status_poll(u,c)[3] & 128, "E8 did not resume")
    check(any(f[0][0] == 0xE8 for f in c.transactions[start:]), "no E8 after resume")

    v.mem_map(USB_TEST_BASE, 0x2000)
    fifo = USB_TEST_BASE + 0x1000
    response = bytearray()
    v.hook_add(UC_HOOK_MEM_WRITE, lambda cpu, a, addr, size, value, ctx: response.extend(pack("<I", value)),
               begin=fifo, end=fifo)
    check(usb_test_setup(v, body, 0, 9, 1), "USB configuration failed")
    def report():
        response.clear()
        check(usb_test_setup(v, body, 0xC0, 0x51, 0x112, length=64), "idle selector stalled")
        return unpack("<4sH6B", response)
    def send(data):
        for value in data:
            v.reg_write(UC_ARM_REG_R0, value)
            run(v, L + 0x1C9B8)
    if photo:
        check(not usb_test_setup(v,body,0xC0,0x51,0x112,length=64), "photo exposed idle recorder")
    else:
        check(report() == (b"FSQ2",0,0,0,0,0,0,0), "stale frame at startup")
    send(bytes.fromhex("b600004230303030b8"))
    check((photo or report()[1] == 0) and not word(v, R + 0xAE3, 1), "bad checksum latched digital mode")
    # Replay an entire valid B6 after the rejected frame and stop at the
    # native latch. Do not emulate unrelated LCD work after the latch.
    put(v, R + 0xBB, 1)
    send(bytes.fromhex("b600004230303030"))
    v.reg_write(UC_ARM_REG_R0, 0xB9)
    sp = v.reg_read(UC_ARM_REG_SP)
    run(v, L + 0x1C9B8, 0x08028DE2)
    v.reg_write(UC_ARM_REG_SP, sp)
    check((photo or report()[:5] == (b"FSQ2",1,1,0,0xB6)) and word(v, R + 0xAE3, 1) == 1,
          "valid digital frame guard/record missing")
    if photo:
        check(not any(v.mem_read(R+0x1d19c,8)), "unused FSQ2 counters changed in photo")
    print("PASS: idle D1, low-speed E8 pause and recovery, valid vs bad B6, " +
          ("FSQ2 removed" if photo else "FSQ2 policy"))
