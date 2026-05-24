# Error Handling

> How errors are handled in this project.

---

## Overview

`app.py` uses endpoint-local `try/except` blocks and returns `JSONResponse` for manager APIs. Background tasks log warnings for recoverable side effects and continue downloading whenever the core audio file is already usable.

---

## API Error Responses

### Manager API pattern

- Validation / missing input -> `JSONResponse({"error": ...}, status_code=400)`
- Not found -> `JSONResponse({"error": ...}, status_code=404)`
- Unexpected task/endpoint exception -> `JSONResponse({"error": str(e)}, status_code=500)`

### Background task pattern

- Download tasks use `_set_progress(suno_id, "error", 0.0, message)` for per-song failures
- Recoverable sub-steps must log `warning` and continue:
  - clip metadata fetch failure
  - cover download failure
  - `info.txt` / `metadata.json` write failure
  - MP3 tag embedding failure
- Only the outer task exception should mark the download as failed

---

## Error Handling Patterns

### Pattern: keep audio download success independent from metadata enrichment

If MP3/WAV download succeeded, later enrichment steps must not abort the whole download:

- cover file download
- `metadata.json` write
- `info.txt` write
- ID3 cover / lyrics embedding
- local MP3 metadata repair

These steps should:
1. catch their own exception
2. log a warning with file/title context
3. leave the downloaded audio file intact

### Pattern: local repair endpoints validate request shape first

`POST /api/repair-downloaded-metadata` accepts:

- `{}` for full local scan
- `{"suno_ids": ["..."]}` for targeted repair

If `suno_ids` exists but is not a list, return HTTP 400 instead of silently coercing.

### Pattern: compatibility endpoints reject unsupported protocol flags explicitly

For translated endpoints such as `/v1/chat/completions`:

- unsupported `stream=true` -> HTTP 400
- missing usable `role=user` text message -> HTTP 400
- upstream Suno failure -> HTTP 500 with logged route context

Do not silently ignore protocol flags that would make clients believe a feature is supported.

### Pattern: config file I/O must use explicit UTF-8 on Windows

For any endpoint that reads or writes `config.yaml`:

- always open with `encoding="utf-8"`
- when writing YAML, prefer structured `yaml.safe_dump(...)` over regex line replacement

Reason:
- Windows process default encoding may be GBK
- existing config comments or values may contain UTF-8 punctuation / emoji
- implicit default decoding can fail before the actual update logic runs

---

## Common Mistakes

### Mistake: treating tag embedding as part of the critical download path

Wrong:
- let ID3/APIC/USLT write failures abort the whole download task

Correct:
- log warning
- keep MP3 downloaded
- allow later repair via `/api/repair-downloaded-metadata`
