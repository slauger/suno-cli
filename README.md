# suno-cli

> Generate music with Suno AI from your terminal: lyrics and a style in, tagged MP3 files out.

[![CI](https://github.com/slauger/suno-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/slauger/suno-cli/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![PyPI](https://img.shields.io/pypi/v/sunoapi-cli)](https://pypi.org/project/sunoapi-cli/)
[![License](https://img.shields.io/github/license/slauger/suno-cli.svg)](LICENSE)

`suno-cli` turns song generation into something you can script. Write your lyrics
in a text file, describe the style, and get finished MP3 files with ID3 tags and
cover art. A whole album is one YAML file and one command.

It talks to [sunoapi.org](https://sunoapi.org), a third-party API for Suno. You
need an API key and credits from there.

```console
$ suno generate -p lyrics.txt -t "Summer Dreams" -s "acoustic pop, warm" -o ./output
Mode: Custom Mode
✓ Generation started (Task ID: 9e2bc934ed72c2027ca061b27f95d28e)
✓ Generation complete! Found 2 variant(s)
✓ Downloaded: output/01 - Suno AI - Summer Dreams (1).mp3
✓ Downloaded: output/02 - Suno AI - Summer Dreams (1).mp3
✓ Metadata saved: metadata-9e2bc934ed72c2027ca061b27f95d28e.json

Success! Generated 2 variant(s) in output
```

## Contents

- [Features](#features)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Commands](#commands)
- [Generating a song](#generating-a-song)
- [Generating an album](#generating-an-album)
- [Models](#models)
- [Configuration](#configuration)
- [Output](#output)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

## Features

- **Songs from files, URLs or inline text.** Lyrics and style prompts can come from
  a file, an HTTP URL or straight from the command line.
- **Albums in one run.** A YAML batch file describes any number of songs with shared
  defaults. Run them one by one, in parallel, or step through them interactively.
- **Finished files, not raw downloads.** Every MP3 gets title, artist, album, genre,
  year, track number and embedded cover art.
- **Nothing gets overwritten.** Generating a song again adds a new numbered variant
  next to the existing files.
- **Current Suno models.** V6 and V6.1 with their variants, plus fine control over
  negative tags, style weight, weirdness, variety, duration and personas.
- **Clear errors.** A rejected prompt or an empty credit balance is reported with
  the reason from the API instead of a timeout.
- **Config file for defaults.** Set your model, artist and output directory once.

## Installation

Requires Python 3.11 or newer.

**With pipx** (recommended, installs the `suno` command in its own environment):

```bash
pipx install sunoapi-cli
```

**With pip**, inside a virtual environment:

```bash
pip install sunoapi-cli
```

The package is called `sunoapi-cli` on PyPI. The `suno-cli` package there is a
different project.

**From a clone**, for development or the latest unreleased changes:

```bash
git clone https://github.com/slauger/suno-cli.git
cd suno-cli
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

See the [installation guide](INSTALL.md) for platform notes.

## Quick start

1. Get an API key from [sunoapi.org](https://sunoapi.org) and make it available:

   ```bash
   export SUNO_API_KEY=your-key-here
   ```

2. Check that the key works:

   ```bash
   suno credits
   ```

3. Generate your first song:

   ```bash
   suno generate -p "A cheerful song about a rainy Monday" -o ./output
   ```

To keep your defaults in a file instead, run `suno init-config` and edit
`~/.suno-cli/config.yaml`.

## Commands

| Command | Purpose |
| --- | --- |
| `suno generate` | Generate one song and download all variants |
| `suno batch <file>` | Generate several songs from a YAML file or URL |
| `suno status <task-id>` | Show the state of a generation task |
| `suno download <task-id>` | Download a task that was generated earlier |
| `suno credits` | Show the remaining API credits |
| `suno init-config` | Create a config file with the defaults |

Every command has a detailed `--help`.

## Generating a song

There are two modes, chosen by the options you pass:

| | Simple mode | Custom mode |
| --- | --- | --- |
| **You pass** | `--prompt` only | `--prompt`, `--title` and `--style` |
| **The prompt is** | a description of the song | the lyrics |
| **Title, style, lyrics** | written by the API | yours |

```bash
# Simple mode: describe the song
suno generate -p "An upbeat pop song about summer" -o ./output

# Custom mode: your own lyrics and style
suno generate -p lyrics.txt -t "Summer Dreams" -s "pop, upbeat, 120 BPM" -o ./output

# Custom mode with more control
suno generate -p lyrics.txt -t "Summer Dreams" -s style.txt -o ./output \
  --model V6_1 \
  --gender female \
  --negative-tags "metal, screaming" \
  --style-weight 0.7 \
  --duration 180 \
  --artist "My Band" --album "First Album" --track 3
```

Common options:

| Option | Effect |
| --- | --- |
| `-m, --model` | Model to use, see [Models](#models) |
| `-g, --gender` | Preferred vocal gender, `male` or `female` |
| `--instrumental` | No vocals |
| `-d, --duration` | Target length in seconds, 10 to 360 |
| `--negative-tags` | Styles or traits to avoid |
| `--style-weight`, `--weirdness`, `--audio-weight` | Weights between 0 and 1 |
| `--variety` | Difference between the variants, 0 (off) to 4 (max) |
| `--persona-id` | Sing with a persona or voice created on sunoapi.org |
| `--max-mode` | Higher quality for twice the credits |
| `--artist`, `--album`, `--track` | ID3 tags |
| `-c, --cover` | Embed your own cover image |
| `--generate-cover` | Let the API generate cover art, costs extra credits |
| `--no-tags` | Skip ID3 tagging |

The [usage guide](docs/USAGE.md) covers every option and has tips for writing
style prompts.

## Generating an album

Describe the songs in a YAML file. Everything under `defaults` applies to all
songs and can be overridden per song:

```yaml
# album.yaml
output_base: ./my-album

defaults:
  style: "pop rock, energetic, 130 BPM"
  artist: "My Band"
  album: "First Album"
  cover: cover.jpg

songs:
  - title: "Opening Track"
    prompt: lyrics/track1.txt

  - title: "The Ballad"
    prompt: lyrics/track2.txt
    style: "ballad, emotional, piano"
    gender: female

  - title: "Interlude"
    prompt: "A calm instrumental interlude"
    style: "ambient, cinematic"
    instrumental: true
```

```bash
suno batch album.yaml                 # one song after another
suno batch album.yaml --parallel      # start all songs at once
suno batch album.yaml --interactive   # ask before continuing with the next song
suno batch album.yaml --delay 10      # wait 10 seconds between songs
```

The whole file is validated before the first song is started, so a typo in song
five does not cost you the credits for songs one to four.

The [batch guide](docs/BATCH.md) lists all fields, and
[examples/](examples/) contains ready-made batch files, style prompts and style
guides.

## Models

| Model | Notes |
| --- | --- |
| `V6` | Default, recommended by the API |
| `V6_1` | Newer V6 revision |
| `V6_WILD`, `V6_1_WILD` | More experimental results |
| `V6_MINI` | Smaller, faster model |
| `V5_5`, `V5`, `V4_5PLUS`, `V4_5ALL`, `V4_5`, `V4` | Deprecated by the API, still accepted |

`--duration` needs `V5_5` or a V6 model, `--max-mode` needs a V6 model.

## Configuration

`suno init-config` creates `~/.suno-cli/config.yaml`:

```yaml
api_key: ${SUNO_API_KEY}          # environment variables are substituted
default_model: V6
default_gender: male
default_artist: Suno AI
default_output_dir: ~/Music/suno  # makes -o optional
poll_interval: 10                 # seconds between status checks
max_wait: 600                     # seconds to wait for a song
filename_format: "{track} - {artist} - {title} ({variant}).mp3"
```

Command line options win over batch file fields, which win over the config file.
See the [configuration guide](docs/CONFIG.md) for details.

## Output

```
output/
├── 01 - My Band - Summer Dreams (1).mp3
├── 02 - My Band - Summer Dreams (1).mp3
└── metadata-<task-id>.json
```

The API returns two variants per song. The metadata file holds the raw API
response, including the task ID for `suno download`.

## Troubleshooting

**`SUNO_API_KEY not found`**
Set the environment variable or put the key into the config file. A config file
that still contains the `${SUNO_API_KEY}` placeholder needs the variable to be set.

**`Generation failed: SENSITIVE_WORD_ERROR`**
The API rejected the lyrics or the style. Rephrase them and try again.

**`Task ... not found`**
The API keeps tasks and files for 14 days. Download what you want to keep.

**`Warning: final audio files are not ready yet`**
The song was still being rendered when `max_wait` ran out, so the live stream was
saved instead. Run `suno download <task-id>` a few minutes later for the final
files, or raise `max_wait` in the config file.

**`model ... is deprecated by the API`**
Your config file still names an older model. Set `default_model: V6`.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

The tests run without network access and do not need an API key.

Releases are automated: commits follow
[Conventional Commits](https://www.conventionalcommits.org/), and every push to
`main` that contains a `fix:` or `feat:` commit is tagged and published by CI.
The changes of each version are listed in the
[releases](https://github.com/slauger/suno-cli/releases).

Bug reports and pull requests are welcome on the
[issue tracker](https://github.com/slauger/suno-cli/issues).

## Disclaimer

This is an independent project. It is not affiliated with or endorsed by Suno or
sunoapi.org. You are responsible for the content you generate and for following
the terms of the services you use.

## License

MIT, see [LICENSE](LICENSE).
