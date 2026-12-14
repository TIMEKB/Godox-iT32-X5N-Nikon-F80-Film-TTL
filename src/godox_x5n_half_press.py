"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""

from pathlib import Path

from subprocess import run,check_output

from tempfile import TemporaryDirectory

from godox_it32_llvm import llvm_directory

from godox_x5n_receiver import ADC


PROLOGUE=r"""
.equ STORE,0x20000700
.equ GPIOA,0x48000000
.equ GPIOB,0x48000400
.equ SPLIT,0x20000738
"""

ALLOWED=r"""
    // Only on X5 N after a good FTTL D0, in a matched physical mode.
    ldr r0,=SPLIT
    ldrb r0,[r0]
    lsls r0,#31
    bpl adc_exit
    ldr r2,=GPIOB
    ldr r3,[r2]
    lsls r3,#30
    bne adc_exit
    ldr r3,[r2,#16]
    lsls r3,#23
    bpl monitor_pair
    bl tx_profile
    bne adc_exit
monitor_pair:
    ldr r0,=0x20000184
    ldrb r1,[r0]
    adds r0,#43
    ldrb r0,[r0]
    orrs r1,r0
    bne adc_exit
    ldr r0,=GPIOA
    ldr r0,[r0,#16]
    lsls r0,#20
    bpl adc_exit
"""

FILTER=r"""
    movs r0,#0xa5
    strh r0,[r6,#4]
    strh r7,[r6,#6]
    ldrh r0,[r6,#8]
    adds r0,#1
    strh r0,[r6,#8]
    ldrb r0,[r6,#11]
    ldrb r1,[r6,#12]
    // 180..420. Allow short gaps in the metering pulse train.
    subs r7,#180
    cmp r7,#240
    bhi sample_low
    movs r2,#4
    strb r2,[r6,#12]
    cmp r1,#0
    bne two_samples
    b adc_return
sample_low:
    cmp r1,#0
    beq decay
    subs r1,#1
    strb r1,[r6,#12]
decay:
    cmp r0,#0
    beq adc_return
    subs r0,#1
    strb r0,[r6,#11]
    b adc_return
two_samples:
    movs r2,#20
    strb r2,[r6,#11]
    cmp r0,#0
    bne adc_return
    ldrb r0,[r6,#10]
    adds r0,#1
    strb r0,[r6,#10]
    // Physical mode, native TX profile and X are rechecked before RF.
    mrs r5,primask
    cpsid i
    ldr r1,=GPIOB
    ldr r1,[r1,#16]
    lsls r1,#23
    bpl rf_done
    ldr r1,=GPIOA
    ldr r1,[r1,#16]
    lsls r1,#20
    bpl rf_done
    bl tx_profile
    bne rf_done
    ldr r1,=SPLIT
    ldrb r2,[r1]
    lsls r2,#31
    bpl rf_done
    ldrb r2,[r1,#1]
    adds r2,#1
    strb r2,[r1,#1]
    movs r0,#0xe3
    bl split_send
rf_done:
    msr primask,r5
"""

TICK=r"""
tx_profile:
    ldr r0,=0x20000133
    ldrb r1,[r0,#16]
    ldrb r2,[r0]
    subs r2,#3
    orrs r1,r2
    ldrb r2,[r0,#23]
    lsls r2,#30
    orrs r1,r2
    bx lr
.ltorg

wake_capture:
    ldr r0,=STORE
    ldr r1,[r0]
    adds r1,#1
    str r1,[r0]
    bx lr
.ltorg
"""

def splice(s,start,end,new=""):
    i=s.index(start)
    j=s.index(end,i)
    return s[:i]+new+'\n'+s[j:]

def monitor():
    s=ADC.split('.org 0xa00\n',1)[1]
    s=splice(s,'    // Only attached','    ldrb r0, [r6,#4]',ALLOWED)
    s=s.replace('[r6,#3]','[r6,#13]').replace('[r6,#4]','[r6,#14]')
    s=splice(s,'    ldr r1, =RX','adc_return:',FILTER)
    return s

def assemble(source):
    llvm=llvm_directory()
    with TemporaryDirectory() as t:
        obj=Path(t)/'n.o'
        run([llvm/'llvm-mc','-triple=thumb-none-eabi','-filetype=obj','-o',obj],
            text=True,input=source,check=True)
        symbols=check_output([llvm/'llvm-nm','--defined-only',obj],text=True)
        return {row.split()[2]:int(row.split()[0],16)
                for row in symbols.splitlines() if len(row.split())==3}

HEAD=0x9c
