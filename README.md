# 🌦️ JMA Weather and Disaster Info Lookup

[English](README.en.md) | [日本語](README.md)

地名から気象庁の天気予報、警報・注意報、直近の地震、津波、火山情報を引いて対話で確認するためのClaude Skillです。依存なしのPythonヘルパー（`scripts/jma.py`）を同梱し、気象庁サイト内部の非公式JSON（bosai配下）を読みます。公式APIではなく、公式の警報配信の代わりにはなりません。

## 使い方

このリポジトリをClaudeのカスタムSkill（`SKILL.md` と `skill.yaml` を含むディレクトリ）として配置し、この分野の作業を依頼してください。読み込みの判断は `skill.yaml` の `description` で行われます。

## 内容

- `SKILL.md` — Skillの指示本文。
- `scripts/jma.py` — 依存なしのPythonヘルパー（標準ライブラリのみ、APIキー不要）。
- `references/audit.md` — 移植元となった参考実装の監査記録。
- `NOTICE.md` — 移植したコード表・解析方針と気象庁データの出典表記。

## ライセンス

MITライセンスです。詳細は [LICENSE](LICENSE) を参照してください。

このリポジトリのコードと文書はMITライセンスですが、気象・防災データ自体の権利は気象庁に帰属し、[NOTICE.md](NOTICE.md) の条件に従います。
