#!/usr/bin/env python3
"""Read UID from RC522 RFID module over SPI."""

import spidev
import RPi.GPIO as GPIO
import time

SPI_BUS  = 0        # GPIO-header SPI0 — requires dtparam=spi=on in config.txt
SPI_DEV  = 0        # SDA/NSS on RC522 → GPIO8 (CE0), pin 24
SPI_FREQ = 1_000_000
RST_PIN  = 25       # BCM GPIO25, physical pin 22

# Registers
REG_COMMAND     = 0x01
REG_COM_IRQ     = 0x04
REG_ERROR       = 0x06
REG_FIFO_DATA   = 0x09
REG_FIFO_LEVEL  = 0x0A
REG_BIT_FRAMING = 0x0D
REG_MODE        = 0x11
REG_TX_CONTROL  = 0x14
REG_TX_ASK      = 0x15
REG_T_MODE      = 0x2A
REG_T_PRESCALER = 0x2B
REG_T_RELOAD_H  = 0x2C
REG_T_RELOAD_L  = 0x2D
REG_VERSION     = 0x37

# PCD commands
CMD_IDLE       = 0x00
CMD_TRANSCEIVE = 0x0C
CMD_RESET      = 0x0F

# PICC commands
PICC_REQ_IDL  = 0x26
PICC_ANTICOLL = 0x93

# SPI address byte: read = (reg<<1)|0x80, write = (reg<<1)&0x7E
def read_reg(spi, reg):
    return spi.xfer2([(reg << 1) | 0x80, 0x00])[1]

def write_reg(spi, reg, val):
    spi.xfer2([(reg << 1) & 0x7E, val])

def set_bits(spi, reg, mask):
    write_reg(spi, reg, read_reg(spi, reg) | mask)

def clear_bits(spi, reg, mask):
    write_reg(spi, reg, read_reg(spi, reg) & ~mask)


def init(spi):
    GPIO.output(RST_PIN, GPIO.HIGH)
    write_reg(spi, REG_COMMAND, CMD_RESET)
    time.sleep(0.05)
    write_reg(spi, REG_T_MODE,      0x8D)
    write_reg(spi, REG_T_PRESCALER, 0x3E)
    write_reg(spi, REG_T_RELOAD_H,  0x00)
    write_reg(spi, REG_T_RELOAD_L,  0x1E)
    write_reg(spi, REG_TX_ASK,      0x40)
    write_reg(spi, REG_MODE,        0x3D)
    if not (read_reg(spi, REG_TX_CONTROL) & 0x03):
        set_bits(spi, REG_TX_CONTROL, 0x03)


def transceive(spi, data):
    write_reg(spi, REG_COMMAND, CMD_IDLE)
    write_reg(spi, REG_COM_IRQ, 0x7F)
    set_bits(spi, REG_FIFO_LEVEL, 0x80)     # flush FIFO
    for b in data:
        write_reg(spi, REG_FIFO_DATA, b)
    write_reg(spi, REG_COMMAND, CMD_TRANSCEIVE)
    set_bits(spi, REG_BIT_FRAMING, 0x80)    # start transmission

    deadline = time.monotonic() + 0.1
    while True:
        irq = read_reg(spi, REG_COM_IRQ)
        if irq & 0x30:                      # RxIRq or IdleIRq
            break
        if (irq & 0x01) or time.monotonic() > deadline:
            clear_bits(spi, REG_BIT_FRAMING, 0x80)
            return None
        time.sleep(0.001)

    clear_bits(spi, REG_BIT_FRAMING, 0x80)

    if read_reg(spi, REG_ERROR) & 0x1B:
        return None

    n = read_reg(spi, REG_FIFO_LEVEL)
    return [read_reg(spi, REG_FIFO_DATA) for _ in range(n)]


def request_card(spi):
    write_reg(spi, REG_BIT_FRAMING, 0x07)  # 7-bit frame for REQA
    result = transceive(spi, [PICC_REQ_IDL])
    return result is not None and len(result) == 2


def read_uid(spi):
    write_reg(spi, REG_BIT_FRAMING, 0x00)
    result = transceive(spi, [PICC_ANTICOLL, 0x20])
    if result is None or len(result) != 5:
        return None
    if result[0] ^ result[1] ^ result[2] ^ result[3] != result[4]:
        return None
    return result[:4]


def main():
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(RST_PIN, GPIO.OUT, initial=GPIO.LOW)

    spi = spidev.SpiDev()
    spi.open(SPI_BUS, SPI_DEV)
    spi.max_speed_hz = SPI_FREQ
    spi.mode = 0

    ver = read_reg(spi, REG_VERSION)
    print(f"RC522 chip version: 0x{ver:02X}", end="")
    if ver == 0x91:
        print(" (v1.0)")
    elif ver == 0x92:
        print(" (v2.0)")
    elif ver == 0x00 or ver == 0xFF:
        print(" — no response, check wiring")
        spi.close()
        GPIO.cleanup()
        return
    else:
        print(" (unexpected)")

    init(spi)
    print("Antenna on. Hold a card near the reader... (Ctrl+C to quit)\n")

    last_uid = None
    try:
        while True:
            if request_card(spi):
                uid = read_uid(spi)
                if uid and uid != last_uid:
                    print(f"UID: {' '.join(f'{b:02X}' for b in uid)}")
                    last_uid = uid
            else:
                last_uid = None
            time.sleep(0.05)
    except KeyboardInterrupt:
        print("\nDone.")
    finally:
        spi.close()
        GPIO.cleanup()


if __name__ == "__main__":
    main()
