#!/bin/bash
# 全エリアの求人モニタリングを順番に実行するスクリプト
# 毎朝 09:00 に LaunchAgent から自動実行される

PYTHON=/usr/bin/python3
SCRIPT=/Users/mitsuhashitomohiro/staffing_monitor/monitor.py
LOG=/Users/mitsuhashitomohiro/staffing_monitor/auto_run.log
REPO=/Users/mitsuhashitomohiro/staffing_monitor

echo "===== 自動実行開始: $(date '+%Y-%m-%d %H:%M:%S') =====" >> "$LOG"

# ── HEAD.lock 安全削除 ──────────────────────────────────────
# 前回のgitプロセスがクラッシュしてHEAD.lockが残留すると
# 以降のgit commit/pushが全て失敗し続ける問題への対策
LOCK_FILE="$REPO/.git/HEAD.lock"
if [ -f "$LOCK_FILE" ]; then
    LOCK_AGE=$(( $(date +%s) - $(stat -f %m "$LOCK_FILE" 2>/dev/null || stat -c %Y "$LOCK_FILE" 2>/dev/null) ))
    if [ "$LOCK_AGE" -gt 300 ]; then
        echo "⚠️  HEAD.lock検出（${LOCK_AGE}秒前に作成）→ 削除して続行" >> "$LOG"
        rm -f "$LOCK_FILE"
    else
        echo "⚠️  HEAD.lock検出（${LOCK_AGE}秒前 ← 5分以内のため保持）" >> "$LOG"
    fi
fi
# ────────────────────────────────────────────────────────────

# ── リモートの変更を取り込む ────────────────────────────────
# ここで取り込まないと、他所から push された時点でローカルが後ろに
# 取り残され、以降の git push が non-fast-forward で失敗し続ける。
# monitor.py がエリアごとに push するため、スクレイピング開始より前に
# 同期しておく必要がある。monitoring_report.html は data/ から再生成
# できる生成物なので、衝突時はローカル優先で解決し、後段の再生成で
# 最新状態に揃える。
echo "----- リモート同期開始: $(date '+%H:%M:%S') -----" >> "$LOG"
cd "$REPO" || exit 1
if git fetch origin main >> "$LOG" 2>&1; then
    if git merge --no-edit -X ours origin/main >> "$LOG" 2>&1; then
        echo "✅ リモートの変更を取り込みました" >> "$LOG"
    else
        echo "⚠️  マージ失敗 → 中止してローカルのまま続行（手動対応が必要）" >> "$LOG"
        git merge --abort >> "$LOG" 2>&1
    fi
else
    echo "⚠️  git fetch失敗（ネットワークエラー）→ ローカルのまま続行" >> "$LOG"
fi
echo "----- リモート同期完了: $(date '+%H:%M:%S') -----" >> "$LOG"
# ────────────────────────────────────────────────────────────

REGIONS=(
    "北海道"
    "宮城県"
    "埼玉県"
    "千葉県"
    "神奈川県"
    "東京都"
    "愛知県"
    "大阪府"
    "広島県"
    "福岡県"
)

for REGION in "${REGIONS[@]}"; do
    echo "----- $REGION 開始: $(date '+%H:%M:%S') -----" >> "$LOG"
    "$PYTHON" "$SCRIPT" "$REGION" >> "$LOG" 2>&1
    echo "----- $REGION 完了: $(date '+%H:%M:%S') -----" >> "$LOG"
    echo "" >> "$LOG"
done

echo "===== 全エリア完了: $(date '+%Y-%m-%d %H:%M:%S') =====" >> "$LOG"

# ── 健全性チェックと異常値の自動補正 ──────────────────────────
# HTML生成より前に実行し、補正結果がHTMLとコミットに載るようにする。
# 終了コード1は「人手での確認が必要」。処理自体は止めない
# （不完全でも当日分を記録し公開した方が、何も残らないより良い）
echo "----- 健全性チェック開始: $(date '+%H:%M:%S') -----" >> "$LOG"
if "$PYTHON" "$REPO/health_check.py" >> "$LOG" 2>&1; then
    echo "✅ 健全性チェック: 問題なし" >> "$LOG"
else
    echo "⚠️  健全性チェックが問題を検出（上のログを確認してください）" >> "$LOG"
fi
echo "----- 健全性チェック完了: $(date '+%H:%M:%S') -----" >> "$LOG"
# ────────────────────────────────────────────────────────────

# HTMLレポートを再生成（最新データを反映・全10エリア）
echo "----- HTMLレポート生成開始: $(date '+%H:%M:%S') -----" >> "$LOG"
"$PYTHON" /Users/mitsuhashitomohiro/staffing_monitor/build_html.py 北海道 宮城県 東京都 埼玉県 千葉県 神奈川県 愛知県 大阪府 広島県 福岡県 >> "$LOG" 2>&1
echo "----- HTMLレポート生成完了: $(date '+%H:%M:%S') -----" >> "$LOG"

# ── HEAD.lock 再チェック（各エリアのmonitor.pyが残す場合への備え） ──
if [ -f "$LOCK_FILE" ]; then
    echo "⚠️  最終プッシュ前にHEAD.lockを再検出 → 削除" >> "$LOG"
    rm -f "$LOCK_FILE"
fi

# 最終の10エリア版HTMLを GitHub Pages へ公開（monitor.py の個別pushを最終状態で上書き）
echo "----- GitHub最終プッシュ開始: $(date '+%H:%M:%S') -----" >> "$LOG"
cd "$REPO" || exit 1
DATE_STR=$(date '+%Y-%m-%d')
# data/ も含める。生成物(HTML)だけを追跡していると、HTMLの方が
# data/ より新しい状態になり、他環境で再生成すると日数が巻き戻る
git add -A data/ monitoring_report.html >> "$LOG" 2>&1
# 差分がある場合のみコミット（--allow-empty は使わない）
if ! git diff --cached --quiet; then
    if git commit -m "final 10-area update ${DATE_STR}" >> "$LOG" 2>&1; then
        if git push >> "$LOG" 2>&1; then
            echo "✅ 最終10エリア版をGitHubへプッシュしました" >> "$LOG"
        else
            echo "❌ git push失敗（ネットワークまたは認証エラー）" >> "$LOG"
        fi
    else
        echo "❌ git commit失敗（HEAD.lockまたはその他のエラー）" >> "$LOG"
    fi
else
    echo "ℹ️  HTMLに差分なし（すでに最新）" >> "$LOG"
fi
echo "----- GitHub最終プッシュ完了: $(date '+%H:%M:%S') -----" >> "$LOG"
