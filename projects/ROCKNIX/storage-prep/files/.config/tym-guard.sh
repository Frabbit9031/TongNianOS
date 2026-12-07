#!/bin/sh
# ============================================================
# TYM Guard —— 星露谷防卡死 / 防回档一体守护
#
# 用法:
#   tym-guard.sh boot     进游戏前的开局备份(一次性,立即返回)
#   tym-guard.sh daemon   常驻守护:5秒监控 + 卡死取证 + 10分钟存档快照
#
# 设计约束(非常重要):
#   1. 只读取 /proc 与存档文件,绝不调用游戏内部接口 → 与任何 Mod 零冲突
#   2. 定期快照写入独立目录 .tym-autosnap,不触碰 SaveBackup Mod 的 .tym-save-backups
#   3. 每条日志写完立刻 sync 刷盘 → 即使整机瞬间卡死,也能留下死前 5 秒内的数据
#   4. 卡死判定依据"游戏主进程 CPU 时间是否停滞",停滞 30 秒即抓取完整现场
# ============================================================

CFG=/storage/.config
GAME=/storage/roms/ports/stardewvalleymainline
SAVES="$GAME/savedata/Saves"
SNAP="$GAME/.tym-autosnap"
LOG="$CFG/tym-guard.log"
DUMPROOT="$CFG/tym-hang"
STATE="$CFG/.tym-guard.state"

INTERVAL=5          # 监控间隔(秒)
SNAP_EVERY=120      # 每 120 个循环 = 10 分钟做一次存档快照
HANG_AFTER=6        # 连续 6 次(30 秒)CPU 不增长判定为卡死
LOG_MAX_KB=512      # 日志超过 512KB 截断保留尾部(环形)
SNAP_KEEP=20        # 定期快照保留份数
BOOT_KEEP=5         # 开局备份保留份数

mkdir -p "$SNAP" "$DUMPROOT" 2>/dev/null

# ---------- 工具函数 ----------

game_pid() {
  p=$(pgrep -f "StardewModdingAPI.dll" 2>/dev/null | head -1)
  [ -z "$p" ] && p=$(pgrep -f "Stardew Valley.dll" 2>/dev/null | head -1)
  echo "$p"
}

# 用 sed 去掉 pid 与 comm(comm 可能含空格/括号),剩余字段自 state 起为第 1 列
# 因此 utime=第12列, stime=第13列, state=第1列
proc_ticks() {
  # 只看游戏主线程，避免画面冻结后音频等后台线程仍活动而漏报
  sed -n 's/^[0-9]* (.*) //p' "/proc/$1/task/$1/stat" 2>/dev/null | awk '{print $12+$13}'
}

proc_state() {
  sed -n 's/^[0-9]* (.*) //p' "/proc/$1/stat" 2>/dev/null | awk '{print $1}'
}

