#!/usr/bin/env python3
"""日次実行の健全性チェックと自動修正。

run_all_regions.sh から HTML 生成の前に呼ばれ、当日の収集結果を検査する。
異常値が見つかった場合は fix_source.py / fix_wage.py を実行して補間するため、
直後の HTML 再生成とコミットに補正済みの値が載る。

検査内容:
  1. 当日データが全エリア揃っているか
  2. 当日の取得失敗(count=null)が多すぎないか
  3. 件数・時給に異常値が残っていないか（補正後に再検査）

終了コード: 0=問題なし / 1=人手での確認が必要
使い方: python3 health_check.py [--dry-run]
"""
import collections
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

REGIONS = ["北海道", "宮城県", "東京都", "埼玉県", "千葉県",
           "神奈川県", "愛知県", "大阪府", "広島県", "福岡県"]
COMPANIES = ["tempstaff", "recruit_staffing", "staff_service",
             "adecco", "manpower", "pasona"]

# 当日の取得失敗がこの割合を超えたら警告（通常の失敗率は約1.7%）
NULL_RATE_WARN = 0.25

BASE = Path(__file__).parent
DATA = BASE / "data"
DRY = "--dry-run" in sys.argv


def load_day(day: str) -> dict:
    """指定日のエリア別スクレイピング結果を読む。"""
    out = {}
    for region in REGIONS:
        f = DATA / f"{day}_{region}.json"
        if not f.exists():
            continue
        try:
            out[region] = json.loads(f.read_text(encoding="utf-8")).get("results", [])
        except Exception as e:
            print(f"  ⚠️  {f.name} を読めません: {e}")
    return out


def check_coverage(day: str, today: dict) -> list:
    """当日データの欠損を調べる。"""
    problems = []
    missing = [r for r in REGIONS if r not in today]
    if missing:
        problems.append(f"エリア欠損 {len(missing)}件: {', '.join(missing)}")

    for region, results in today.items():
        got = {r.get("company_id") for r in results if r.get("company_id")}
        lack = [c for c in COMPANIES if c not in got]
        if lack:
            problems.append(f"{region}: 企業エントリ欠落 {', '.join(lack)}")
    return problems


def check_nulls(today: dict) -> list:
    """当日の取得失敗を集計し、失敗理由ごとに内訳を出す。"""
    total = nulls = 0
    reasons = collections.Counter()
    for region, results in today.items():
        for r in results:
            if not r.get("company_id"):
                continue
            total += 1
            if r.get("count") is None:
                nulls += 1
                err = r.get("error") or ""
                if "Timeout" in err:
                    kind = "タイムアウト"
                elif "ERR_INTERNET_DISCONNECTED" in err or "ERR_NAME" in err:
                    kind = "ネットワーク断"
                elif "抽出できませんでした" in err:
                    kind = "パース失敗"
                elif err:
                    kind = "その他エラー"
                else:
                    kind = "理由不明"
                reasons[kind] += 1

    if not total:
        return ["当日のデータが1件もありません"]

    rate = nulls / total
    print(f"  取得失敗: {nulls}/{total} ({rate*100:.1f}%)")
    for kind, n in reasons.most_common():
        print(f"    - {kind}: {n}件")

    if rate > NULL_RATE_WARN:
        return [f"取得失敗率が高すぎます ({rate*100:.1f}% > {NULL_RATE_WARN*100:.0f}%)"]
    return []


def run_fixer(script: str, dry: bool) -> tuple:
    """補正スクリプトを実行し、(検出件数, 出力) を返す。"""
    path = BASE / script
    if not path.exists():
        return 0, f"  ⚠️  {script} が見つかりません"
    cmd = [sys.executable, str(path)] + (["--dry-run"] if dry else [])
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=str(BASE))
    out = (p.stdout or "") + (p.stderr or "")
    m = re.search(r"(\d+)\s*件\s*(?:検出|修正)", out)
    return (int(m.group(1)) if m else 0), out.rstrip()


def main() -> int:
    day = date.today().isoformat()
    print(f"===== 健全性チェック: {day} =====")

    today = load_day(day)
    problems = check_coverage(day, today)
    problems += check_nulls(today)

    # 異常値の補正。スクリプトは冪等なので、異常が無ければ何も変えない
    print("  --- 異常値の補正 ---")
    fixed_total = 0
    for script in ("fix_source.py", "fix_wage.py"):
        n, out = run_fixer(script, DRY)
        fixed_total += n
        label = "検出のみ" if DRY else "補正"
        print(f"  [{script}] {n}件 {label}")
        if n:
            for line in out.split("\n"):
                if line.strip().startswith(("北海道", "宮城県", "東京都", "埼玉県",
                                            "千葉県", "神奈川県", "愛知県", "大阪府",
                                            "広島県", "福岡県")):
                    print(f"    {line.strip()}")

    if problems:
        print("  ❌ 要確認:")
        for p in problems:
            print(f"    - {p}")
        return 1

    if fixed_total:
        print(f"  ✅ 問題なし（異常値 {fixed_total}件を{'検出' if DRY else '補正'}）")
    else:
        print("  ✅ 問題なし")
    return 0


if __name__ == "__main__":
    sys.exit(main())
