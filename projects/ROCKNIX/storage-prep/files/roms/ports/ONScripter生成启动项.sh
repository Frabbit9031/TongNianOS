#!/bin/bash
# 为 /storage/roms/onscripter 下的 ONScripter 游戏自动生成 .ons 启动桩。
# .ons 内容不参与启动，只用于前端识别；但必须非空，否则扫描会跳过。

ROOT="/storage/roms/onscripter"
if [ ! -d "$ROOT" ]; then
    echo "目录不存在：$ROOT"
    exit 0
fi

created=0
existing=0
skipped=0

for dir in "$ROOT"/*/; do
    [ -d "$dir" ] || continue
    name=$(basename "$dir")

    if compgen -G "$dir*.ons" >/dev/null; then
        echo "[已有] $name"
        existing=$((existing + 1))
        continue
    fi

    if [ -f "$dir/0.txt" ] || [ -f "$dir/nscript.dat" ] || [ -f "$dir/arc.nsa" ]; then
        printf '%s\n' "$name" > "$dir/$name.ons"
        echo "[生成] $name"
        created=$((created + 1))
    else
        echo "[跳过] $name：不是 ONScripter 游戏目录"
        skipped=$((skipped + 1))
    fi
done

echo "----"
echo "完成：生成 $created 个，已有 $existing 个，跳过 $skipped 个"
echo "回到任意门后，到 设置 → 游戏设置 → 刷新游戏库 即可看到新游戏。"
