# 🌦️ JMA Weather and Disaster Info Lookup

[日本語](README.ja.md)

A Muse skill for looking up Japan Meteorological Agency (JMA) forecasts, warnings, recent earthquakes, tsunami, and volcano information by place name, for conversational confirmation. It bundles a dependency-free Python helper (`scripts/jma.py`) that reads the unofficial `bosai` JSON on the JMA website; it is not an official API and not a replacement for official alerting.

## Usage

Install this repository as a Muse custom skill (a directory containing `SKILL.md` and `skill.yaml`), then ask Muse for work in this area; the skill's `description` in `skill.yaml` decides when it is loaded.

## Contents

- `SKILL.md` — the skill instructions.
- `scripts/jma.py` — dependency-free Python helper (standard library only, no API key).
- `references/audit.md` — audit record for the reference implementation this was ported from.
- `NOTICE.md` — attribution for the ported code tables and parsing approach, and for JMA data.

## License

No license has been granted yet. All rights reserved until a license is added.
