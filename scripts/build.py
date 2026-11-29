"""content/posts/*.json から静的サイトを _site/ に書き出す。"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import shutil
import tomllib
from pathlib import Path
from urllib.parse import quote_plus, urlparse

import markdown

ROOT = Path(__file__).resolve().parent.parent
CONFIG = tomllib.loads((ROOT / "site.toml").read_text(encoding="utf-8"))
SITE = CONFIG["site"]
OUT = ROOT / "_site"
POSTS_DIR = ROOT / "content" / "posts"

BASE_URL = (os.environ.get("SITE_URL") or SITE["base_url"]).rstrip("/")
ROOT_PATH = urlparse(BASE_URL).path.rstrip("/")  # 例: /affiliate-auto
TAG = os.environ.get("AMAZON_TAG") or CONFIG["amazon"]["tag"]
AMAZON = CONFIG["amazon"]["domain"]
NAME = SITE["name"]
E = html.escape

PR_NOTICE = "本記事はプロモーション（Amazonアソシエイト）を含みます。"
ASSOCIATE_STATEMENT = f"Amazonのアソシエイトとして、{NAME}は適格販売により収入を得ています。"


def url(path: str) -> str:
    return f"{ROOT_PATH}/{path.lstrip('/')}"


def amazon_link(query: str) -> str:
    return f"https://{AMAZON}/s?k={quote_plus(query)}&tag={quote_plus(TAG)}"


def product_box(n: int, p: dict) -> str:
    return (
        '<div class="product">'
        f'<div class="product-label"><span class="num">{n}</span>{E(p["label"])}</div>'
        f'<p>{E(p["point"])}</p>'
        f'<a class="btn" href="{E(amazon_link(p["search_query"]))}" target="_blank" rel="sponsored noopener">'
        "Amazonで探す</a></div>"
    )


def render_body(post: dict) -> str:
    products = post.get("products", [])

    def repl(m: re.Match) -> str:
        i = int(m.group(1))
        return f"\n\n{product_box(i, products[i - 1])}\n\n" if 1 <= i <= len(products) else ""

    md_text = re.sub(r"^\s*\[\[product:(\d+)\]\]\s*$", repl, post["body_markdown"], flags=re.M)
    md_text = re.sub(r"\[\[product:\d+\]\]", "", md_text)  # 行中に紛れたものは消す
    return markdown.markdown(md_text, extensions=["tables", "sane_lists"])


def verification_tag() -> str:
    code = SITE.get("google_site_verification", "")
    return f'<meta name="google-site-verification" content="{E(code)}">' if code else ""


def layout(title: str, body: str, *, description: str = "", canonical: str = "", og_type: str = "website",
           extra_head: str = "") -> str:
    full_title = title if title == NAME else f"{title} | {NAME}"
    return f"""<!doctype html>
<html lang="{SITE['language']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(full_title)}</title>
<meta name="description" content="{E(description or SITE['tagline'])}">
<link rel="canonical" href="{E(canonical or BASE_URL + '/')}">
<meta property="og:title" content="{E(full_title)}">
<meta property="og:description" content="{E(description or SITE['tagline'])}">
<meta property="og:type" content="{og_type}">
<meta property="og:url" content="{E(canonical or BASE_URL + '/')}">
<meta property="og:site_name" content="{E(NAME)}">
<link rel="alternate" type="application/rss+xml" title="{E(NAME)}" href="{url('feed.xml')}">
<link rel="stylesheet" href="{url('style.css')}">
{verification_tag()}
{extra_head}
</head>
<body>
<header class="site-header"><div class="wrap">
<a class="logo" href="{url('')}">{E(NAME)}</a>
<span class="tagline">{E(SITE['tagline'])}</span>
</div></header>
<main class="wrap">
{body}
</main>
<footer class="site-footer"><div class="wrap">
<p>{E(ASSOCIATE_STATEMENT)}</p>
<p><a href="{url('about.html')}">運営者情報</a> ・ <a href="{url('privacy.html')}">プライバシーポリシー・免責事項</a></p>
<p>&copy; {dt.date.today().year} {E(NAME)}</p>
</div></footer>
</body>
</html>
"""


def load_posts() -> list[dict]:
    posts = [json.loads(p.read_text(encoding="utf-8")) for p in POSTS_DIR.glob("*.json")]
    return sorted(posts, key=lambda p: p["date"], reverse=True)


def related(post: dict, posts: list[dict], k: int = 3) -> list[dict]:
    tags = set(post.get("tags", []))
    scored = [(len(tags & set(p.get("tags", []))), p["date"], p) for p in posts if p["slug"] != post["slug"]]
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [p for _, _, p in scored[:k]]


def post_page(post: dict, posts: list[dict]) -> str:
    canonical = f"{BASE_URL}/posts/{post['slug']}.html"
    date = post["date"][:10]
    rel = related(post, posts)
    rel_html = ""
    if rel:
        items = "".join(f'<li><a href="{url("posts/" + p["slug"] + ".html")}">{E(p["title"])}</a></li>' for p in rel)
        rel_html = f'<section class="related"><h2>関連記事</h2><ul>{items}</ul></section>'
    ld = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": post["title"],
        "description": post["description"],
        "datePublished": post["date"],
        "dateModified": post.get("updated", post["date"]),
        "author": {"@type": "Organization", "name": SITE["author"]},
        "mainEntityOfPage": canonical,
    }
    tags = "".join(f'<span class="tag">{E(t)}</span>' for t in post.get("tags", []))
    body = f"""<article class="post">