# 复制当前所有存档到指定目录(只取正式档与 SaveGameInfo,不含 _old/.broken)
do_copy() {
  dst="$1"
  mkdir -p "$dst" 2>/dev/null || return 1
  for d in "$SAVES"/*/; do
    [ -d "$d" ] || continue
    base=$(basename "$d")
    mkdir -p "$dst/$base" 2>/dev/null
    for f in "$d$base" "$d/SaveGameInfo"; do
      [ -f "$f" ] && cp -p "$f" "$dst/$base/" 2>/dev/null
    done
  done
  sync
}

# 只保留最新 N 份
prune() {
  parent="$1"; prefix="$2"; keep="$3"
  cnt=$(ls -1d "$parent/$prefix"* 2>/dev/null | wc -l)
  [ "$cnt" -gt "$keep" ] || return 0
  ls -1d "$parent/$prefix"* 2>/dev/null | sort | head -n $((cnt - keep)) | while read -r old; do
    rm -rf "$old" 2>/dev/null
  done
}

# ---------- boot: 进游戏前的开局备份 ----------
if [ "$1" = "boot" ]; then
  dst="$SNAP/boot-$(date +%Y%m%d-%H%M%S)"
  do_copy "$dst"
  prune "$SNAP" "boot-" "$BOOT_KEEP"
  echo "$(date '+%F %T') boot backup -> $dst" >> "$LOG"
  sync
  exit 0
fi

# ---------- daemon ----------
if [ "$1" != "daemon" ]; then
  echo "usage: $0 boot|daemon"
  exit 2
fi

# 同一时刻只允许一个守护实例,避免重复启动
if [ -f "$STATE" ] && kill -0 "$(cat "$STATE" 2>/dev/null)" 2>/dev/null; then
  exit 0
fi
echo $$ > "$STATE"

last_ticks=-1
still=0
loop=0
hang_dumping=0
last_snap=""

while true; do
  ts=$(date '+%F %T')
  pid=$(game_pid)

  # 游戏未运行:低频心跳,几乎不占资源
  if [ -z "$pid" ]; then
    echo "$ts idle" >> "$LOG"
    sync
    last_ticks=-1; still=0; hang_dumping=0
    sleep 30
    continue
  fi

  # --- 采集 ---
  ticks=$(proc_ticks "$pid")
  state=$(proc_state "$pid")
  rss=$(awk '/^VmRSS:/{print $2}' "/proc/$pid/status" 2>/dev/null)
  fds=$(ls "/proc/$pid/fd" 2>/dev/null | wc -l)
  avail=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo 2>/dev/null)
  load=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null)
  temp=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null)

  echo "$ts pid=$pid st=$state rss=${rss}k fd=$fds avail=${avail}k load=$load t=$temp ticks=$ticks" >> "$LOG"

  # --- 卡死检测:主进程 CPU 时间停滞 ---
  if [ -n "$ticks" ] && [ "$ticks" = "$last_ticks" ]; then
    still=$((still+1))
  else
    still=0
    hang_dumping=0
  fi
  last_ticks=$ticks

  if [ "$still" -ge "$HANG_AFTER" ]; then
    # 疑似卡死:立刻抓现场(只读 /proc,不影响游戏)
    if [ "$hang_dumping" = "1" ]; then
      hd="$DUMPROOT/ongoing"
    else
      hd="$DUMPROOT/hang-$(date +%Y%m%d-%H%M%S)"
    fi
    mkdir -p "$hd" 2>/dev/null
    {
      echo "time=$ts"
      echo "pid=$pid state=$state ticks=$ticks still=${still}x${INTERVAL}s"
      echo "loadavg: $(cat /proc/loadavg 2>/dev/null)"
      echo "--- meminfo ---"
      grep -E '^(MemTotal|MemAvailable|MemFree|Cached):' /proc/meminfo
      echo "--- 主进程 status ---"
      cat "/proc/$pid/status" 2>/dev/null
      echo "--- 主线程 wchan(在等什么) ---"
      cat "/proc/$pid/wchan" 2>/dev/null; echo
      echo "--- 主进程 io ---"
      cat "/proc/$pid/io" 2>/dev/null
      echo "--- 每个线程的状态与等待点(D=IO阻塞) ---"
      for t in /proc/$pid/task/*; do
        tid=$(basename "$t")
        echo "tid=$tid state=$(proc_state "$tid") wchan=$(cat "$t/wchan" 2>/dev/null)"
      done
      echo "--- fd 列表 ---"
      ls -l "/proc/$pid/fd" 2>/dev/null
      echo "--- dmesg 尾部 ---"
      dmesg 2>/dev/null | tail -40
    } > "$hd/dump.txt" 2>&1
    tail -60 "$CFG/StardewValley/ErrorLogs/SMAPI-latest.txt" > "$hd/smapi-tail.txt" 2>/dev/null
    cp "$LOG" "$hd/guard-log.txt" 2>/dev/null
    sync
    hang_dumping=1
    echo "$ts HANG_SUSPECT still=$still dump=$hd" >> "$LOG"
    sync
  fi

  # --- 环形日志 ---
  sz=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
  if [ "${sz:-0}" -gt $((LOG_MAX_KB*1024)) ]; then
    tail -c $((LOG_MAX_KB*512)) "$LOG" > "$LOG.tmp" 2>/dev/null && mv "$LOG.tmp" "$LOG"
  fi

  # --- 每 10 分钟存档快照(仅在存档发生变化时) ---
  loop=$((loop+1))
  if [ "$loop" -ge "$SNAP_EVERY" ]; then
    loop=0
    cur=$(stat -c %Y "$SAVES"/*/SaveGameInfo 2>/dev/null | md5sum)
    if [ -n "$cur" ] && [ "$cur" != "$last_snap" ]; then
      do_copy "$SNAP/auto-$(date +%Y%m%d-%H%M%S)"
      prune "$SNAP" "auto-" "$SNAP_KEEP"
      last_snap="$cur"
      echo "$ts snapshot done" >> "$LOG"
      sync
    fi
  fi

  sync
  sleep $INTERVAL
done
