"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""


from struct import pack


from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE


from godox_x5n_replay import R, X, A, B, check, put, run, shoe

import godox_it32_bin_verify as v

import godox_x5n_receiver as rx

TIM = R+0x700

FIFO = R+0x740

STORE = R+0x670

RX = R+0x610

EXTI = 0x40010400

SPI = 0x40013000

ADC = 0x40012400

DMA = 0x40020008

def val(u,address,width=4):
    return int.from_bytes(u.mem_read(address,width),'little')

class USB:
    """Send the same vendor read requests as the host. Collect emulated IN FIFO."""
    def __init__(self, cpu, body):
        self.cpu=cpu
        self.body=body
        # make_pair skips the physical power-up GPIO scan that initializes
        # USB selector 0x107. Cold-start behavior is replayed separately.
        cpu.mem_write(R+0x1fe40,pack('<IHH',0x54423558,1,64))
        cpu.mem_map(v.USB_TEST_BASE,0x2000)
        fifo=v.USB_TEST_BASE+0x1000
        self.reply=bytearray()
        cpu.hook_add(UC_HOOK_MEM_WRITE,self.record,begin=fifo,end=fifo)
        check(v.usb_test_setup(cpu,body,0,9,1),'USB configuration')

    def record(self,cpu,kind,address,size,value,ctx):
        self.reply.extend(pack('<I',value))

    def ctrl_transfer(self,kind,request,selector,index,length,timeout):
        check((kind,request,index,length)==(0xc0,0x51,0,64),'unexpected host transfer')
        self.reply.clear()
        check(v.usb_test_setup(self.cpu,self.body,kind,request,selector,length=length),
              f'USB read {selector:#x}')
        return bytes(self.reply)

def test_battery(raw,syms,*,photo=False,layout=None):
    u=shoe(raw)
    run(u,X+0x3440,count=40000)
    run(u,X+0x4778,count=5000)
    link_offset=layout.link-R if layout else 0x690
    for off,n in [(0x143,1),(0x147,1),(link_offset+2,1)]:
        put(u,R+off,n)
    if photo:
        put(u,layout.split if layout else R+0x738,1)
        put(u,B+16,0,4)
    put(u,A+16,0x840,4)
    put(u,R+0x2e0,16000000,4)
    samples=[660,658,662,660]
    n=[]
    def step(c,a,s,data):
        pc=a-X
        if pc in (0x808,0x17a2):
            put(c,ADC,1,4)
        if pc==0x69e:
            put(c,ADC+8,1,4)
        if pc==0x79e:
            put(c,ADC+8,0,4)
            put(c,ADC,0,4)
        if pc==0x12d4:
            check(val(c,DMA+12)==R+0x2e4 and val(c,DMA+8)==ADC+64 and
                  val(c,DMA+4)==4 and val(c,ADC+40)==8,'native battery sample changed')
            for i,sample in enumerate(samples):
                put(c,R+0x2e4+i*4,sample,4)
            put(c,DMA+4,0,4)
            n.append(1)
    def hw(c,t,a,size,w,x):
        if val(c,ADC+40)!=256:
            return
        cr=val(c,ADC+8)
        if a==ADC:
            put(c,ADC,1 if cr==1 else 5,4)
            if cr==4:
                put(c,ADC+64,432,4)
                put(c,ADC+8,1,4)
        if a==ADC+8 and cr==2:
            put(c,ADC+8,0,4)
    u.hook_add(UC_HOOK_CODE,step)
    u.hook_add(UC_HOOK_MEM_READ,hw,begin=ADC,end=ADC+64)
    for j in range(16):
        put(u,R+0x102,24)
        put(u,R+0x103,3)
        for i in range(3):
            put(u,R+0x106+i*2,660,2)
        run(u,X+rx.SLOT+syms['battery_then_monitor'],count=50000)
        check(val(u,ADC+40)==8 and val(u,ADC+12)==0x200e and val(u,ADC+8)==0,
              'CH3 was not restored before next native task')
    adc_addr=(layout.store+6 if layout else R+0x706) if photo else RX+28
    check(len(n)==16 and val(u,R+0x104,2)==660 and val(u,adc_addr+2,2)==2
          and val(u,adc_addr,2)==432, 'battery and CH8 results mixed')
    print('PASS: 16 original CH3 DMA cycles plus 2 isolated CH8 conversions')
