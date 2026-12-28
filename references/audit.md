# JMA MCP 取り入れ監査記録（2026-12-27）

## 対象

- b84330808/mcp-server-jma v0.1.0、MIT、npm未公開（GitHub Releaseのtarball配布）。
- 監査時点のHEAD: `0a64af5eafcdcec0d454d5fba6c687e69042d9e4`（2026-10-27）。
- ツール7件: `jma_find_area` / `jma_get_forecast` / `jma_get_warnings` /
  `jma_list_earthquakes` / `jma_get_earthquake` / `jma_get_tsunami` /
  `jma_get_volcano_warnings`。stdio MCPサーバー（Node.js >= 20）。

## 監査結果

- 送信先は気象庁のみ。HTTP取得は `src/http.ts` の `fetchJson` 1か所に集約され、
  基底は `https://www.jma.go.jp/bosai` 固定、GETのみ。書き込み系メソッドなし。
  他のURLは出典表示・`source_url`・User-Agent内のリポジトリURLのみで、取得には使われない。
- 秘匿情報の扱い: APIキー・トークン・環境変数・ファイル書き込み・子プロセス起動・evalなし。
  キャッシュはメモリ内のみ。地名などの入力は気象庁へのパス組み立て（エリアコード・電文ファイル名）
  にしか使われず、第三者へ送られない。`detail_id` は正規表現で検証される。
- 依存関係: 実行時依存は `@modelcontextprotocol/sdk` ^1.32.2 と `axios` ^1.20.0 の2件
  （いずれもMIT）。ただしlockfile全体は431パッケージで、開発依存側にinstall script付き
  （`@parcel/watcher`、`unrs-resolver`）を含む。npm未公開のため導入はtarball経由になり、
  固定・更新の管理がこちら側に残る。
- 行儀: 種別ごとのTTLキャッシュ、同一リクエストの集約、明示User-Agent、10秒タイムアウト、
  全応答への出典表示。警報は2026-05-28開始の新体系（`warning/data/r8/`、危険警報・警戒レベル）対応。

## 取り入れ形態の判断

- カスタムコネクタは認証情報の登録
  （api_key / OAuth）を前提とする作法で、キー不要の公開JSONには適合しない。
  無理に合わせるとダミー認証の登録が要り、壊れやすくなる。
- MCPサーバーを依存として常駐させる形も、対話確認の用途に対して重い
  （Node依存の固定、tarball更新の追随、stdioプロセス管理）。
- そこでカスタムSkillとし、
  Python標準ライブラリのみの自前スクリプト `scripts/jma.py` で気象庁JSONを直接引く形にした。
  エンドポイント選定・コード表・地名解決の採点・解析方針は参考実装から取り込み、
  MIT表記を `NOTICE.md` に残した。送信先はスクリプト側でも `www.jma.go.jp` のみに固定し、
  他ホストへのリダイレクトは拒否する。キャッシュは `~/.cache/jma-weather/` にTTL付きで置く。

## 使うエンドポイント（すべて https://www.jma.go.jp/bosai/ 配下）

- `common/const/area.json`（エリア表、地名解決）
- `forecast/data/forecast/{office}.json`、`forecast/data/overview_forecast/{office}.json`、
  `forecast/const/forecast_area.json`、`forecast/const/week_area.json`
- `warning/data/r8/{office}.json`（警報・注意報、電文種別ごとの最新報が現在状態）
- `quake/data/list.json`、`quake/data/{detail_id}`
- `tsunami/data/list.json`、`tsunami/data/{file}`
- `volcano/data/warning.json`、`volcano/const/volcano_list.json`

## 明記する注意点

- 気象庁公式サイト内部の非公式JSON（bosai配下）で、公式APIではない。SLAなし、
  予告なく変更・廃止されうる（警報は2026-05-28に実際に変わった）。
- 緊急地震速報・アメダス・レーダー・台風進路はない。地震は直近数週間のみ。
- 本番の警報配信経路の置換には使わない。本番Bot・本番サイトへは組み込まない。
  用途は対話での確認に限る。
- データ表示時は「出典：気象庁ホームページ」を残す（政府標準利用規約第2.0版、CC BY 4.0互換）。
  加工した旨を示し、気象庁が作成したもののように見せない。
- 命に関わる判断は気象庁・自治体・放送の公式情報に直接従う。
