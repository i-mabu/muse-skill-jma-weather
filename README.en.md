# 🌦️ JMA Weather and Disaster Info Lookup

[English](README.en.md) | [日本語](README.md)

A Muse skill for looking up Japan Meteorological Agency (JMA) forecasts, warnings, recent earthquakes, tsunami, and volcano information by place name, for conversational confirmation. It bundles a dependency-free Python helper (`scripts/jma.py`) that reads the unofficial `bosai` JSON on the JMA website; it is not an official API and not a replacement for official alerting.

## Usage

Install this repository as a Muse custom skill (a directory containing `SKILL.md` and `skill.yaml`), then ask Muse for work in this area; the skill's `description` in `skill.yaml` decides when it is loaded.

## Contents

- `SKILL.md` — the skill instructions.
- `scripts/jma.py` — dependency-free Python helper (standard library only, no API key).
- `references/audit.md` — audit record for the reference implementation this was ported from.
- `NOTICE.en.md` — attribution for the ported code tables and parsing approach, and for JMA data.

## License

MIT License. See [LICENSE](LICENSE).

The code and documentation in this repository are MIT-licensed; weather and disaster data itself belongs to the Japan Meteorological Agency and is subject to the terms in [NOTICE.en.md](NOTICE.en.md).
