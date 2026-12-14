"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""



from godox_f80_ttl_lab import FILM_SETTINGS, call

from godox_x5n_replay import L, R, X, run

SHOE_SETTING = X + 0x10080

SCB_PAGE = 0xE000E000

LAMP_ASM = f"""
.syntax unified
.cpu cortex-m4
.thumb
push {{r1, r2}}
ldr r1, ={R + 0xBC:#x}
ldrb r1, [r1]
cmp r1, #2
bne finish
ldr r1, ={FILM_SETTINGS:#x}
ldrb r1, [r1]
cmp r1, #1
bne finish
ldrb.w r1, [sp, #10]
orr r1, r1, #128
strb.w r1, [sp, #10]
finish:
pop {{r1, r2}}
movs r0, #0xd1
strb.w r0, [sp, #23]
bx lr
.ltorg
"""

LAMP_CODE = bytes.fromhex(
    "06b409490978022909d108490978012905d19df80a1041f080018df80a10"
    "06bcd1208df817007047bc00002000c41008"
)

SHOE_ASM = f"""
.syntax unified
.cpu cortex-m0
.thumb
movs r2, #0
cmp r5, #0
bne store
ldrb r2, [r4, #3]
lsrs r2, r2, #7
store:
ldr r1, ={SHOE_SETTING:#x}
strb r2, [r1]
ldr r0, ={X + 0x51AD:#x}
bx r0
.ltorg
"""

SHOE_CODE = bytes.fromhex("0022002d01d1e278d20902490a7002480047000080200108ad710008")

def install_native_menu_link(u, link, *, sender=True, receiver=True):
    """Install application extensions on selected virtual endpoints, once per pair.

    The caller first installs the lamp and shoe film logic, which allocates the
    two mode bytes. Unmodified endpoints can be exercised independently.
    """
    if sender:
        addr = L + 0x102000
        link.lamp.mem_map(addr, 4096)
        link.lamp.mem_write(addr, LAMP_CODE)
        call(link.lamp, L + 0x1C7F4, addr, "d1208df81700", bytes.fromhex("00bf"))
    if receiver:
        addr = X + 0x13000
        u.mem_map(addr, 4096)
        u.mem_write(addr, SHOE_CODE)
        call(u, X + 0x4F90, addr, "00f00cf9")

def sync_native_menu_to_shoe(u, link):
    """Run the stock shoe's status poll and exchange actual bytes via Link.

    This uses the caller's existing lamp state. The R+0x9f2=1 fixture reports
    status 9 and enters the known firing route. R+0x9f2=0 exposes individual
    TTL/M/Multi values in a separate status-only test.
    """
    mapped = []
    try:
        for cpu in (u, link.lamp):
            if not any(lo <= SCB_PAGE <= hi for lo, hi, _ in cpu.mem_regions()):
                cpu.mem_map(SCB_PAGE, 4096)
                mapped.append(cpu)
        return run(u, X + 0x4F08) == 0
    finally:
        for cpu in mapped:
            cpu.mem_unmap(SCB_PAGE, 4096)
