"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""





import godox_it32_body_build as body



def guarded_sources(original, *, required_revision, **options):
    router, menu, status = original(**options)
    if not (options.get('quiet_idle') and required_revision in (0x16, 0x17)):
        raise ValueError('BB16 or BB17 and display events required')
    # R0 is FILM_SETTINGS here. Read the two adjacent bytes in one LDRH.
    # The same four halfwords preserve the address of the timing hook.
    router = body.replace_once(router, f"""ldr r1, ={body.FILM_PEER:#x}
ldrb r1, [r1]
cmp r1, #1
bne inhibited""", """ldrh r1, [r0, #2]
ldr.n r2, dock_identity
cmp r1, r2
bne inhibited""")
    router = body.replace_once(router, ".org 0x100",
        f".balign 4\ndock_identity: .word {required_revision * 256 + 1:#x}\n.org 0x100")
    # The older peer IDs must still be recognised for BA/BB/C4 during boot.
    # Do not request private E8 traffic, probes or film sync from mixed kits.
    # Keep all native bits including the factory sleep nibble.
    start = status.index('bne film_preference\nldr r1, =0x20000a03')
    end = status.index('film_preference:\n', start)
    if status[start:end].count('probe_marker_done:') != 1:
        raise ValueError('unexpected D1 layout')
    status = status[:start] + """bne film_preference
ldr r1, =0x2001d183
ldrb r1, [r1]
cmp r1, #20
beq exact_dock
ldrh.w r1, [sp, #10]
bic r1, r1, #0xc000
bic r1, r1, #0x80
strh.w r1, [sp, #10]
b finish
exact_dock:
ldr r1, =0x20000a03
ldrb r1, [r1]
subs r1, #1
cmp r1, #1
bls suppress_diag
ldr r1, =0x200000bb
ldrb r1, [r1]
cmp r1, #1
beq suppress_diag
ldrb.w r1, [sp, #11]
bic r1, r1, #64
orr r1, r1, #128
strb.w r1, [sp, #11]
b film_preference
suppress_diag:
ldrb.w r1, [sp, #11]
bic r1, r1, #192
strb.w r1, [sp, #11]
""" + status[end:]
    if required_revision!=0x14:
        status=body.replace_once(status, "cmp r1, #20\nbeq exact_dock",
                                f"cmp r1, #{required_revision}\nbeq exact_dock")
    return router, menu, status
