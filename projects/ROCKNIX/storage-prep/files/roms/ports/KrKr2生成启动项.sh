#!/bin/bash
# KrKr2 启动项生成器
# 放置位置：/storage/roms/ports/KrKr2生成启动项.sh
# 用法：在任意门 Ports 里点一次；或 SSH 执行 bash /storage/roms/ports/KrKr2生成启动项.sh
# 作用：为 /storage/roms/krkr2 下缺少 .kr2 启动桩的游戏自动补一个，
#       补完后游戏会出现在任意门的 KrKr2 平台列表中。
# 规则：优先 data.xp3；只有一个 xp3 时用它；同名 xp3 用空桩；已有 .kr2 不覆盖。

BASE="/storage/roms/krkr2"
made=0
kept=0
skipped=0

if [ ! -d "$BASE" ]; then
  echo "未找到 $BASE"
  exit 1
fi

for item in "$BASE"/*; do
  [ -e "$item" ] || continue
  base="$(basename "$item")"

  if [ -d "$item" ]; then
    # 已有任意 .kr2 就视为已配置
    existing=$(find "$item" -maxdepth 1 -type f -iname '*.kr2' | head -n 1)
    if [ -n "$existing" ]; then
      echo "[已有] $base"
      kept=$((kept + 1))
      continue
    fi

    # 收集目录顶层的 xp3 文件（忽略大小写）
    xp3_list=()
    while IFS= read -r f; do
      [ -n "$f" ] && xp3_list+=("$f")
    done < <(find "$item" -maxdepth 1 -type f -iname '*.xp3' | LC_ALL=C sort)

    count=${#xp3_list[@]}
    target=""

    if [ "$count" -eq 0 ]; then
      echo "[跳过] $base：目录里没有 .xp3"
      skipped=$((skipped + 1))
      continue
    fi

    # 优先 data.xp3
    for f in "${xp3_list[@]}"; do
      name="$(basename "$f")"
      case "${name,,}" in
        data.xp3) target="$name"; break ;;
      esac
    done

    if [ -z "$target" ]; then
      if [ "$count" -eq 1 ]; then
        target="$(basename "${xp3_list[0]}")"
      elif [ -f "$item/$base.xp3" ]; then
        target=""   # 隐式规则：空桩启动同名 xp3
      else
        echo "[跳过] $base：有 $count 个 xp3，无法判断启动哪个，请手动建 .kr2"
        skipped=$((skipped + 1))
        continue
      fi
    fi

    printf '%s\n' "$target" > "$item/$base.kr2"
    if [ -n "$target" ]; then
      echo "[生成] $base.kr2 -> $target"
    else
      echo "[生成] $base.kr2（隐式 $base.xp3）"
    fi
    made=$((made + 1))

  elif [ -f "$item" ]; then
    # 直接放在 krkr2 根目录的 xp3 文件
    case "${base,,}" in
      *.xp3)
        stem="${base%.*}"
        if [ -e "$BASE/$stem.kr2" ] || [ -e "$BASE/$stem.KR2" ]; then
          echo "[已有] $stem.kr2"
          kept=$((kept + 1))
        else
          : > "$BASE/$stem.kr2"
          echo "[生成] $stem.kr2（隐式 $stem.xp3）"
          made=$((made + 1))
        fi
        ;;
    esac
  fi
done

echo "----"
echo "完成：生成 $made 个，已有 $kept 个，跳过 $skipped 个"
echo "回到任意门后，到 设置 → 游戏设置 → 刷新游戏库 即可看到新游戏。"
