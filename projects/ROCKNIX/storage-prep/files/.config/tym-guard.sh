#!/bin/sh
# ============================================================
# TYM Guard —— 星露谷防卡死 / 防回档一体守护
#
# 用法:
#   tym-guard.sh boot     进游戏前的开局备份(一次性,立即返回)
#   tym-guard.sh daemon   常驻守护:5秒监控 + 卡死取证 + 存档快照 + 卡死自动退出
#
# 设计约束(非常重要):
#   1. 只读取 /proc 与存档文件,绝不调用游戏内部接口 → 与任何 Mod 零冲突
#   2. 快照写到 eMMC(.config/tym-autosnap),不写 FAT32 的 SD 卡;
#      断电时不会和存档一起被 FAT 弄坏
#   3. 每条日志写完立刻 sync 刷盘 → 即使整机瞬间卡死,也能留下死前 5 秒内的数据
#   4. 卡死判定依据"游戏主线程 CPU 时间是否停滞"(30 秒取证 / 90 秒自动退出),
#      另外持续 D(不可中断 IO)超时同样判死
#   5. 自动退出只结束游戏自己的进程树,不动 runemu/前端;
#      整机级死机(内核/GPU 锁死)本进程也跑不了,由 tym-kernellog.sh 取证
# ============================================================

CFG=/storage/.config
GAME=/storage/roms/ports/stardewvalleymainline
SAVES="$GAME/savedata/Saves"
SNAP="$CFG/tym-autosnap"
LOG="$CFG/tym-guard.log"
DUMPROOT="$CFG/tym-hang"
STATE="$CFG/.tym-guard.state"
SESSION="$CFG/.tym-session"

INTERVAL=${INTERVAL:-5}          # 监控间隔(秒)
SNAP_EVERY=${SNAP_EVERY:-120}    # 每 120 个循环 = 10 分钟做一次存档快照
HANG_AFTER=${HANG_AFTER:-6}      # 连续 6 次(30 秒)CPU 不增长 → 抓现场
AUTO_EXIT_AFTER=${AUTO_EXIT_AFTER:-18}   # 连续 18 次(90 秒)不增长 → 自动退出
DSTALL_EXIT=${DSTALL_EXIT:-12}   # 连续 12 次(60 秒)处于 D 状态 → 自动退出
LOAD_GRACE=${LOAD_GRACE:-120}    # 开局 120 秒内不自动退出(读档/加载 Mod 可能很慢)
IDLE_EXIT=${IDLE_EXIT:-10}       # 连续 10 次空闲(约 5 分钟)自行退出,避免僵死占锁
LOG_MAX_KB=${LOG_MAX_KB:-512}    # 日志超过 512KB 截断保留尾部(环形)
SNAP_KEEP=${SNAP_KEEP:-8}        # 定期快照保留份数
BOOT_KEEP=${BOOT_KEEP:-3}        # 开局备份保留份数

mkdir -p "$SNAP" "$DUMPROOT" 2>/dev/null

STARTED=$(date '+%F %T')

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

