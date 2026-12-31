# NOTICE

[日本語](NOTICE.md) | [English](NOTICE.en.md)

`scripts/jma.py` は、Museでの会話確認用に書かれた独立した再実装です。エンドポイントの選定、コード表（警報コード、都道府県、天気コード）、地域解決のスコアリング、解析方針は、MIT Licenseの下で公開されている [b84330808/mcp-server-jma](https://github.com/b84330808/mcp-server-jma) v0.1.0 から移植しました。

```text
MIT License

Copyright (c) 2026 b84330808

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

気象・防災データ自体は気象庁ホームページ（出典：気象庁ホームページ、https://www.jma.go.jp/）のもので、気象庁ホームページの利用規約（政府標準利用規約第2.0版、CC BY 4.0互換）に従います。`bosai` JSONファイルは気象庁ホームページの非公式な内部エンドポイントであり、公式APIではありません。
