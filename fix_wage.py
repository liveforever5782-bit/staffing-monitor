#!/usr/bin/env python3
"""data/*.json の平均時給(avg_wage)のスクレイピング異常値を検出し、前後の正常日の平均で補間する。

avg_wage は掲載求人の中央値なので、掲載数が多ければ日次でそれほど動かない。
長期的な相場変動を誤検出しないよう、固定の全期間中央値ではなく
「前後7日のローカル中央値」を基準に乖離を測る。

判定（すべて満たす場合のみ異常）:
  1. 前後7日(自分を除く)の中央値から 12% 以上の乖離
  2. 掲載数 >= 100（少数サンプルによる自然な揺れを除外）
連続した異常日は、前後の「正常な」直近日を探して補間する。

使い方: python3 fix_wage.py --dry-run   /   python3 fix_wage.py
"""
import json, re, sys, collections, statistics
from pathlib import Path

DRY = "--dry-run" in sys.argv
THRESH, MIN_COUNT, WIN = 0.12, 100, 7

data_dir = Path(__file__).parent / "data"
if not data_dir.is_dir():
    print("data/ が見つかりません"); sys.exit(1)

series = collections.defaultdict(lambda: collections.defaultdict(list))
for f in sorted(data_dir.glob("*.json")):
    m = re.match(r"(\d{4}-\d{2}-\d{2})_(.+)\.json$", f.name)
    if not m:
        continue
    try:
        obj = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        print(f"  [skip] JSON 読込失敗: {f.name}"); continue
    for r in obj.get("results", []):
        if r.get("company_id"):
            series[m.group(2)][r["company_id"]].append((m.group(1), f, r))

edits = collections.defaultdict(list)
for region, cos in series.items():
    for co, rows in cos.items():
        rows.sort(key=lambda x: x[0])
        n = len(rows)
        if n < 15:
            continue
        bad = [False] * n
        for i, (dt, _, r) in enumerate(rows):
            w, c = r.get("avg_wage"), r.get("count")
            if w is None or not c or c < MIN_COUNT:
                continue
            near = [rows[j][2].get("avg_wage") for j in range(max(0, i-WIN), min(n, i+WIN+1))
                    if j != i and rows[j][2].get("avg_wage")]
            if len(near) < 5:
                continue
            ref = statistics.median(near)
            if ref and abs(w - ref) / ref >= THRESH:
                bad[i] = True
        for i, (dt, path, r) in enumerate(rows):
            if not bad[i]:
                continue
            prev = next((rows[j][2].get("avg_wage") for j in range(i-1, -1, -1)
                         if not bad[j] and rows[j][2].get("avg_wage")), None)
            nxt = next((rows[j][2].get("avg_wage") for j in range(i+1, n)
                        if not bad[j] and rows[j][2].get("avg_wage")), None)
            if prev is None or nxt is None:
                continue
            edits[path].append((co, r.get("avg_wage"), round((prev + nxt) / 2), region, dt, r.get("count")))

if not edits:
    print("時給の異常値は見つかりませんでした。"); sys.exit(0)

total = 0
for path in sorted(edits):
    obj = json.loads(path.read_text(encoding="utf-8"))
    for co, old_w, new_w, region, dt, cnt in edits[path]:
        for r in obj["results"]:
            if r.get("company_id") == co:
                r["avg_wage"] = new_w
                r["note"] = "時給が異常値のため前後日から補間"
        print(f"  {region:6s}{co:18s}{dt}: ¥{old_w} -> ¥{new_w}  (掲載{cnt})")
        total += 1
    if not DRY:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

print(f"\n{total} 件 " + ("検出（--dry-run のため未変更）" if DRY else "修正しました"))
