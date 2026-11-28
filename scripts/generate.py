"""キーワードキューから記事を自動生成し、品質チェックを通ったものだけ content/posts に保存する。

使い方:
    python scripts/generate.py            # 本番（ANTHROPIC_API_KEY が必要）
    python scripts/generate.py --dry-run  # API を呼ばずにダミー記事で動作確認
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
import tomllib
from pathlib import Path

from pydantic import BaseModel, ValidationError

ROOT = Path(__file__).resolve().parent.parent
CONFIG = tomllib.loads((ROOT / "site.toml").read_text(encoding="utf-8"))
POSTS_DIR = ROOT / "content" / "posts"
KEYWORDS_CSV = ROOT / "keywords.csv"
JST = dt.timezone(dt.timedelta(hours=9))
GEN = CONFIG["generation"]
NICHE = CONFIG["niche"]
MODEL = os.environ.get("CLAUDE_MODEL") or GEN["model"]

# ---------- 予算管理 ----------
BUDGET = CONFIG["budget"]
BUDGET_USD = BUDGET["monthly_jpy"] / BUDGET["usd_jpy"]
SPEND_FILE = ROOT / "spend.json"
# 100万トークンあたりの料金（ドル）: (入力, 出力)。表にないモデルは高めの料金で計算する
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
}
DEFAULT_PRICE = (10.0, 50.0)


def month_key() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m")


def load_spend() -> dict:
    return json.loads(SPEND_FILE.read_text(encoding="utf-8")) if SPEND_FILE.exists() else {}


def spent_this_month() -> float:
    return load_spend().get(month_key(), 0.0)


def add_spend(usd: float) -> None:
    data = load_spend()
    data[month_key()] = round(data.get(month_key(), 0.0) + usd, 4)
    SPEND_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def budget_left() -> bool:
    spent = spent_this_month()
    ok = spent + BUDGET["reserve_usd"] <= BUDGET_USD
    if not ok:
        print(f"今月の予算に達しました（使用 ${spent:.2f} / 上限 ${BUDGET_USD:.2f} ≒ {BUDGET['monthly_jpy']}円）。記事作成をスキップします")
    return ok


# ---------- 出力スキーマ ----------
class Product(BaseModel):
    label: str          # 表示名（一般的な商品カテゴリ名、または確実に実在する定番商品名）
    search_query: str   # Amazon 検索に使う語句
    point: str          # どんな人に・なぜ向いているか（1〜2文）


class Article(BaseModel):
    title: str
    slug: str
    description: str
    tags: list[str]
    body_markdown: str
    products: list[Product]


class Review(BaseModel):
    passed: bool
    issues: list[str]
    revised_body_markdown: str


class KeywordIdeas(BaseModel):
    keywords: list[str]


# ---------- プロンプト ----------
WRITER_SYSTEM = f"""あなたは「{NICHE['theme']}」分野の、誠実で実用的な記事を書く編集者です。
読者は「{NICHE['reader']}」です。

# 記事の方針
- 検索した読者が「何を基準に、どれを選べばいいか」が分かる選び方ガイドを書く。
- 冒頭3行以内に結論（選ぶときに一番大事なこと）を書く。
- 構成の目安: 導入 → 結論 → 選び方のポイント → タイプ別・目的別のおすすめ → よくある失敗と注意点 → よくある質問 → まとめ。
- 見出しは Markdown の ## と ### を使う（# は使わない）。表が役に立つ場面では Markdown の表を使ってよい。
- 本文は日本語で {GEN['min_chars']} 字以上。水増しはせず、具体的な判断基準を書く。

# 商品の紹介
- products には 3〜6 件を入れる。本文の該当箇所に `[[product:1]]` のようにその行だけに書いて差し込む（番号は products の 1 始まり）。
- label は「ひらがな なぞり書きドリル（3〜4歳向け）」のような一般的なカテゴリ名にする。確実に実在すると言える定番商品以外の、具体的な商品名・型番・メーカー名は書かない。
- search_query は Amazon で検索して目的の商品群が出てくる語句にする。

# 絶対に守ること（守れない内容は書かない）
- 体験談をでっち上げない。「実際に使ってみた」「我が家では」「うちの子は」など、筆者が使ったように見える表現は禁止。
- 価格、セール、ポイント還元、星の数、レビュー件数、ランキング順位を書かない（変動するため）。
- 「No.1」「最安」「絶対」「必ず成績が上がる」などの断定や誇大表現をしない。
- 発達・学力・健康への効果を断定しない。根拠が一般的でない主張は書かない。
- 安全面（誤飲、対象年齢など）に触れる場合は、パッケージの対象年齢表示を確認するよう促す。
"""

REVIEWER_SYSTEM = """あなたはアフィリエイト記事の校閲者です。景品表示法（ステルスマーケティング規制・優良誤認）、
Amazonアソシエイト・プログラム規約、Google検索の品質ガイドラインの観点から記事をチェックします。

