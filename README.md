# 全自動アフィリエイトサイト（Claude × GitHub Actions × GitHub Pages）

毎朝7時（日本時間）に、次の処理が自動で行われます。

1. `keywords.csv` から未着手のキーワードを1つ取り出す（残りが少なくなったらAIが補充する）
2. Claude が選び方ガイド記事を書く
3. 別の Claude 呼び出しが、ステマ規制・Amazon規約・誇大表現・体験談の捏造の観点から校閲し、問題があれば直す。直しても使えない記事は捨てる
4. 合格した記事を `content/posts/` に保存してコミットする
5. 静的サイトを生成して GitHub Pages に公開する（PR表記、Amazonアソシエイトの定型文、sitemap、RSS も自動で出力）

PCの電源は切っていて構いません。サーバー代は0円で、かかるのは Claude API の利用料だけです。

## 初期設定（30分ほど）

### 1. Anthropic API キー
1. https://console.anthropic.com でアカウントを作り、クレジットを購入する（まずは$10で十分）
2. **Settings → Limits で月の利用上限を設定する**（例: $15）。使いすぎを防ぐため必ず設定してください
3. API Keys でキーを発行し、控えておく

### 2. GitHub リポジトリ
1. https://github.com でアカウントを作る
2. 新しいリポジトリ `affiliate-auto` を **Public** で作る（無料プランの Pages は Public のリポジトリが必要です）
3. このフォルダの中身を push する
   ```powershell
   winget install Git.Git   # 初回だけ。インストール後に PowerShell を開き直す
   cd "$HOME\Desktop\AIの作業場\affiliate-auto"
   git init -b main
   git add .
   git commit -m "init"
   git remote add origin https://github.com/<ユーザー名>/affiliate-auto.git
   git push -u origin main
   ```

### 3. GitHub の設定
- **Settings → Pages → Build and deployment → Source** で `GitHub Actions` を選ぶ
- **Settings → Secrets and variables → Actions**
  - Secrets タブ: `ANTHROPIC_API_KEY` にAPIキーを登録する
  - Variables タブ: `SITE_URL` に `https://<ユーザー名>.github.io/affiliate-auto` を登録する
  - （アソシエイトの登録後）Variables タブ: `AMAZON_TAG` に `xxxx-22` を登録する

### 4. 最初の記事をまとめて作る
**Actions → daily-post → Run workflow** で `posts` を `10` にして実行します。
5〜15分ほどで、サイトに10記事が公開されます。それ以降は毎朝1記事ずつ増えます。

### 5. Amazonアソシエイトに申し込む
- 10〜20記事ほど公開されてから https://affiliate.amazon.co.jp で申し込み、サイトURLを登録する
- 発行されたトラッキングIDを `AMAZON_TAG` に登録すると、次回の更新から全記事のリンクに反映されます
- **申し込みから180日以内に3件の売上がないと、審査に落ちてアカウントが閉じられます。** 期限内に検索からの訪問が来ない場合は、一度申し込みを取り下げて記事を増やしてから申し込み直すのも手です

### 6. Google Search Console
https://search.google.com/search-console にサイトを登録し、`sitemap.xml` を送信します。これでインデックスされるのが早くなります。

## 日々の運用（基本は何もしなくて大丈夫です）

| やりたいこと | 方法 |
|---|---|
| 書いてほしいキーワードを足す | `keywords.csv` に `キーワード,pending,,` の行を追加する |
| ジャンル・サイト名を変える | `site.toml` の `[site]` と `[niche]` を書き換える |
| 費用を下げる | Variables に `CLAUDE_MODEL` = `claude-sonnet-5-5` を登録する |
| 1日の記事数を変える | `site.toml` の `posts_per_run` を変える |
| 一時停止する | Actions → daily-post → `…` → Disable workflow |
| 問題のある記事を消す | `content/posts/` から該当する JSON を削除して push する |

生成に失敗したキーワードは `keywords.csv` で `failed` になります。もう一度試したいときは `pending` に戻してください。
API の障害などで処理が止まった場合は、GitHub からメールで通知が届きます。

## 予算の上限（月5,000円）
- `site.toml` の `[budget]` で、月の上限を **5,000円** に設定しています。API を呼ぶたびに実際の使用トークン数から費用を計算し、`spend.json` に月ごとに記録します
- 今月の使用額と1記事ぶんの見込み（$0.8）を足して上限を超える場合は、その月はそれ以上記事を作りません。翌月1日（日本時間）から自動で再開します
- 円換算は、円安でも超えないよう 1ドル=165円 で計算しています（上限は約 $30.30）
- 念のため、Anthropic コンソールの **Settings → Limits** でも月の上限を **$30** に設定してください。コード側の計算がずれても、ここで確実に止まります

## 費用の目安
- `claude-opus-5-5`（初期設定）: 1記事あたり約 $0.2〜0.4。毎日1記事で月 $6〜12 ほど
- `claude-sonnet-5-5`: その半分ほど
- GitHub Actions / Pages: 無料

## 知っておいてほしいこと
- **収益化には時間がかかります。** 新しいサイトが検索から集客できるまでには、普通3〜6か月以上かかります。Amazonの紹介料率は、本・おもちゃで3%前後です。最初の数か月は月に数百円〜数千円が現実的な見込みです
- **AIだけで書いた記事は、検索で評価されにくい傾向があります。** Googleは大量生成された中身の薄いページをスパムとして扱います。そのため、この仕組みは1日1記事に抑え、体験談の捏造を禁止し、判断基準を中心にした記事にしています。手が空いたときに、実際に使った感想や写真を数記事に書き足すと、検索での評価が大きく変わります
- 価格・星評価・レビュー件数は Amazon の規約上、Product Advertising API を使わずに載せることができないため、記事には出していません。リンクは Amazon の検索結果に飛ぶテキストリンクです
- PR表記（ステマ規制への対応）と、Amazonアソシエイトの定型文は、全ページに自動で入ります

## ファイル構成
```
site.toml              サイト名・ジャンル・モデルなどの設定
keywords.csv           キーワードのキュー（pending / done / failed）
scripts/generate.py    記事生成と校閲（--dry-run で API を使わずに試せる）
scripts/build.py       静的サイトの生成 → _site/
assets/style.css       デザイン
content/posts/*.json   生成された記事（自動でコミットされる）
.github/workflows/daily.yml  毎日の自動実行
```
