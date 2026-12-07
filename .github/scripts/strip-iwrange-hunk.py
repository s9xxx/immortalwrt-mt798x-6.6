#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回退 patches/014-fix-iwrange.patch 中 ap_ioctl.c 的 SIOCGIWRANGE hunk。

老基线 0be8d769 的闭源 mt_wifi 在 CONFIG_MT_AP_SUPPORT 打开后编译 ap_ioctl.c，
补丁 014 的 SIOCGIWRANGE hunk 引用 STA 侧符号
  CHANNEL_CTRL / PRTMP_ADAPTER / hc_get_channel_ctrl /
  wlan_operate_get_ch_band / RTMP_MapChannelID2KHZ
这些在 AP 编译单元不可见，导致 unknown type / implicit declaration（-Werror）。
本脚本只删除该 hunk，保留 ap_ioctl.c 的日志格式 hunk 和 ap_cfg.c 的 countrycode hunk。
幂等：目标 hunk 不存在时直接退出 0。
"""
import io
import sys

MARK = 'CHANNEL_CTRL *pChCtrl'

p = sys.argv[1]
lines = io.open(p, encoding='utf-8', errors='surrogateescape').read().splitlines(keepends=True)

# 前置行（第一个 --- a/ 之前）
i = 0
out = []
while i < len(lines) and not lines[i].startswith('--- a/'):
    out.append(lines[i]); i += 1

removed = False
while i < len(lines):
    # 取一个文件段：--- a/ + +++ b/ + 若干 hunk（到下一个 --- a/ 为止）
    seg_start = i
    hdr = []
    while i < len(lines) and i < seg_start + 2:
        hdr.append(lines[i]); i += 1
    body = []
    while i < len(lines) and not lines[i].startswith('--- a/'):
        body.append(lines[i]); i += 1

    is_ap_ioctl = any('ap_ioctl.c' in x for x in hdr)
    if is_ap_ioctl and any(MARK in x for x in body):
        # 按 @@ 切 hunk，删除含目标符号的那个
        hunks, cur = [], []
        for ln in body:
            if ln.startswith('@@ ') and cur:
                hunks.append(cur); cur = []
            cur.append(ln)
        if cur:
            hunks.append(cur)
        kept = [h for h in hunks if not any(MARK in x for x in h)]
        if len(kept) != len(hunks):
            removed = True
        if kept:
            out.extend(hdr)
            for h in kept:
                out.extend(h)
    else:
        out.extend(hdr)
        out.extend(body)

if removed:
    io.open(p, 'w', encoding='utf-8', newline='', errors='surrogateescape').write(''.join(out))
    print('>>> [fur602] 014-fix-iwrange.patch: removed ap_ioctl.c SIOCGIWRANGE hunk')
else:
    print('>>> [fur602] 014-fix-iwrange.patch: no target hunk (idempotent skip)')
