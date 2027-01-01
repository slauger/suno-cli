# Usage Guide

## Generate a Song

### Basic Usage

```bash
suno generate --prompt <lyrics> -t "Title" -s "style" -o <output-dir>
```

**Parameters:**
- `-p, --prompt`: Lyrics/prompt - file path, URL, or inline text (required)
- `-t, --title`: Song title, max 80 characters
- `-s, --style`: Music style/genre (file path, URL, or string)
- `-o, --output`: Output directory (required unless `default_output_dir` is configured)

With both `--title` and `--style` the song is generated in **custom mode**: the
prompt is used as lyrics. Without them the API runs in **simple mode**: the prompt
(max 3000 characters) describes the song and the API writes lyrics, title and style.

### Examples

**From files:**
```bash
suno generate --prompt lyrics.txt -t "Summer Dreams" -s style.txt -o ./output
```

**From URLs:**
```bash
suno generate --prompt https://example.com/lyrics.txt \
  -t "Remote Song" \
  -s https://example.com/style.txt \
  -o ./output
```

**Inline prompt:**
```bash
suno generate --prompt "Verse 1: Walking down the street..." -t "My Song" -s "pop, upbeat" -o ./output
```

**Mix of file and URL:**
```bash
suno generate -p lyrics.txt \
  -t "My Song" \
  -s https://raw.githubusercontent.com/user/repo/main/style.txt \
  -o ./output
```

**With options:**
```bash
suno generate -p lyrics.txt -t "Rock Song" -s "rock, energetic, 140 BPM" -o ./output \
  --model V6_1 \
  --gender female \
  --artist "My Band" \
  --album "First Album" \
  --track 3
```

## Options

### AI Model
```bash
--model V6           # Recommended (default)
--model V6_1         # Newer V6 revision
--model V6_WILD      # More experimental results
--model V6_1_WILD
--model V6_MINI      # Smaller, faster model
```

`V5_5`, `V5`, `V4_5PLUS`, `V4_5ALL`, `V4_5` and `V4` are still accepted, but the
API has deprecated them. suno-cli prints a warning when one of them is used.

### Vocals
```bash
--gender male        # Male vocals (default)
--gender female      # Female vocals
--instrumental       # No vocals
--persona-id <id>    # Sing with a persona or voice created on sunoapi.org
```

The vocal gender is a preference, the API does not guarantee it. It only applies
in custom mode.

### Fine Control (custom mode)
```bash
--negative-tags "metal, screaming"   # Styles or traits to avoid
--style-weight 0.7                   # How closely to follow the style (0-1)
--weirdness 0.3                      # Creative deviation (0-1)
--audio-weight 0.5                   # Weight of the audio/persona influence (0-1)
--variety 2                          # Difference between the variants, 0 (off) to 4 (max)
--duration 180                       # Target length in seconds (10-360, V5_5 and V6 models)
--max-mode                           # Higher quality for twice the credits (V6 models)
```

### ID3 Tags
```bash
--artist "Artist Name"
--album "Album Name"
--track 5                    # Track number
--cover cover.jpg            # Custom cover image
--generate-cover             # AI-generate cover (costs credits)
--no-tags                    # Skip ID3 tags
```

## Check Status

```bash
suno status <task-id>
```

Shows current generation status and details. Failed tasks show the reason
reported by the API, for example a rejected prompt.

## Download Song

```bash
suno download <task-id> -o <output-dir>
```

Download a previously generated song by its task ID. The API keeps tasks and
files for 14 days.

## Check Credits

```bash
suno credits
```

Shows the remaining credits of your sunoapi.org account.

## Style Prompts

Good style prompts include:
- Genre (pop, rock, jazz, etc.)
- Mood (upbeat, emotional, calm)
- Tempo (120 BPM, fast, slow)
- Instrumentation (piano-driven, guitar, electronic)

**Examples:**
```
"pop, upbeat, catchy, 120 BPM, radio-friendly"
"rock, energetic, guitar-driven, powerful drums, 140 BPM"
"ballad, emotional, piano and vocals, slow, 80 BPM"
"electronic, dance, synth-heavy, EDM, 128 BPM"
"jazz, smooth, sophisticated, piano and saxophone, 110 BPM"
```

## Output Structure

After generation:
```
output/
├── 01 - Suno AI - Summer Dreams (1).mp3   # First variant
├── 02 - Suno AI - Summer Dreams (1).mp3   # Second variant
└── metadata-<task-id>.json                # API metadata
```

Existing files are never overwritten: generating the same song again adds
`(2)`, `(3)` and so on. The name can be changed with `--filename-format` or
`filename_format` in the config file.

Each MP3 includes:
- ID3 tags (title, artist, album, genre, year, track number)
- Embedded cover art
