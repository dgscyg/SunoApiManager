# Quality Guidelines

> Code quality standards for backend development.

---

## Overview

This backend mixes FastAPI endpoints, background tasks, filesystem writes, and local media post-processing. Quality checks must verify both the primary download path and non-critical enrichment steps.

---

## Required Patterns

### Pattern: reuse song metadata extraction helpers

When reading lyrics / tags / cover / metadata from downloaded song folders, reuse helper functions in `app.py` instead of re-parsing ad hoc in each endpoint:

- `_find_cover_file`
- `_find_mp3_files`
- `_collect_song_lyrics`
- `_collect_song_tags`
- `_load_downloaded_metadata_bundle`
- `_collect_local_mp3_repair_candidates`

This prevents drift between:
- initial download flow
- re-download flow
- local repair flow

### Pattern: batch filesystem repair must be local-first

If a repair task can be completed from local files, do not refetch from Suno:

- prefer `downloads/*/metadata.json`
- prefer local `cover.*`
- only operate on local `*.mp3`

The local repair API is for offline metadata correction, not remote re-download.

---

## Forbidden Patterns

### Don't: duplicate download-folder parsing logic in UI-facing endpoints

Wrong:
- each endpoint manually opens `metadata.json`
- each endpoint manually guesses cover and mp3 file names

Correct:
- centralize folder parsing in shared helpers

### Don't: silently overwrite request contracts

Wrong:
- accept malformed `suno_ids` payload and coerce it

Correct:
- reject non-list `suno_ids` with HTTP 400

---

## Testing Requirements

For changes touching download metadata / repair logic:

- run Python compile check on modified backend files
- run at least one real local-folder repair validation against an existing `downloads/<folder>`
- verify ID3 readback for:
  - title (`TIT2`)
  - lyrics (`USLT`)
  - cover (`APIC`)

If a new endpoint is added, also verify:
- request validation behavior
- success payload shape

---

## Code Review Checklist

- Does the change preserve the main audio download even if metadata enrichment fails?
- Are local repair flows using existing metadata files instead of network fetches?
- Are helper functions reused across initial download, re-download, and repair?
- If MP3 metadata is embedded, are old frames replaced (`delall`) before re-adding?
- Is llmdoc updated when a new manager API endpoint or download behavior is introduced?