# 递归收集某进程的全部后代
# 注:/proc/<pid>/task/<tid>/children 在本机内核上不可靠(实测为空),
#     改为遍历 /proc/*/stat 取 ppid,只用 shell 内建,不 fork
children_of() {
  pp="$1"
  for f in /proc/[0-9]*/stat; do
    IFS= read -r line < "$f" 2>/dev/null || continue
    rest=${line##*) }            # 去掉 "pid (comm) ",comm 可能含空格和括号
    [ "$rest" = "$line" ] && continue
    set -- $rest                 # $1=state $2=ppid
    if [ "$2" = "$pp" ]; then
      t=${f#/proc/}
      printf '%s ' "${t%/stat}"
    fi
  done
}

descendants() {
  all="$1"; frontier="$1"
  while [ -n "$frontier" ]; do
    newf=""
    for p in $frontier; do
      for c in $(children_of "$p"); do
        case " $all " in *" $c "*) continue ;; esac
        newf="$newf $c"; all="$all $c"
      done
    done
    frontier="$newf"
  done
  echo "$all"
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

cleanup() {
  rm -f "$STATE" "$SESSION" 2>/dev/null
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

# 同一时刻只允许一个守护实例;pid 复用或残留时按命令行核对,避免新会话没守护
if [ -f "$STATE" ]; then
  old=$(cat "$STATE" 2>/dev/null)
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null && \
     tr '\0' ' ' < "/proc/$old/cmdline" 2>/dev/null | grep -q 'tym-guard'; then
    exit 0
  fi
fi
echo $$ > "$STATE"
trap cleanup EXIT INT TERM

# 上一轮没做完的取证目录直接丢弃,避免越积越多
rm -rf "$DUMPROOT/ongoing" 2>/dev/null

{
  echo "start=$STARTED"
  echo "guard=$$"
} > "$SESSION"
sync

last_ticks=-1
still=0
dstill=0
idle=0
loop=0
alive_loops=0
hang_dumping=0
last_snap=""

# 卡死处置:先留证 + 快照,再只结束游戏自己的进程树
auto_exit() {
  reason="$1"
  ts=$(date '+%F %T')
  do_copy "$SNAP/auto-exit-$(date +%Y%m%d-%H%M%S)"
  prune "$SNAP" "auto-exit-" 4
  tree=$(descendants "$pid")
  echo "$ts AUTO_EXIT reason=$reason pid=$pid still=$still dstill=$dstill tree=$tree" >> "$LOG"
  for p in $tree; do kill -TERM "$p" 2>/dev/null; done
  n=0
  while [ "$n" -lt 6 ]; do
    alive=""
    for p in $tree; do
      st=$(proc_state "$p")
      [ -n "$st" ] && [ "$st" != "Z" ] && alive="$alive $p"
    done
    [ -z "$alive" ] && break
    sleep 0.5
    n=$((n+1))
  done
  for p in $alive; do
    echo "$ts AUTO_EXIT 强制结束 pid=$p" >> "$LOG"
    kill -KILL "$p" 2>/dev/null
  done
  sync
  echo "$ts AUTO_EXIT done" >> "$LOG"
  sync
  exit 0
}

while true; do
  ts=$(date '+%F %T')
  pid=$(game_pid)

  # 游戏未运行:低频心跳,几乎不占资源
  if [ -z "$pid" ]; then
    echo "$ts idle" >> "$LOG"
    sync
    last_ticks=-1; still=0; dstill=0; hang_dumping=0
    idle=$((idle+1))
    # 长时间没人认领说明本实例已失去意义(父脚本异常退出),自行结束释放锁
    [ "$idle" -ge "$IDLE_EXIT" ] && exit 0
    # 开局阶段(前 1 分钟)加密采样,避免游戏刚起来就卡死时错过
    if [ "$idle" -le 12 ]; then sleep 5; else sleep 30; fi
    continue
  fi
  idle=0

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

  # --- 持续 D 状态(卡在 IO 上)也算卡死 ---
  if [ "$state" = "D" ]; then
    dstill=$((dstill+1))
  else
    dstill=0
  fi

  if [ "$still" -ge "$HANG_AFTER" ]; then
    # 疑似卡死:立刻抓现场(只读 /proc,不影响游戏)
    if [ "$hang_dumping" = "1" ]; then
      hd="$DUMPROOT/ongoing"
    else
      hd="$DUMPROOT/hang-$(date +%Y%m%d-%H%M%S)"
      prune "$DUMPROOT" "hang-" 5
    fi
    mkdir -p "$hd" 2>/dev/null
    {
      echo "time=$ts"
      echo "pid=$pid state=$state ticks=$ticks still=${still}x${INTERVAL}s dstill=${dstill}x${INTERVAL}s"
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
    tail -c 262144 "$LOG" > "$hd/guard-log.txt" 2>/dev/null
    tail -c 262144 "$CFG/tym-kernel.log" > "$hd/kernel-log.txt" 2>/dev/null
    # 卡住时的画面留一张,用来区分“画面冻住但进程还在跑”和“进程真的停了”
    if command -v grim >/dev/null 2>&1; then
      out=$(/usr/bin/wlr-randr 2>/dev/null | awk 'NR==1{print $1}')
      [ -n "$out" ] && timeout 5 grim -o "$out" "$hd/screen.png" 2>/dev/null
    fi
    sync
    hang_dumping=1
    echo "$ts HANG_SUSPECT still=$still dstill=$dstill dump=$hd" >> "$LOG"
    sync
  fi

  # --- 判定确认卡死:自动退出回前端(开局加载期不干预) ---
  alive_loops=$((alive_loops+1))
  if [ "$still" -ge "$AUTO_EXIT_AFTER" ] || [ "$dstill" -ge "$DSTALL_EXIT" ]; then
    if [ $((alive_loops*INTERVAL)) -ge "$LOAD_GRACE" ]; then
      auto_exit "cpu_stalled=${still}x${INTERVAL}s,dstall=${dstill}x${INTERVAL}s"
    fi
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
