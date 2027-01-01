# Batch Generation Guide

Generate multiple songs at once from a YAML file.

## Basic Usage

```bash
# From local file
suno batch songs.yaml -o ./output

# From URL
suno batch https://example.com/album.yaml -o ./output
```

## YAML Format

```yaml
songs:
  - title: "Song 1"
    prompt: path/to/lyrics1.txt
    style: "pop, upbeat"

  - title: "Song 2"
    prompt: |
      Verse 1:
      Inline prompt works too
      No separate file needed
    style: path/to/style.txt
```

## Required Fields

Each song must have:
- `title` - Song title
- `prompt` - File path or inline text
- `style` - File path or inline text

## Optional Fields

```yaml
- title: "My Song"
  prompt: lyrics.txt
  style: "pop"

  # Optional fields
  output: ./custom-dir     # Custom output directory
  model: V6_1              # AI model
  gender: female           # Vocal gender
  instrumental: true       # Instrumental only
  duration: 180            # Target length in seconds (10-360)

  # Fine control
  negative_tags: "metal"   # Styles or traits to avoid
  style_weight: 0.7        # How closely to follow the style (0-1)
  weirdness: 0.3           # Creative deviation (0-1)
  audio_weight: 0.5        # Weight of the audio/persona influence (0-1)
  variety: 2               # Difference between the variants (0-4)
  persona_id: "abc123"     # Persona or voice ID
  max_mode: true           # Higher quality for twice the credits

  # ID3 Tags
  artist: "My Band"
  album: "First Album"
  track: 3
  cover: cover.jpg         # Custom cover
  generate_cover: true     # Generate AI cover
```

## Defaults and Global Settings

Fields that are the same for every song can be set once:

```yaml
output_base: ./my-album        # Output directory, overridden by -o
use_subdirectories: false      # true: one song_NN directory per song

defaults:                      # Any optional field, can be overridden per song
  style: "pop rock, energetic"
  model: V6
  artist: "My Band"
  album: "My Album"
  cover: cover.jpg

songs:
  - title: "Song 1"
    prompt: lyrics1.txt
  - title: "Song 2"
    prompt: lyrics2.txt
    style: "ballad, emotional"
```

Priority: song field > `defaults` > config file > built-in default.

All songs are validated before the first one is started, so a missing field
never costs credits.

## Modes

### Sequential (Default)

Generates songs one after another:
```bash
suno batch songs.yaml -o ./album
```

### Parallel

Starts all generations at once:
```bash
suno batch songs.yaml -o ./album --parallel
```

### Interactive

Ask after each song whether to continue:
```bash
suno batch songs.yaml -o ./album --interactive
```

### Delayed Sequential

Wait N seconds between each song:
```bash
suno batch songs.yaml -o ./album --delay 10
```

## Use Cases

### 1. Complete Album

```yaml
# album.yaml
songs:
  - title: "Opening Track"
    prompt: track1.txt
    style: "pop, energetic"
    track: 1
    album: "My Album"
    artist: "My Band"
    cover: album-cover.jpg

  - title: "Second Song"
    prompt: track2.txt
    style: "pop, mid-tempo"
    track: 2
    album: "My Album"
    artist: "My Band"
    cover: album-cover.jpg

  - title: "Ballad"
    prompt: track3.txt
    style: "ballad, emotional"
    track: 3
    album: "My Album"
    artist: "My Band"
    gender: female
    cover: album-cover.jpg
```

```bash
suno batch album.yaml -o ./my-album
```

### 2. Style Variations

Generate the same song in different styles:

```yaml
# variations.yaml
songs:
  - title: "Dreams - Pop Version"
    prompt: dreams.txt
    style: "pop, upbeat, 120 BPM"

  - title: "Dreams - Rock Version"
    prompt: dreams.txt
    style: "rock, energetic, 140 BPM"

  - title: "Dreams - Acoustic"
    prompt: dreams.txt
    style: "acoustic, intimate, folk"
    gender: female

  - title: "Dreams - Electronic"
    prompt: dreams.txt
    style: "electronic, EDM, 128 BPM"

  - title: "Dreams - Jazz"
    prompt: dreams.txt
    style: "jazz, smooth, sophisticated"

  - title: "Dreams - Instrumental"
    prompt: dreams.txt
    style: "cinematic, orchestral"
    instrumental: true
```

```bash
suno batch variations.yaml -o ./variations --parallel
```

### 3. Simple Batch

```yaml
# songs.yaml
songs:
  - title: "First Song"
    prompt: "Verse 1: Walking down the street..."
    style: "pop, upbeat"

  - title: "Second Song"
    prompt: "Verse 1: Stars are shining bright..."
    style: "dance pop, energetic"
    gender: female
```

```bash
suno batch songs.yaml -o ./songs
```

## Output Structure

By default all songs are saved into one directory:

```
output/
├── 01 - My Band - Opening Track (1).mp3
├── 01 - My Band - Opening Track (2).mp3
├── 02 - My Band - Second Song (1).mp3
├── 02 - My Band - Second Song (2).mp3
├── metadata-<task-id>.json
└── metadata-<task-id>.json
```

With `use_subdirectories: true` each song gets its own `song_01/`, `song_02/`, ...
directory, and the `output` field of a song sets a custom directory. Existing
files are never overwritten, new variants get the next free number.

## Examples

See `examples/` directory:
- `batch-simple.yaml` - Basic batch
- `batch-album.yaml` - Full album with 5 tracks
- `batch-variations.yaml` - Same song, 6 different styles

## Tips

1. **Parallel vs Sequential**: Use `--parallel` for faster completion, sequential for API rate limiting
2. **Album Production**: Use same `album`, `artist`, and `cover` for all tracks
3. **Variations**: Use same `prompt` with different `style` for comparisons
4. **Output**: Specify custom `output` per song for better organization