<p class="pr">{E(PR_NOTICE)}</p>
<h1>{E(post['title'])}</h1>
<p class="meta"><time datetime="{E(post['date'])}">{date}</time> {tags}</p>
{render_body(post)}
<p class="note">※商品の仕様・対象年齢・価格は変わることがあります。購入前に販売ページでご確認ください。</p>
</article>
{rel_html}"""
    head = f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>'
    return layout(post["title"], body, description=post["description"], canonical=canonical,
                  og_type="article", extra_head=head)


def index_page(posts: list[dict]) -> str:
    if not posts:
        items = "<p>記事を準備中です。</p>"
    else:
        items = "".join(
            f'<li class="card"><a href="{url("posts/" + p["slug"] + ".html")}">'
            f'<h2>{E(p["title"])}</h2><p>{E(p["description"])}</p>'
            f'<time>{p["date"][:10]}</time></a></li>'
            for p in posts
        )
        items = f'<ul class="cards">{items}</ul>'
    return layout(NAME, f"<h1 class='visually-hidden'>{E(NAME)}</h1>{items}")


def static_pages() -> dict[str, str]:
    about = f"""<article class="post"><h1>運営者情報</h1>
<p>{E(NAME)}は、{E(CONFIG['niche']['reader'])}に向けて、{E(CONFIG['niche']['theme'])}の選び方を分かりやすくまとめるサイトです。</p>
<p>記事はAI（Anthropic社のClaude）を使って作成し、表現や内容を自動でチェックしてから公開しています。
特定の商品を実際に使った感想ではなく、選ぶときの判断基準をまとめた情報としてご覧ください。</p>
<p>運営: {E(SITE['author'])}</p></article>"""
    privacy = f"""<article class="post"><h1>プライバシーポリシー・免責事項</h1>
<h2>広告について</h2>
<p>当サイトは、Amazon.co.jpを宣伝しリンクすることによってサイトが紹介料を獲得できる手段を提供することを目的に設定されたアフィリエイトプログラムである、Amazonアソシエイト・プログラムの参加者です。</p>
<p>{E(ASSOCIATE_STATEMENT)}</p>
<h2>Cookieについて</h2>
<p>当サイトのリンクから移動した先のサイト（Amazon.co.jp）では、紹介料の計測のためにCookieが使われることがあります。Cookieはブラウザの設定で無効にできます。</p>
<h2>免責事項</h2>
<p>掲載している情報はできるかぎり正確になるよう努めていますが、内容の正確さや安全性を保証するものではありません。商品の仕様・対象年齢・価格は各販売ページでご確認ください。当サイトの情報によって生じた損害について、当サイトは責任を負いません。</p>
<h2>AIの利用について</h2>
<p>記事の作成にはAIを使っています。誤りに気づかれた場合はお知らせください。</p>
</article>"""
    return {
        "about.html": layout("運営者情報", about, canonical=f"{BASE_URL}/about.html"),
        "privacy.html": layout("プライバシーポリシー・免責事項", privacy, canonical=f"{BASE_URL}/privacy.html"),
    }


def sitemap(posts: list[dict]) -> str:
    urls = [f"{BASE_URL}/", f"{BASE_URL}/about.html", f"{BASE_URL}/privacy.html"]
    entries = "".join(f"<url><loc>{E(u)}</loc></url>" for u in urls)
    entries += "".join(
        f"<url><loc>{E(BASE_URL)}/posts/{E(p['slug'])}.html</loc><lastmod>{p['date'][:10]}</lastmod></url>"
        for p in posts
    )
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>\n'


def feed(posts: list[dict]) -> str:
    def rfc822(iso: str) -> str:
        return dt.datetime.fromisoformat(iso).strftime("%a, %d %b %Y %H:%M:%S %z")

    items = "".join(
        f"<item><title>{E(p['title'])}</title><link>{E(BASE_URL)}/posts/{E(p['slug'])}.html</link>"
        f"<guid>{E(BASE_URL)}/posts/{E(p['slug'])}.html</guid><pubDate>{rfc822(p['date'])}</pubDate>"
        f"<description>{E(p['description'])}</description></item>"
        for p in posts[:20]
    )
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>{E(NAME)}</title>'
            f"<link>{E(BASE_URL)}/</link><description>{E(SITE['tagline'])}</description>"
            f"<language>ja</language>{items}</channel></rss>\n")


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "posts").mkdir(parents=True)
    posts = load_posts()
    shutil.copy(ROOT / "assets" / "style.css", OUT / "style.css")
    (OUT / "index.html").write_text(index_page(posts), encoding="utf-8")
    for name, content in static_pages().items():
        (OUT / name).write_text(content, encoding="utf-8")
    for p in posts:
        (OUT / "posts" / f"{p['slug']}.html").write_text(post_page(p, posts), encoding="utf-8")
    (OUT / "sitemap.xml").write_text(sitemap(posts), encoding="utf-8")
    (OUT / "feed.xml").write_text(feed(posts), encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n", encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"ビルド完了: {len(posts)} 記事 → {OUT}")


if __name__ == "__main__":
    main()
