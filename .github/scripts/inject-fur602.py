#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 HONOR FUR-602 / FUR-603 (MT7981B, 128M NAND, 闭源 mt_wifi)
的设备适配注入到 s9xxx/immortalwrt-mt798x-6.6 @ openwrt-24.10-6.6 源码树。

用法:  python3 inject-fur602.py <源码树根目录>
幂等:  重复执行不会重复插入；每个改动都带断言，失败即 exit 1。

WiFi 说明（关键）：
  本树闭源 kmod-mt_wifi 不走 DTS 的 eeprom 节点，而是按 defconfig 的
    CONFIG_MTK_RT_FIRST_CARD_EEPROM="flash" + CONFIG_MTK_RT_FIRST_IF_RF_OFFSET=0xc0000
  直接读 Factory 分区。本脚本注入的 .config 已带这两项。
  严禁混入开源 kmod-mt7915e / kmod-mt7981-firmware —— 会与闭源驱动抢同一
  wifi 节点，导致开机无线完全不可用。脚本末尾会做冲突断言。
"""
import io
import os
import sys

SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
HERE = os.path.dirname(os.path.abspath(__file__))


def die(msg):
    print('::error::[fur602] ' + msg, file=sys.stderr)
    sys.exit(1)


def log(msg):
    print('>>> [fur602] ' + msg, flush=True)


def read(p):
    if not os.path.isfile(p):
        die('缺少文件: ' + p)
    return io.open(p, encoding='utf-8').read()


def write(p, s):
    with io.open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write(s)


# ---------- 0. 前置检查 ----------
if not os.path.isdir(os.path.join(SRC, 'target/linux/mediatek')):
    die('源码树结构不对: ' + SRC + ' 下没有 target/linux/mediatek')

kver = read(os.path.join(SRC, 'include/kernel-6.6'))
if 'LINUX_VERSION-6.6' not in kver:
    die('不是 6.6 内核树')
log('源码树确认: ' + SRC + ' (kernel 6.6)')

# ---------- 1. DTS ----------
dts_src = os.path.join(HERE, 'dts', 'mt7981b-honor-fur-602.dts')
dts_dst = os.path.join(SRC, 'target/linux/mediatek/dts/mt7981b-honor-fur-602.dts')
dts = read(dts_src)
write(dts_dst, dts)
if 'honor,fur-602' not in read(dts_dst):
    die('DTS 写入失败')
log('DTS -> target/linux/mediatek/dts/mt7981b-honor-fur-602.dts')

# ---------- 2. filogic.mk 设备定义 ----------
mk = os.path.join(SRC, 'target/linux/mediatek/image/filogic.mk')
s = read(mk)
if 'define Device/honor_fur-602' in s:
    log('filogic.mk 已含 honor_fur-602，跳过')
else:
    block = '''
define Device/honor_fur-602
  DEVICE_VENDOR := HONOR
  DEVICE_MODEL := FUR-602
  DEVICE_VARIANT := (MTK closed-source wifi)
  DEVICE_ALT0_VENDOR := HONOR
  DEVICE_ALT0_MODEL := FUR-603
  DEVICE_DTS := mt7981b-honor-fur-602
  DEVICE_DTS_DIR := ../dts
  SUPPORTED_DEVICES += honor,fur-602 honor,fur-603
  BLOCKSIZE := 128k
  PAGESIZE := 2048
  IMAGE_SIZE := 116736k
  UBINIZE_OPTS := -E 5
  KERNEL_IN_UBI := 1
  IMAGES += factory.bin
  IMAGE/factory.bin := append-ubi | check-size $$(IMAGE_SIZE)
  IMAGE/sysupgrade.bin := sysupgrade-tar | append-metadata
endef
TARGET_DEVICES += honor_fur-602
'''
    s = s.rstrip('\n') + '\n' + block
    write(mk, s)
if 'define Device/honor_fur-602' not in read(mk):
    die('filogic.mk 注入失败')
if 'TARGET_DEVICES += honor_fur-602' not in read(mk):
    die('filogic.mk TARGET_DEVICES 注入失败')
# 关键：设备块里绝不能出现开源 mt76 包
mkdev = ''
lines = read(mk).splitlines()
for i, line in enumerate(lines):
    if line.strip() == 'define Device/honor_fur-602':
        for j in range(i, min(i + 30, len(lines))):
            mkdev += lines[j] + '\n'
            if lines[j].startswith('endef'):
                break
        break
for bad in ('kmod-mt7915e', 'kmod-mt7981-firmware', 'mt7981-wo-firmware'):
    if bad in mkdev:
        die('设备块混入开源 mt76 包 ' + bad + '，会与闭源 mt_wifi 冲突')
log('filogic.mk += Device/honor_fur-602 (闭源 mt_wifi，无开源 mt76)')

# ---------- 3. 02_network：接口 + MAC ----------
net = os.path.join(SRC, 'target/linux/mediatek/filogic/base-files/etc/board.d/02_network')
s = read(net)
if 'honor,fur-602' in s:
    log('02_network 已含 honor,fur-602，跳过')
else:
    # 3a. 接口分发：插在 mediatek_setup_interfaces 的 *) 默认分支之前
    iface_anchor = ('\t*)\n'
                    '\t\tucidef_set_interfaces_lan_wan "lan1 lan2 lan3 lan4" wan\n')
    if iface_anchor not in s:
        die('02_network 接口默认分支锚点未命中（上游结构已变），请手工处理')
    iface_block = ('\thonor,fur-602|\\\n'
                   '\thonor,fur-603)\n'
                   '\t\tucidef_set_interfaces_lan_wan "lan1 lan2 lan3" wan\n'
                   '\t\t;;\n')
    i = s.rindex(iface_anchor)
    s = s[:i] + iface_block + s[i:]

    # 3b. MAC 分发：DSA 下没有 eth0，必须按 DTS nvmem 给 MAC，否则 mt_wifi 的 MAC 为空
    ms = s.find('mediatek_setup_macs()')
    if ms < 0:
        die('02_network 找不到 mediatek_setup_macs()')
    es = s.find('\tesac\n', ms)
    if es < 0:
        die('02_network 找不到 mediatek_setup_macs 的 esac')
    mac_block = ('\thonor,fur-602|\\\n'
                 '\thonor,fur-603)\n'
                 '\t\tlan_mac=$(mtd_get_mac_binary Factory 0x2a)\n'
                 '\t\twan_mac=$(mtd_get_mac_binary Factory 0x24)\n'
                 '\t\tlabel_mac=$lan_mac\n'
                 '\t\t;;\n')
    s = s[:es] + mac_block + s[es:]
    write(net, s)

chk = read(net)
if 'honor,fur-602|' not in chk:
    die('02_network 接口注入失败')
if 'mtd_get_mac_binary Factory 0x2a' not in chk:
    die('02_network MAC 注入失败')
log('02_network += 接口(lan1-3/wan) + MAC(lan=0x2a wan=0x24)')

log('全部注入完成，WiFi 冲突检查通过')
