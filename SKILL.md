# JMA Weather and Disaster Info Lookup

## Source and limits

- Treat the data as unofficial JSON from inside the Japan Meteorological Agency website under `bosai`, not as an official API. Say so when the user might rely on it, and keep the attribution line the script returns.
- Never use this route as a replacement for an official or production alerting path, and never wire it into production bots or sites without a separate explicit instruction.
- Remember what is absent. There is no emergency earthquake alert, no AMeDAS observation, no radar, and no typhoon track. Earthquakes cover only the last few weeks.
- Direct life-safety decisions to the official JMA pages, local government, and broadcasts. The script output is for conversational confirmation.

## Run the lookup

- Run the helper by its full path (the examples below use the path relative to this skill's directory). It needs no API key, sends requests only to `www.jma.go.jp`, and caches responses locally to stay polite.
- Pass place names as the user said them. Kanji, kana, romaji, and 6 to 7 digit JMA area codes all resolve, for example `渋谷区`, `しぶや`, `Shibuya`, or `130000`.
- Run `find-area` first when a name is ambiguous, such as 府中 in Tokyo and Hiroshima, or when the user asks which area was meant. Show the candidates instead of guessing.
- Watch for ward names of designated cities, which the JMA area table does not carry. 大宮 alone resolves to 常陸大宮市 in Ibaraki, so use さいたま市 for Omiya in Saitama, and check the resolved path before presenting any result.
- Read `other_candidates` in forecast and warning results. When it is non-empty, tell the user another place matched and offer to rerun with its code.
- Handle `AREA_TOO_BROAD` by presenting the candidate forecast offices from the error and rerunning with the chosen one. A regional center such as 北海道 has no single forecast.

```text
python3 scripts/jma.py find-area 渋谷区
python3 scripts/jma.py forecast 大宮
python3 scripts/jma.py warnings 札幌市
python3 scripts/jma.py quakes --limit 10 --min-intensity 3
python3 scripts/jma.py quake --event-id <event_id from quakes>
python3 scripts/jma.py tsunami --limit 3
python3 scripts/jma.py volcano 桜島
```

## Present the result

- Lead with the resolved area name and path, the report time in JST, and the answer the user asked for. Keep units as returned, such as °C, percent, km, and metres.
- State plainly when `in_effect` is empty, meaning no warning or advisory is in effect for that area, and when `any_warning_in_effect` is false for tsunami.
- Give seismic intensity on the JMA scale with its Japanese label, such as 震度5弱, and magnitude as JMA magnitude Mj. Do not convert to Mercalli.
- Cite the source as 出典：気象庁ホームページ and include the `source_url` when the user may want the official page.
- Report a `NOT_FOUND` or empty result as a possible upstream change of the unofficial JSON, not as proof that nothing is happening. Check the official JMA page before concluding.

## Provenance

- Read [the audit record](references/audit.md) before changing endpoints, code tables, or the parsing rules. It records what was checked in the reference implementation and why this skill form was chosen.
- Keep the MIT attribution in `NOTICE.md` when reusing the ported code tables or parsing approach elsewhere.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with the custom-connector setup skill, or build a custom connector.
