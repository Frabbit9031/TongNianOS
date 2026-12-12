#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 ROCKNIX (https://github.com/ROCKNIX)
# Copyright (C) 2026 TongNianOS (https://github.com/Frabbit9031/TongNianOS)

. /etc/profile
set_kill set "commander"

sway_fullscreen "commander" &
gptokeyb -k commander --killsignal 15 &
cd /storage/.config/commander-baidupcs
exec ./commander --config ./commander.cfg
kill -9 "$(pidof gptokeyb)"
