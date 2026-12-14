"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""
SLOT = 0x7300

ADC = """
.org 0xa00
battery_then_monitor:
    push {r4,lr}
    ldr r3, =0x0800299d
    blx r3
    bl monitor
    pop {r4,pc}
.ltorg
monitor:
    push {r3-r7,lr}
    ldr r6, =STORE
    ldrb r0, [r6,#3]
    adds r0,#1
    strb r0, [r6,#3]
    lsls r0,#29
    bne adc_exit
    // Only attached and with a valid operating-phase advertisement.
    ldr r0, =0x20000692
    ldrb r0,[r0]
    cmp r0,#1
    bne adc_exit
    ldr r0, =0x20000143
    ldrb r0, [r0]
    cmp r0,#1
    bne adc_exit
    ldr r0, =0x200001af
    ldrb r0,[r0]
    cmp r0,#0
    bne adc_exit
    ldr r0, =0x20000184
    ldrb r0,[r0]
    cmp r0,#0
    bne adc_exit
    ldr r0, =GPIOA
    ldr r0,[r0,#16]
    lsls r0,#20
    bpl adc_exit
    ldr r0, =GPIOB
    ldr r1,[r0,#16]
    lsls r1,#23
    bmi adc_exit
    ldr r0,[r0]
    lsls r0,#30
    bne adc_exit
    ldrb r0, [r6,#4]
    cmp r0,#128
    bhs adc_exit
    ldr r4, =0x40012400
    movs r3,#2
    ldr r0,[r4,#8]
    cmp r0,#0
    bne skip_adc
    ldr r0,[r4,#4]
    cmp r0,#0
    bne skip_adc
    movs r3,#3
    ldr r0,[r4,#40]
    cmp r0,#8
    bne skip_adc
    ldr r5,[r4,#12]
    ldr r0, =0x200e
    cmp r0,r5
    bne skip_adc
    movs r3,#4
    ldr r1, =0x40020008
    ldr r0,[r1,#4]
    cmp r0,#0
    bne skip_adc
    ldr r0,[r1]
    lsrs r0,#1
    ldr r2, =0x540
    cmp r0,r2
    bne skip_adc
    ldr r0,[r1,#8]
    ldr r2, =0x40012440
    cmp r0,r2
    bne skip_adc
    ldr r0,[r1,#12]
    ldr r2, =0x200002e4
    cmp r0,r2
    bne skip_adc
    b adc_ready
skip_adc:
    strb r3,[r6,#4]
adc_exit:
    pop {r3-r7,pc}
.ltorg

adc_ready:
    // PCLK, sample time and resolution stay native. Single conversion, no
    // DMA request. Clear ADC status flags only, never write the DMA buffer.
    movs r0,#8
    str r0,[r4,#12]
    lsls r0,#5
    str r0,[r4,#40]
    movs r0,#29
    str r0,[r4]
    movs r3,#128
    movs r0,#1
    str r0,[r4,#8]
    movs r1,#1
    bl adc_await
    beq adc_disable
    movs r3,#129
    movs r0,#4
    str r0,[r4,#8]
    movs r1,#4
    bl adc_await
    beq adc_abort
    ldr r7,[r4,#64]
    movs r3,#1
    b adc_disable
adc_abort:
    ldr r0,[r4,#8]
    movs r1,#4
    tst r0,r1
    beq adc_disable
    movs r0,#17
    str r0,[r4,#8]
    bl adc_clear
adc_disable:
    ldr r0,[r4,#8]
    movs r1,#1
    tst r0,r1
    beq adc_restore
    movs r0,#2
    str r0,[r4,#8]
    movs r1,#3
    bl adc_clear
    beq adc_restore
    movs r3,#130
adc_restore:
    movs r0,#8
    str r0,[r4,#40]
    str r5,[r4,#12]
    movs r0,#29
    str r0,[r4]
    ldr r1,[r4,#40]
    cmp r1,#8
    bne adc_bad_config
    ldr r1,[r4,#12]
    cmp r1,r5
    beq adc_restored
adc_bad_config:
    movs r3,#131
adc_restored:
    strb r3,[r6,#4]
    cmp r3,#1
    bne adc_return
    ldr r1, =RX
    strh r7,[r1,#28]
    ldrh r2,[r1,#30]
    adds r2,#1
    strh r2,[r1,#30]
    // Encode min/max as value+1. Zero means no sample in that interval.
    adds r7,#1
    ldrh r2,[r6,#8]
    cmp r2,#0
    beq min_save
    cmp r7,r2
    bhs max_check
min_save:
    strh r7,[r6,#8]
max_check:
    ldrh r2,[r6,#10]
    cmp r7,r2
    blo adc_return
    strh r7,[r6,#10]
adc_return:
    pop {r3-r7,pc}
adc_await:
    movs r2,#128
    lsls r2,#3
adc_spin:
    ldr r0,[r4]
    tst r0,r1
    bne adc_end
    subs r2,#1
    bne adc_spin
adc_end:
    bx lr
adc_clear:
    movs r2,#128
    lsls r2,#3
clear_spin:
    ldr r0,[r4,#8]
    tst r0,r1
    beq clear_end
    subs r2,#1
    bne clear_spin
    movs r0,#1
clear_end:
    bx lr
.ltorg
"""
