# Journal - dragon (Part 1)

> AI development session journal
> Started: 2026-05-23

---

## 2026-05-24

- Fixed Botright / `hcaptcha_challenger` compatibility and repaired hCaptcha model bootstrap so CAPTCHA solving can proceed with current dependency versions.
- Added MP3 ID3 embedding during download and re-download: title, artist, album, lyrics (`USLT`), cover art (`APIC`).
- Added local repair API `POST /api/repair-downloaded-metadata` to batch-fill old downloaded MP3 files using local `metadata.json + cover.*` without re-downloading audio.
- Added settings-page button for local MP3 metadata repair.
- Updated llmdoc and backend specs to capture the new download enrichment and repair contract.

