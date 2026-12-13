"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
START = 0x9b000

L = 0x0800c000

ASM = r"""
.syntax unified
.thumb
.cpu cortex-m4
.pushsection .text.entry,"ax",%progbits
.balign 4
b.w cold_entry
b.w version
b.w status
b.w rc3_send
cold_entry:
    push {r4,lr}
    mov r0,r1
    ldr r3,=0x0809edd9
    blx r3
    bl rc3_recover
    pop {r4,pc}

@ Called only on the stock checksum-success path for opcode BB. The product,
@ boot stage and both inhibit bytes must agree. Shift out BB before the RC2
@ compatibility table and display-cache accounting on this one proven peer.
version:
    ldrb r2,[r4,#1]
    cmp r2,#0x12
    bne native_bb
    ldrb r0,[r6,#0x17]
    cmp r0,#1
    bne native_bb
    ldrb.w r0,[r6,#0x4a]
    cmp r0,#2
    bne native_bb
    ldrh.w r0,[r6,#0x24]
    cbnz r0,native_bb
    ldr r0,=0x40003800
    strb r1,[r0,#12]
    mov r10,r1
    ldr r0,=0x0809c9e1
    blx r0
    strb.w r5,[r6,#0x4a]
    ldr pc,=0x08028a89
native_bb:
    ldr r0,=0x0809c9e1
    blx r0
    ldr pc,=0x08028cbd

@ Already inside the Nikon + recognized + mismatched D1 branch, before
@ the original checksum. r8 points at the D1 payload. Preserve all bits
@ except its low sleep nibble and the existing RC2 suppression bits.
status:
    cmp r1,#0x12
    bne d1_return
    ldr r2,=0x2001fe58
    ldr r1,[r2]
    tst r1,#0x04000000
    beq d1_return
    push {r0,r3}
    ldr r3,=0x20000a03
    ldrb r0,[r3]
    cmp r0,#1
    bne d1_end
    ldrb.w r0,[r3,#0x49]
    cbnz r0,d1_end
    ldrb.w r0,[r8]
    tst r0,#15
    bne d1_end
    orr r0,#2
    strb.w r0,[r8]
    bic r1,#0x04000000
    orr r1,#0x08000000
    str r1,[r2]
d1_end:
    pop {r0,r3}
d1_return:
    ldrh.w r1,[sp,#10]
    ldr pc,=0x0809c91f
.ltorg
.popsection
"""
