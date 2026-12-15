#!/bin/bash
# ============================================================
# TYM 内核日志落盘守护
#
# 解决什么问题:
#   /var/log 是内存盘, 系统整机卡死再长按电源后, 重启什么证据都没有。
#   这里把内核消息实时写进 eMMC(/storage/.config, ext4),
#   下次开机就能看到死前最后发生了什么:
#   GPU(mali)超时/复位、mmc IO 错误、hung task、OOM、各类内核告警。
#
# 设计要点:
#   1. 直接读 /dev/kmsg(阻塞读), 只依赖内核, 不依赖 journald/systemd
#   2. 每秒最多刷一次盘, 断电/死机最多丢最后 1 秒
#   3. 文件 1MB 轮转一份, 长期运行不会撑爆 eMMC
#   4. 开机写一行分隔, 标注本次启动的墙钟时间(内核时间戳是开机后的微秒)
# ============================================================

LOG=/storage/.config/tym-kernel.log
OLD=/storage/.config/tym-kernel.log.1
PIDF=/tmp/.tym-kernellog.pid
MAX_BYTES=1048576   # 1MB 轮转
ROTATE_CHECK=200    # 每 200 行检查一次文件大小

# 单实例:pid 残留或复用时按命令行核对
if [ -f "$PIDF" ]; then
  old=$(cat "$PIDF" 2>/dev/null)
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null && \
     tr '\0' ' ' < "/proc/$old/cmdline" 2>/dev/null | grep -q 'tym-kernellog'; then
    exit 0
  fi
fi
echo $$ > "$PIDF"
trap 'rm -f "$PIDF"' EXIT INT TERM

# 内核时间戳是"开机后的微秒",换算墙钟时间要减掉已运行时长
UP=$(cut -d. -f1 /proc/uptime 2>/dev/null)
BOOT_EPOCH=$(( $(date +%s) - ${UP:-0} ))
printf -v bootts '%(%F %T)T' "$BOOT_EPOCH"
printf '\n===== boot %s (epoch %s) =====\n' "$bootts" "$BOOT_EPOCH" >> "$LOG"
sync

count=0
last_sync=$SECONDS

# /dev/kmsg 是阻塞读:内核有新消息才返回,不会空转占 CPU
cat /dev/kmsg 2>/dev/null | while IFS= read -r line; do
  rest=${line#*,}          # 去掉优先级
  rest=${rest#*,}          # 去掉序号, 剩下 usec,flags;text
  usec=${rest%%,*}
  text=${line#*;}
  case "$usec" in
    ''|*[!0-9]*) usec=0 ;;
  esac
  # 内核时间戳是开机后的微秒,换算成墙钟时间,方便事后和日志对齐
  printf -v ts '%(%F %T)T' $((BOOT_EPOCH + usec / 1000000))
  printf '%s %s\n' "$ts" "$text" >> "$LOG"

  count=$((count+1))
  if [ $((SECONDS - last_sync)) -ge 1 ]; then
    sync
    last_sync=$SECONDS
  fi
  if [ $((count % ROTATE_CHECK)) -eq 0 ]; then
    if [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt "$MAX_BYTES" ]; then
      mv -f "$LOG" "$OLD" 2>/dev/null
      : > "$LOG"
      sync
    fi
  fi
done
