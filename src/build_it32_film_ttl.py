"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""

import hashlib

from pathlib import Path


from godox_it32_body_build import FILM_LIMIT_1MS_US, FILM_LIMIT_US, build_body

from godox_it32_shoe_build import (
    FTTL_CAMERA_DETECT_REVISION, FTTL_SPLIT_MODE_REVISION, WIRELESS_FTTL_REVISION, build_shoe,
)

from godox_x5n_inspect import MAIN, SHOE_OFFSET, SIZE, X5N, g3_label, images, sha

HERE = Path(__file__).resolve().parent

FACTORY_PACKAGE = HERE / "Godox_iT32_V1.18.zip"

FACTORY_LABEL = "iT32_V1.18.bin"

PAYLOAD_SIZE = 0xE1000

SHOE_END = SHOE_OFFSET + SIZE

def build(
    *, stock=None, telemetry=False, trace=False, trace_main=False, x5_loader=False, x5_auto=False,
    trace_late=False, trace_retry=False, trace_final=False, trace_latch=False, probe_q=False,
    upgrade_trace=False, probe_q_repair=False, dock_trace=False, boot_rx_fast=False, runtime_x5=False,
    runtime_x5_oem=False, film_1ms=False, long_stop=False, wake_trace=False, contact_test=False,
    fttl=False, split_routing=False, wireless_fttl=False, camera_detect=False, refresh_fttl_ui=False,
    reference_compensation=False, dock_screen=False, normal_sync=False, split_mode_guard=False,
    quiet_idle=False,
):
    split_mode_guard = split_mode_guard or quiet_idle
    normal_sync = normal_sync or split_mode_guard
    dock_screen = dock_screen or normal_sync
    reference_compensation = reference_compensation or dock_screen
    refresh_fttl_ui = refresh_fttl_ui or reference_compensation
    camera_detect = camera_detect or refresh_fttl_ui
    wireless_fttl = wireless_fttl or camera_detect
    split_routing = split_routing or wireless_fttl
    fttl = fttl or split_routing
    contact_test = contact_test or fttl
    wake_trace = wake_trace or contact_test
    long_stop = long_stop or wake_trace
    film_1ms = film_1ms or long_stop
    runtime_x5 = runtime_x5 or runtime_x5_oem
    boot_rx_fast = boot_rx_fast or runtime_x5 or film_1ms
    dock_trace = dock_trace or boot_rx_fast
    probe_q_repair = probe_q_repair or dock_trace
    upgrade_trace = upgrade_trace or probe_q_repair
    probe_q = probe_q or upgrade_trace
    trace_latch = trace_latch or probe_q
    trace_final = trace_final or trace_latch
    trace_retry = trace_retry or trace_final
    trace_late = trace_late or trace_retry
    x5_auto = x5_auto or trace_late
    x5_loader = x5_loader or x5_auto
    trace_main = trace_main or x5_loader
    trace = trace or trace_main
    if stock is None:
        _, stock = next(images(FACTORY_PACKAGE))
    if sha(stock) != MAIN or g3_label(stock) != FACTORY_LABEL:
        raise ValueError("The build requires the exact rectangular iT32 V1.18 release.")
    stock_shoe = stock[SHOE_OFFSET:SHOE_END]
    if sha(stock_shoe) != X5N:
        raise ValueError("Unexpected X5 N image in the factory package.")

    body = build_body(
        stock, trace=trace, trace_main=trace_main, trace_late=trace_late, trace_retry=trace_retry,
        trace_final=trace_final, trace_latch=trace_latch, probe_q=probe_q,
        probe_q_repair=probe_q_repair, boot_rx_fast=boot_rx_fast, runtime_x5=runtime_x5,
        film_limit_us=FILM_LIMIT_1MS_US if film_1ms else FILM_LIMIT_US,
        long_stop=long_stop, wake_trace=wake_trace, contact_test=contact_test, fttl=fttl,
        split_routing=split_routing, wireless_fttl=wireless_fttl, camera_detect=camera_detect,
        refresh_fttl_ui=refresh_fttl_ui, dock_screen=dock_screen,
        split_mode_guard=split_mode_guard, quiet_idle=quiet_idle,
    )
    shoe = build_shoe(
        stock_shoe, trace=trace, trace_main=trace_main, trace_late=trace_late,
        trace_retry=trace_retry, trace_final=trace_final, trace_latch=trace_latch, probe_q=probe_q,
        probe_q_repair=probe_q_repair, long_stop=long_stop, wake_trace=wake_trace, contact_test=contact_test,
        split_fttl=split_routing, wireless_fttl=wireless_fttl, camera_detect=camera_detect,
        split_mode_guard=split_mode_guard,
    )
    if len(body) != len(stock) or body[SHOE_OFFSET:] != stock[SHOE_OFFSET:]:
        raise ValueError("Body build changed bytes outside the application partition.")
    if len(shoe) != SIZE or shoe == stock_shoe or body == stock:
        raise ValueError("Missing body or X5 N changes, or wrong shoe image size.")
    if body[:0x100] != stock[:0x100] or shoe[:0xB0] != stock_shoe[:0xB0]:
        raise ValueError("Unexpected change to a factory vector table.")
    if telemetry or trace:
        from godox_it32_telemetry_build import add_telemetry

        body = add_telemetry(
            body, trace=trace, trace_main=trace_main, x5_loader=x5_loader, x5_auto=x5_auto,
            probe_q=probe_q, upgrade_trace=upgrade_trace, probe_q_repair=probe_q_repair,
            dock_trace=dock_trace, boot_rx_fast=boot_rx_fast, runtime_x5=runtime_x5,
            runtime_x5_oem=runtime_x5_oem, long_stop=long_stop,
            wake_trace=wake_trace, contact_test=contact_test, split_routing=split_routing,
            wireless_fttl=wireless_fttl, camera_detect=camera_detect,
            reference_compensation=reference_compensation, dock_screen=dock_screen,
            split_mode_guard=split_mode_guard, quiet_idle=quiet_idle,
        )

    result = bytearray(body)
    wireless_revision = FTTL_CAMERA_DETECT_REVISION if camera_detect else WIRELESS_FTTL_REVISION
    if split_mode_guard:
        wireless_revision = FTTL_SPLIT_MODE_REVISION
    if fttl:
        from godox_it32_fttl_storage import apply_fttl_storage
        from godox_it32_fttl_ui import apply_fttl_ui

        result = bytearray(apply_fttl_storage(result, normal_sync=normal_sync))
        result = bytearray(apply_fttl_ui(result, wireless_fttl=wireless_fttl, peer_revision=wireless_revision,
                                         normal_sync=normal_sync, power_display=split_mode_guard))
        if len(result) != len(body) or result[:0x180] != body[:0x180] or result[SHOE_OFFSET:] != body[SHOE_OFFSET:]:
            raise ValueError("FTTL patches changed the application boundaries")
    if wireless_fttl:
        from godox_it32_split_fttl_body import apply_split_fttl_body

        result = bytearray(apply_split_fttl_body(
            result, peer_revision=wireless_revision, reference_compensation=reference_compensation,
            power_display=split_mode_guard,
        ))
        if len(result) != len(body) or result[:0x180] != body[:0x180] or result[SHOE_OFFSET:] != body[SHOE_OFFSET:]:
            raise ValueError("wireless FTTL body patch changed the application boundaries")
    result[SHOE_OFFSET:SHOE_END] = shoe
    result[PAYLOAD_SIZE : PAYLOAD_SIZE + 16] = hashlib.md5(
        result[:PAYLOAD_SIZE]
    ).digest()
    if (
        g3_label(result) != FACTORY_LABEL
        or result[PAYLOAD_SIZE + 16 :] != stock[PAYLOAD_SIZE + 16 :]
    ):
        raise ValueError(
            "Factory target metadata changed or package integrity check failed."
        )
    return bytes(result)