チェック項目:
1. 筆者の体験を装う表現（「使ってみた」「我が家」「うちの子」等）がないか
2. 価格・セール・星評価・レビュー件数・ランキングの記載がないか
3. 誇大表現や効果の断定（発達・学力・健康）がないか
4. 実在が疑わしい具体的な商品名・型番・メーカー名がないか
5. 事実として誤っている、または不確かな記述がないか
6. 読者の役に立つ具体的な判断基準があり、薄い内容や同じことの繰り返しになっていないか
7. [[product:N]] の差し込みが本文の流れに合っているか

問題があれば revised_body_markdown で直した本文を返す（[[product:N]] の記法は残す）。問題がなければ元の本文をそのまま返す。
直しても読者の役に立たない記事にしかならない場合だけ passed を false にする。issues には見つけた問題を短く列挙する。
"""


# ---------- 補助関数 ----------
def now_jst() -> dt.datetime:
    return dt.datetime.now(JST)


def load_keywords() -> list[dict]:
    with KEYWORDS_CSV.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_keywords(rows: list[dict]) -> None:
    with KEYWORDS_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["keyword", "status", "slug", "updated"])
        w.writeheader()
        w.writerows(rows)


def existing_posts() -> list[dict]:
    posts = []
    for p in sorted(POSTS_DIR.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        posts.append({"slug": d["slug"], "title": d["title"]})
    return posts


def clean_slug(raw: str, taken: set[str]) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", raw.lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:60].strip("-") or "post"
    base, n = s, 2
    while s in taken:
        s = f"{base}-{n}"
        n += 1
    return s


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}
SCHEMAS: dict[type[BaseModel], dict] = {
    Article: _obj({
        "title": _STR, "slug": _STR, "description": _STR, "tags": _STRS, "body_markdown": _STR,
        "products": {"type": "array", "items": _obj({"label": _STR, "search_query": _STR, "point": _STR})},
    }),
    Review: _obj({"passed": {"type": "boolean"}, "issues": _STRS, "revised_body_markdown": _STR}),
    KeywordIdeas: _obj({"keywords": _STRS}),
}


def call(client, system: str, user: str, schema: type[BaseModel], effort: str):
    """Claude を呼び、スキーマどおりの結果を返す。断られた・壊れた場合は None。"""
    params = dict(
        model=MODEL,
        max_tokens=32000,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": SCHEMAS[schema]}},
    )
    try:
        with client.beta.messages.stream(
            **params,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # 安全判定で断られたときは API 側で別モデルに切り替える
        ) as stream:
            resp = stream.get_final_message()
    except TypeError as e:  # SDK が fallbacks に未対応の場合は、使わずに呼び直す
        print(f"  (fallbacks なしで再実行: {e})")
        with client.messages.stream(**params) as stream:
            resp = stream.get_final_message()
    # 実際に使われたモデルの料金で費用を記録する（断られた場合も課金されうるので先に記録）
    pin, pout = PRICES.get(resp.model, DEFAULT_PRICE)
    usd = (resp.usage.input_tokens * pin + resp.usage.output_tokens * pout) / 1_000_000
    add_spend(usd)
    if resp.stop_reason == "refusal":
        print(f"  ! refusal: {getattr(resp.stop_details, 'category', None)}")
        return None
    if resp.stop_reason == "max_tokens":
        print("  ! max_tokens に達したため破棄")
        return None
    u = resp.usage
    print(f"  tokens in={u.input_tokens} out={u.output_tokens} 費用 ${usd:.3f}（今月 ${spent_this_month():.2f}）")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        return schema.model_validate_json(text)
    except ValidationError as e:
        print(f"  ! 出力の形式が不正: {e}")
        return None


# ---------- 本体 ----------
def refill_keywords(client, rows: list[dict]) -> None:
    pending = [r for r in rows if r["status"] == "pending"]
    if len(pending) >= GEN["refill_threshold"]:
        return
    print(f"キーワード補充（残り {len(pending)} 件）")
    known = "\n".join(r["keyword"] for r in rows)
    prompt = (
        f"「{NICHE['theme']}」のサイトで、次に書く記事の検索キーワードを {GEN['refill_count']} 個考えてください。\n"
        f"読者: {NICHE['reader']}\n"
        "条件: Amazonで買える商品の購入検討につながる、3〜5語のロングテールキーワード。"
        "大手サイトと正面から競合する1〜2語の広いキーワードは避ける。以下の既存キーワードと意味が重なるものは出さない。\n\n"
        f"既存キーワード:\n{known}"
    )
    ideas = call(client, "あなたはSEOに詳しい編集者です。", prompt, KeywordIdeas, "low")
    if not ideas:
        return
    seen = {r["keyword"].replace(" ", "") for r in rows}
    for kw in ideas.keywords:
        kw = " ".join(kw.split())
        if kw and kw.replace(" ", "") not in seen:
            rows.append({"keyword": kw, "status": "pending", "slug": "", "updated": ""})
            seen.add(kw.replace(" ", ""))


def write_one(client, keyword: str, posts: list[dict]) -> dict | None:
    others = "\n".join(f"- {p['title']}" for p in posts[-50:]) or "（まだありません）"
    prompt = (
        f"検索キーワード「{keyword}」で検索した読者のための記事を書いてください。\n"
        "slug はキーワードの意味を表す半角英小文字とハイフンだけの文字列（例: hiragana-drill-3sai）。\n"
        "title は32字前後でキーワードを自然に含める。description は検索結果に表示される100字前後の要約。\n"
        "tags は2〜4個の短い日本語。\n\n"
        f"このサイトの既存記事（内容が重複しないようにする）:\n{others}"
    )
    article: Article | None = call(client, WRITER_SYSTEM, prompt, Article, GEN.get("writer_effort", "medium"))
    if not article:
        return None

    review: Review | None = call(
        client,
        REVIEWER_SYSTEM,
        f"# 記事タイトル\n{article.title}\n\n# 紹介商品\n"
        + "\n".join(f"{i}. {p.label}（{p.point}）" for i, p in enumerate(article.products, 1))
        + f"\n\n# 本文\n{article.body_markdown}",
        Review,
        GEN.get("reviewer_effort", "medium"),
    )
    if not review:
        return None
    for issue in review.issues:
        print(f"  - 指摘: {issue}")
    if not review.passed:
        print("  × 品質チェック不合格")
        return None

    body = review.revised_body_markdown.strip()
    if len(body) < GEN["min_chars"] * 0.8:
        print(f"  × 本文が短すぎる（{len(body)}字）")
        return None
    return {
        "title": article.title.strip(),
        "slug": article.slug,
        "description": article.description.strip(),
        "tags": [t.strip() for t in article.tags if t.strip()][:4],
        "body_markdown": body,
        "products": [p.model_dump() for p in article.products],
        "keyword": keyword,
        "model": MODEL,
        "review_issues": review.issues,
    }


def dummy_article(keyword: str) -> dict:
    body = (
        f"{keyword}について、選ぶときに一番大事なのは対象年齢と続けやすさです。\n\n"
        "## 選び方のポイント\n\n" + ("お子さんの今の興味に合わせて選びましょう。" * 60) + "\n\n"
        "[[product:1]]\n\n## まとめ\n\nパッケージの対象年齢表示を確認しましょう。\n"
    )
    return {
        "title": f"【テスト】{keyword}",
        "slug": "test-" + str(abs(hash(keyword)) % 100000),
        "description": f"{keyword}の選び方をまとめたテスト記事です。",
        "tags": ["テスト"],
        "body_markdown": body,
        "products": [{"label": "テスト商品", "search_query": keyword, "point": "テスト用です。"}],
        "keyword": keyword,
        "model": "dry-run",
        "review_issues": [],
    }


STATUS_FILE = ROOT / "status.json"


def write_status(result: str, detail: str = "") -> None:
    """最後の実行結果を保存する（GitHub にコミットされるので、ログを見なくても原因が分かる）"""
    STATUS_FILE.write_text(json.dumps({
        "time": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "result": result,
        "detail": detail[:2000],
        "model": MODEL,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    try:
        code = run()
    except Exception as e:
        import traceback
        traceback.print_exc()
        write_status("error", f"{type(e).__name__}: {e}")
        return 1
    return code


def run() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="API を呼ばずにダミー記事を作る")
    ap.add_argument("-n", type=int, default=GEN["posts_per_run"], help="今回作る記事数")
    args = ap.parse_args()

    client = None
    if not args.dry_run:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print("ANTHROPIC_API_KEY が設定されていません", file=sys.stderr)
            write_status("error", "ANTHROPIC_API_KEY が設定されていません（GitHub の Secrets を確認）")
            return 1
        import anthropic
        client = anthropic.Anthropic(max_retries=4)

    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    rows = load_keywords()
    if client:
        print(f"今月の API 費用: ${spent_this_month():.2f} / 上限 ${BUDGET_USD:.2f}（{BUDGET['monthly_jpy']}円）")
        if not budget_left():
            write_status("budget", f"今月の予算に達したため停止（${spent_this_month():.2f}）")
            return 0
        refill_keywords(client, rows)
        save_keywords(rows)

    made = tried = 0
    for row in rows:
        if made >= args.n or tried >= args.n * 3:  # 不合格が続いても API を使いすぎない
            break
        if row["status"] != "pending":
            continue
        if client and not budget_left():
            break
        tried += 1
        print(f"▶ {row['keyword']}")
        posts = existing_posts()
        # API 障害などの例外は main() で記録して終了し、このキーワードは次回に持ち越す
        data = dummy_article(row["keyword"]) if args.dry_run else write_one(client, row["keyword"], posts)
        row["updated"] = now_jst().strftime("%Y-%m-%d")
        if not data:
            row["status"] = "failed"
            save_keywords(rows)
            continue
        data["slug"] = clean_slug(data["slug"], {p["slug"] for p in posts})
        data["date"] = now_jst().isoformat(timespec="seconds")
        (POSTS_DIR / f"{data['slug']}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        row["status"], row["slug"] = "done", data["slug"]
        save_keywords(rows)
        made += 1
        print(f"  ✓ 保存: content/posts/{data['slug']}.json")

    print(f"完了: {made} 件")
    if not args.dry_run:
        write_status("ok", f"作成 {made} 件 / 試行 {tried} 件 / 今月の費用 ${spent_this_month():.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
