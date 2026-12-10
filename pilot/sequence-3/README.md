# 日本人口数据试发布 / Japan population pilot

This directory contains four byte-identical shards extracted from WealthAtlas regional release sequence 3 (2026-12-10). 47 prefectures; 94 observations from the 2020-10-01 and 2025-10-01 population censuses. No new statistical observations were collected for this upload.

Sources: Statistics Bureau of Japan (総務省統計局), Population Census, historical and 2025 final population tables; Government Statistics Portal e-Stat. Exact table URLs are in `JPN/sources.json` and provenance fields in `JPN/facts.json`. The records are normalized by WealthAtlas, not an official government publication. Source terms: https://www.stat.go.jp/info/riyou.html and https://www.e-stat.go.jp/terms-of-use (public data reuse with attribution, subject to exceptions).

The original signed manifest covers China and Japan. Only the four Japan shards are staged here; their Git blob IDs and SHA-256 values were verified against the local archive. This is NOT a complete signed application update feed. No active manifest is published at this path; do not configure the Android app to use it. The remaining China source-specific redistribution review and full HTTPS client verification are pending.

| File | SHA-256 |
|---|---|
| JPN/geo.json | d8f8d9865662a2a986a9e231ff8262421faa3eef10c736a00723e92ca9d32de8 |
| JPN/sources.json | 4817f65026306475d1967afb94f4d5f50f08b2c5b8eba7090524e71c007d9183 |
| JPN/facts.json | 2f52edd94bcf175f86bc2b1d7e0b1deb18ae85c323c73248026543aa2bdaed95 |
| JPN/coverage.json | 6b78311db270ef802419495a530fbeecd362fe841b7d04690c84f0385a0623a7 |
