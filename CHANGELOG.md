# Changelog

## 0.2.0

### Changed

- The default model is now `V6`. `V5` and older are deprecated by the API and
  print a warning. Existing config files keep their `default_model`.
- Python 3.11 or newer is required.
- Batch files are validated completely before the first song is started.
- Files without a track number no longer start with ` - `.

### Added

- Models `V6`, `V6_WILD`, `V6_MINI`, `V6_1`, `V6_1_WILD` and `V5_5`
- Options `--negative-tags`, `--style-weight`, `--weirdness`, `--audio-weight`,
  `--variety`, `--persona-id` and `--max-mode`, also as batch file fields
- `suno credits` shows the remaining API credits
- `suno batch` accepts a URL as batch file
- Test suite and CI

### Fixed

- Failed tasks are reported with the reason from the API instead of running
  into a timeout
- Genre and cover art are written to the ID3 tags again
- Cover generation uses the current API endpoints
- The vocal gender is sent in the format the API expects
- Files that have no ID3 header can be tagged
- Failed downloads no longer leave partial files behind
- Unknown or expired task IDs are reported instead of crashing
- Final audio files are awaited instead of downloading the live stream

## 0.1.0

- Initial release
