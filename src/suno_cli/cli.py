"""
CLI interface for suno-cli
"""

import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import click
import requests
import yaml
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from . import __version__
from .api import (
    DEFAULT_MODEL,
    DEPRECATED_MODELS,
    MODELS,
    SunoAPIError,
    SunoClient,
    extract_audio_urls,
    is_stream_url,
    task_error,
)
from .config import Config, ConfigError
from .tags import TaggingError, extract_tags_from_metadata, set_id3_tags

console = Console()

DEFAULT_FILENAME_FORMAT = "{track} - {artist} - {title} ({variant}).mp3"
GENDERS = ['male', 'female']
FILENAME_FORMAT_HELP = (
    f'Filename format (default: "{DEFAULT_FILENAME_FORMAT}"). '
    'Placeholders: {track}, {artist}, {title}, {variant}'
)
TASK_NOT_FOUND = "Task {task_id} not found (the API keeps tasks and files for 14 days)"
INVALID_FILENAME_CHARS = '<>:"/\\|?*'


def warn_if_stream(audio_urls: list[str]) -> None:
    """Warn if only the live stream is available instead of the final file"""
    if any(is_stream_url(url) for url in audio_urls):
        console.print(
            "[yellow]Warning: final audio files are not ready yet, downloading the live "
            "stream instead. Stream files lack proper headers and may not play everywhere. "
            "Run 'suno download <task-id>' again later for the final files.[/yellow]"
        )


def warn_if_deprecated(model: str) -> None:
    """Warn if the API only keeps the model for backward compatibility"""
    if str(model).upper() in DEPRECATED_MODELS:
        console.print(
            f"[yellow]Warning: model {model} is deprecated by the API, "
            f"consider switching to {DEFAULT_MODEL}[/yellow]"
        )


def sanitize(value: str | None) -> str:
    """Replace characters that are not allowed in filenames"""
    if value is None:
        return "Unknown"
    result = str(value)
    for char in INVALID_FILENAME_CHARS:
        result = result.replace(char, '_')
    return result.strip()


def _fill_placeholders(
    format_string: str,
    title: str | None,
    artist: str | None,
    track: int | None,
) -> str:
    """Replace {title}, {artist} and {track}. Track numbers get a leading zero."""
    track_str = "" if track is None else f"{track:02d}"
    filename = format_string
    filename = filename.replace("{title}", sanitize(title))
    filename = filename.replace("{artist}", sanitize(artist))
    filename = filename.replace("{track}", track_str)
    if not track_str:
        # Without a track number the format would start with its separator
        filename = filename.lstrip(' -_.')
    return filename


def format_filename_base(
    format_string: str,
    title: str | None = None,
    artist: str | None = None,
    track: int | None = None,
) -> str:
    """
    Format the filename without variant number and extension

    Used to look up which variant numbers are already taken.
    """
    base_format = format_string
    for variant_part in (' ({variant})', '({variant})', '{variant}', '.mp3'):
        base_format = base_format.replace(variant_part, '')
    base_format = base_format.rstrip(' -')  # Clean trailing separators

    return _fill_placeholders(base_format, title, artist, track)


def format_filename(
    format_string: str,
    title: str | None = None,
    artist: str | None = None,
    track: int | None = None,
    variant: int = 1,
) -> str:
    """
    Format filename using placeholders

    Placeholders:
        {title} - Song title
        {artist} - Artist name
        {track} - Track number (formatted with leading zero if < 10)
        {variant} - Variant number
    """
    filename = _fill_placeholders(format_string, title, artist, track)
    return filename.replace("{variant}", str(variant))


def find_next_variant(output_path: Path, base_filename: str) -> int:
    """
    Find the next available variant number for a file.

    Given a base filename like "01 - Artist - Title", checks for existing files
    with pattern "01 - Artist - Title (N).mp3" and returns the next free N.
    """
    if not output_path.exists():
        return 1

    pattern = re.escape(base_filename) + r' \((\d+)\)\.mp3$'
    existing_variants = [
        int(match.group(1))
        for file in output_path.iterdir()
        if file.is_file() and (match := re.match(pattern, file.name))
    ]

    return max(existing_variants) + 1 if existing_variants else 1


def next_output_file(
    output_path: Path,
    filename_format: str,
    title: str | None,
    artist: str | None,
    track: int | None,
) -> Path:
    """Build the path for a new audio file without overwriting existing variants"""
    base_filename = format_filename_base(filename_format, title=title, artist=artist, track=track)
    variant = find_next_variant(output_path, base_filename)
    filename = format_filename(
        filename_format, title=title, artist=artist, track=track, variant=variant
    )
    return output_path / filename


def load_content(source: str, content_type: str = "content") -> str:
    """
    Load content from a file, URL, or treat as direct string

    Args:
        source: File path, URL, or direct string content
        content_type: Type of content for logging (e.g., "prompt", "style")

    Returns:
        Content as string
    """
    # Check if it's a URL
    if source.startswith(('http://', 'https://')):
        try:
            console.print(f"[dim]Fetching {content_type} from URL: {source}[/dim]")
            response = requests.get(source, timeout=30)
            response.raise_for_status()
            return response.text.strip()
        except requests.exceptions.RequestException as e:
            console.print(f"[red]Error fetching {content_type} from URL: {e}[/red]")
            sys.exit(1)

    # Check if it's a file (skip if it contains newlines or is too long for a path)
    if '\n' not in source and len(source) < 256 and Path(source).exists():
        try:
            with open(source, encoding='utf-8') as f:
                content = f.read().strip()
                console.print(f"[dim]Loaded {content_type} from file: {source}[/dim]")
                return content
        except Exception as e:
            console.print(f"[red]Error reading {content_type} file: {e}[/red]")
            sys.exit(1)

    # Treat as direct string
    console.print(f"[dim]Using {content_type} string (length: {len(source)} chars)[/dim]")
    return source


def require_api_key(config: Config, api_key: str | None) -> str:
    """Resolve the API key (CLI/env > config file) or exit with an error"""
    api_key = api_key or config.get('api_key') or os.getenv('SUNO_API_KEY')
    # An unresolved ${VAR} placeholder from the config file is not a key
    if not api_key or str(api_key).startswith('${'):
        console.print("[red]Error: SUNO_API_KEY not found[/red]")
        console.print("Set it in config file, environment variable, or use --api-key option")
        sys.exit(1)
    return api_key


def require_output_dir(config: Config, output: str | None) -> Path:
    """Resolve the output directory (CLI > config file), create it or exit with an error"""
    output = output or config.get('default_output_dir')
    if not output:
        console.print("[red]Error: Output directory required[/red]")
        console.print("Specify with -o/--output or set default_output_dir in config file")
        sys.exit(1)
    output_path = Path(output)
    output_path.mkdir(parents=True, exist_ok=True)
    return output_path


def fetch_generated_cover(client: SunoClient, task_id: str, output_path: Path) -> str | None:
    """
    Generate cover art for a music task and download all variants

    Returns:
        Path of the first cover (used for embedding) or None if no cover was returned

    Raises:
        SunoAPIError: If cover generation or download fails
    """
    cover_task_id = client.generate_cover(task_id)
    cover_urls, _ = client.get_cover_urls(cover_task_id)

    for idx, cover_url in enumerate(cover_urls, 1):
        client.download_audio(cover_url, str(output_path / f"cover_{idx}.jpg"))

    return str(output_path / "cover_1.jpg") if cover_urls else None


def save_variants(
    client: SunoClient,
    audio_urls: list[str],
    metadata: dict[str, Any],
    output_path: Path,
    filename_format: str,
    artist: str | None,
    title: str | None = None,
    album: str | None = None,
    track: int | None = None,
    cover: str | None = None,
    tags: bool = True,
    notify: Callable[[str], None] | None = None,
) -> list[Path]:
    """
    Download all variants of a task and set their ID3 tags

    Args:
        metadata: Task data from the API, used for title, genre and cover
        cover: Cover file or URL to embed (overrides the cover from the API)
        tags: Set ID3 tags after downloading
        notify: Optional callback for progress messages

    Returns:
        List of downloaded files
    """
    notify = notify or (lambda message: None)
    files = []

    for idx, url in enumerate(audio_urls, 1):
        tag_info = extract_tags_from_metadata(metadata, index=idx - 1)
        song_title = tag_info.get('title') or title

        notify(f"Downloading variant {idx}/{len(audio_urls)}...")

        # Priority: explicit track > auto-numbering (if multiple variants) > None
        track_num = track if track is not None else (idx if len(audio_urls) > 1 else None)

        output_file = next_output_file(output_path, filename_format, song_title, artist, track_num)
        client.download_audio(url, str(output_file))
        files.append(output_file)

        if not tags:
            continue

        try:
            set_id3_tags(
                mp3_file=str(output_file),
                title=song_title,
                artist=artist,
                album=album,
                genre=tag_info.get('genre'),
                year=str(datetime.now().year),
                track_number=track_num,
                cover_url=tag_info.get('cover_url') if not cover else None,
                cover_file=cover,
            )
        except TaggingError as e:
            console.print(
                f"[yellow]Warning: Could not set tags for {output_file.name}: {e}[/yellow]"
            )

    return files


def save_metadata(output_path: Path, task_id: str, metadata: dict[str, Any]) -> Path:
    """Store the raw task data next to the audio files"""
    metadata_file = output_path / f"metadata-{task_id}.json"
    with open(metadata_file, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2)
    return metadata_file


@click.group(context_settings=dict(help_option_names=['-h', '--help']))
@click.version_option(__version__, prog_name="suno")
@click.option('--config', type=click.Path(), help='Path to config file (default: ~/.suno-cli/config.yaml)')
@click.pass_context
def cli(ctx, config):
    """
    suno-cli: Generate songs with Suno AI from the command line

    Set your API key in config file or environment variable:
    SUNO_API_KEY=your_key_here
    """
    # Load config and store in context
    ctx.ensure_object(dict)
    try:
        ctx.obj['config'] = Config(config)
    except ConfigError as e:
        console.print(f"[yellow]Warning: Config file error: {e}[/yellow]")
        ctx.obj['config'] = Config()  # Use defaults


@cli.command()
@click.option('--prompt', '-p', required=True, help='Lyrics/prompt (file path, URL, or direct string)')
@click.option('--title', '-t', help='Song title (max 80 chars) - required for custom mode')
@click.option('--style', '-s', help='Music style/genre (string or file path) - required for custom mode')
@click.option('--output', '-o', type=click.Path(), help='Output directory')
@click.option('--model', '-m',
              type=click.Choice(MODELS, case_sensitive=False),
              help=f'AI model (default: from config or {DEFAULT_MODEL})')
@click.option('--instrumental', is_flag=True, help='Generate instrumental only (no vocals)')
@click.option('--gender', '-g',
              type=click.Choice(GENDERS, case_sensitive=False),
              help='Vocal gender (default: from config or male)')
@click.option('--callback-url', help='Callback URL for task completion notifications')
@click.option('--duration', '-d', type=int, help='Song duration in seconds (10-360, custom mode, V5_5 and V6 models)')
@click.option('--negative-tags', help='Styles or traits to exclude (custom mode)')
@click.option('--style-weight', type=click.FloatRange(0, 1), help='How closely to follow the style, 0-1 (custom mode)')
@click.option('--weirdness', type=click.FloatRange(0, 1), help='Creative deviation, 0-1 (custom mode)')
@click.option('--audio-weight', type=click.FloatRange(0, 1), help='Weight of the audio/persona influence, 0-1 (custom mode)')
@click.option('--variety', type=click.IntRange(0, 4), help='Variation between the variants, 0 (off) to 4 (max) (custom mode)')
@click.option('--persona-id', help='Persona or voice ID to sing the song')
@click.option('--max-mode', is_flag=True, help='Higher quality for twice the credits (custom mode, V6 models)')
@click.option('--cover', '-c', type=click.Path(exists=True), help='Custom cover image (overrides API cover)')
@click.option('--generate-cover', is_flag=True, help='Generate cover art using Suno API (costs credits)')
@click.option('--artist', help='Artist name for ID3 tags (default: from config or Suno AI)')
@click.option('--album', help='Album name for ID3 tags')
@click.option('--track', type=int, help='Track number for ID3 tags (e.g., 5 for track 5 of album)')
@click.option('--no-tags', is_flag=True, help='Skip ID3 tag generation')
@click.option('--filename-format', help=FILENAME_FORMAT_HELP)
@click.option('--api-key', envvar='SUNO_API_KEY', help='Suno API key (or set SUNO_API_KEY env var)')
@click.option('--poll-interval', type=int, help='Status polling interval in seconds (default: from config or 10)')
@click.option('--max-wait', type=int, help='Maximum wait time in seconds (default: from config or 600)')
@click.pass_context
def generate(
    ctx,
    prompt: str,
    title: str | None,
    style: str | None,
    output: str | None,
    model: str | None,
    instrumental: bool,
    gender: str | None,
    callback_url: str | None,
    duration: int | None,
    negative_tags: str | None,
    style_weight: float | None,
    weirdness: float | None,
    audio_weight: float | None,
    variety: int | None,
    persona_id: str | None,
    max_mode: bool,
    cover: str | None,
    generate_cover: bool,
    artist: str | None,
    album: str | None,
    track: int | None,
    no_tags: bool,
    filename_format: str | None,
    api_key: str | None,
    poll_interval: int | None,
    max_wait: int | None,
):
    """
    Generate music with Suno AI

    TWO MODES:

    1. Simple Mode (auto-generate title & style):
       suno generate --prompt <prompt> -o ./output

    2. Custom Mode (full control):
       suno generate --prompt <prompt> -t "Title" -s <style> -o ./output

    The --prompt and --style options accept:
    - File path (e.g., lyrics.txt, style.txt)
    - URL (e.g., https://example.com/lyrics.txt)
    - Direct string (e.g., "Verse 1...", "pop, upbeat")

    Examples:
        # Simple mode with string
        suno generate --prompt "Create an upbeat pop song about summer" -o ./output

        # Simple mode with file (short form)
        suno generate -p prompt.txt -o ./output

        # Custom mode - strings
        suno generate -p "Verse 1..." -t "My Song" -s "pop, upbeat, 120 BPM" -o ./output

        # Custom mode - files
        suno generate --prompt lyrics.txt -t "My Song" -s style.txt -o ./output

        # Instrumental with file
        suno generate -p prompt.txt -t "Ambient" -s "ambient, cinematic" --instrumental -o ./output
    """
    config = ctx.obj.get('config', Config())

    # Priority: CLI args > config file > hardcoded defaults
    api_key = require_api_key(config, api_key)
    output_path = require_output_dir(config, output)

    model = model or config.get('default_model', DEFAULT_MODEL)
    warn_if_deprecated(model)
    gender = gender or config.get('default_gender', 'male')
    artist = artist or config.get('default_artist', 'Suno AI')
    album = album or config.get('default_album')
    callback_url = callback_url or config.get('callback_url')
    poll_interval = poll_interval if poll_interval is not None else config.get('poll_interval', 10)
    max_wait = max_wait if max_wait is not None else config.get('max_wait', 600)
    filename_format = filename_format or config.get('filename_format', DEFAULT_FILENAME_FORMAT)

    # Custom mode needs both title and style, otherwise the API picks them
    custom_mode = bool(title and style)
    if not custom_mode and (title or style):
        console.print(
            "[yellow]Warning: --title and --style only work together, "
            "falling back to simple mode[/yellow]"
        )

    prompt_text = load_content(prompt, "prompt")

    style_text = load_content(style, "style") if custom_mode else None

    client = SunoClient(api_key, callback_url=callback_url)

    try:
        mode_str = "Custom Mode" if custom_mode else "Simple Mode (AI will generate title & style)"
        console.print(f"[dim]Mode: {mode_str}[/dim]")

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console
        ) as progress:
            label = f"'{title}'" if custom_mode else "song"
            task = progress.add_task(f"Starting generation for {label}...", total=None)

            def notify(message: str) -> None:
                progress.update(task, description=message)

            task_id = client.generate_song(
                lyrics=prompt_text,
                title=title,
                style=style_text,
                model=model,
                vocal_gender=gender,
                instrumental=instrumental,
                duration=duration,
                custom_mode=custom_mode,
                negative_tags=negative_tags,
                style_weight=style_weight,
                weirdness=weirdness,
                audio_weight=audio_weight,
                variety=variety,
                persona_id=persona_id,
                max_mode=max_mode,
            )

            console.print(f"[green]✓[/green] Generation started (Task ID: {task_id})")

            notify(f"Generating {label} (this may take 2-3 minutes)...")

            audio_urls, metadata = client.wait_for_completion(
                task_id,
                poll_interval=poll_interval,
                max_wait=max_wait
            )
            warn_if_stream(audio_urls)

            console.print(f"[green]✓[/green] Generation complete! Found {len(audio_urls)} variant(s)")

            # Cover priority: custom --cover > first generated cover > API song cover
            if generate_cover and not cover:
                console.print("[yellow]Generating cover art (costs API credits)...[/yellow]")
                notify("Generating cover art...")
                try:
                    cover = fetch_generated_cover(client, task_id, output_path)
                    console.print("[green]✓[/green] Cover art saved")
                except SunoAPIError as e:
                    console.print(f"[yellow]Warning: Cover generation failed: {e}[/yellow]")
                    console.print("[yellow]Continuing with song-embedded cover...[/yellow]")

            files = save_variants(
                client,
                audio_urls,
                metadata,
                output_path,
                filename_format,
                artist=artist,
                title=title,
                album=album,
                track=track,
                cover=cover,
                tags=not no_tags,
                notify=notify,
            )
            for output_file in files:
                console.print(f"[green]✓[/green] Downloaded: {output_file}")

            metadata_file = save_metadata(output_path, task_id, metadata)
            console.print(f"[green]✓[/green] Metadata saved: {metadata_file.name}")

        console.print(f"\n[bold green]Success![/bold green] Generated {len(audio_urls)} variant(s) in {output_path}")

    except SunoAPIError as e:
        console.print(f"[red]Error: {e}[/red]")
        sys.exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]Cancelled by user[/yellow]")
        sys.exit(130)


@cli.command()
@click.argument('task_id')
@click.option('--output', '-o', type=click.Path(), help='Output directory')
@click.option('--filename-format', help=FILENAME_FORMAT_HELP)
@click.option('--api-key', envvar='SUNO_API_KEY', help='Suno API key')
@click.pass_context
def download(ctx, task_id: str, output: str | None, filename_format: str | None, api_key: str | None):
    """
    Download a previously generated song by task ID

    TASK_ID: The task ID from a previous generation

    Example:
        suno download abc123def456 -o ./output
    """
    config = ctx.obj.get('config', Config())

    api_key = require_api_key(config, api_key)
    output_path = require_output_dir(config, output)
    filename_format = filename_format or config.get('filename_format', DEFAULT_FILENAME_FORMAT)

    client = SunoClient(api_key)

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console
        ) as progress:
            task = progress.add_task("Checking task status...", total=None)

            data = client.get_status(task_id).get('data')
            if not data:
                raise SunoAPIError(TASK_NOT_FOUND.format(task_id=task_id))

            state = data.get('status', 'UNKNOWN')
            if state == 'PENDING':
                raise SunoAPIError("Task is still generating. Wait for it to complete first.")

            suno_data = (data.get('response') or {}).get('sunoData') or []
            audio_urls, _ = extract_audio_urls(suno_data)

            if not audio_urls:
                raise SunoAPIError(task_error(data) or "No audio data found for this task")
            warn_if_stream(audio_urls)

            console.print(f"[green]✓[/green] Found {len(audio_urls)} audio file(s)")

            files = save_variants(
                client,
                audio_urls,
                data,
                output_path,
                filename_format,
                artist=config.get('default_artist', 'Suno AI'),
                tags=False,
                notify=lambda message: progress.update(task, description=message),
            )
            for output_file in files:
                console.print(f"[green]✓[/green] Downloaded: {output_file}")

            metadata_file = save_metadata(output_path, task_id, data)
            console.print(f"[green]✓[/green] Metadata saved: {metadata_file.name}")

        console.print(f"\n[bold green]Success![/bold green] Downloaded {len(audio_urls)} file(s) to {output_path}")

    except SunoAPIError as e:
        console.print(f"[red]Error: {e}[/red]")
        sys.exit(1)


@dataclass
class SongJob:
    """A single song of a batch file with all defaults resolved"""
    idx: int
    title: str
    prompt: str
    style: str
    output_path: Path
    model: str
    gender: str
    instrumental: bool
    duration: int | None
    cover: str | None
    generate_cover: bool
    artist: str
    album: str | None
    track: int
    negative_tags: str | None = None
    style_weight: float | None = None
    weirdness: float | None = None
    audio_weight: float | None = None
    variety: int | None = None
    persona_id: str | None = None
    max_mode: bool = False


def build_song_job(
    idx: int,
    song_def: dict[str, Any],
    yaml_defaults: dict[str, Any],
    config: Config,
    output_base: str,
    use_subdirectories: bool,
) -> SongJob:
    """
    Resolve a song definition from a batch file

    Parameter priority: song > YAML defaults > config file > fallback

    Raises:
        click.ClickException: If a required field is missing
    """
    def get_param(key, config_key=None, fallback=None):
        if song_def.get(key) is not None:
            return song_def[key]
        if yaml_defaults.get(key) is not None:
            return yaml_defaults[key]
        if config_key:
            return config.get(config_key, fallback)
        return fallback

    title = song_def.get('title')
    prompt_param = get_param('prompt')
    style_param = get_param('style')

    for field, value in (('title', title), ('prompt', prompt_param), ('style', style_param)):
        if not value:
            raise click.ClickException(f"Song {idx} missing required field '{field}'")

    # Output priority: song 'output' (relative to the base) > subdirectory > base
    output_dir = song_def.get('output')
    if output_dir:
        output_path = Path(output_dir)
        if not output_path.is_absolute():
            output_path = Path(output_base) / output_dir
    elif use_subdirectories:
        output_path = Path(output_base) / f"song_{idx:02d}"
    else:
        output_path = Path(output_base)

    return SongJob(
        idx=idx,
        title=title,
        prompt=load_content(prompt_param, f"prompt for song {idx}"),
        style=load_content(style_param, f"style for song {idx}"),
        output_path=output_path,
        model=get_param('model', 'default_model', DEFAULT_MODEL),
        gender=get_param('gender', 'default_gender', 'male'),
        instrumental=get_param('instrumental', fallback=False),
        duration=get_param('duration'),
        cover=get_param('cover'),
        generate_cover=get_param('generate_cover', fallback=False),
        artist=get_param('artist', 'default_artist', 'Suno AI'),
        album=get_param('album', 'default_album'),
        track=song_def.get('track') or idx,
        negative_tags=get_param('negative_tags'),
        style_weight=get_param('style_weight'),
        weirdness=get_param('weirdness'),
        audio_weight=get_param('audio_weight'),
        variety=get_param('variety'),
        persona_id=get_param('persona_id'),
        max_mode=get_param('max_mode', fallback=False),
    )


def start_song(client: SunoClient, job: SongJob) -> str:
    """Start the generation for a batch song and return its task ID"""
    return client.generate_song(
        lyrics=job.prompt,
        title=job.title,
        style=job.style,
        model=job.model,
        vocal_gender=job.gender,
        instrumental=job.instrumental,
        duration=job.duration,
        custom_mode=True,
        negative_tags=job.negative_tags,
        style_weight=job.style_weight,
        weirdness=job.weirdness,
        audio_weight=job.audio_weight,
        variety=job.variety,
        persona_id=job.persona_id,
        max_mode=job.max_mode,
    )


def finish_song(
    client: SunoClient,
    job: SongJob,
    task_id: str,
    filename_format: str,
    poll_interval: int,
    max_wait: int,
    notify: Callable[[str], None],
) -> bool:
    """
    Wait for a batch song, then download and tag all variants

    Returns:
        True if the song was downloaded, False if it failed
    """
    try:
        notify(f"Waiting for '{job.title}'...")
        audio_urls, metadata = client.wait_for_completion(
            task_id,
            poll_interval=poll_interval,
            max_wait=max_wait
        )
        warn_if_stream(audio_urls)

        notify(f"Completed '{job.title}', downloading...")
        job.output_path.mkdir(parents=True, exist_ok=True)

        cover = job.cover
        if job.generate_cover and not cover:
            try:
                cover = fetch_generated_cover(client, task_id, job.output_path)
            except SunoAPIError as e:
                console.print(f"[yellow]Warning: Cover generation failed: {e}[/yellow]")

        save_variants(
            client,
            audio_urls,
            metadata,
            job.output_path,
            filename_format,
            artist=job.artist,
            title=job.title,
            album=job.album,
            track=job.track,
            cover=cover,
        )
        save_metadata(job.output_path, task_id, metadata)

        console.print(f"[green]✓[/green] {job.title} -> {job.output_path}")
        return True

    except SunoAPIError as e:
        console.print(f"[red]✗[/red] {job.title}: {e}")
        return False


def ask_continue(question: str) -> str:
    """Ask whether to continue a batch. Returns 'Y' (yes), 'N' (no) or 'A' (all)."""
    console.print()
    answer = click.prompt(
        question,
        type=click.Choice(['Y', 'n', 'A'], case_sensitive=False),
        default='Y',
        show_choices=True,
        show_default=False
    ).upper()
    console.print()
    return answer


@cli.command()
@click.argument('batch_file')
@click.option('--output-base', '-o', type=click.Path(), help='Base output directory (flat export, use YAML use_subdirectories: true for subdirs)')
@click.option('--parallel', '-p', is_flag=True, help='Generate songs in parallel (starts all at once)')
@click.option('--interactive', '-i', is_flag=True, help='Ask before processing each song (sequential mode only)')
@click.option('--delay', '-d', type=int, default=0, help='Delay in seconds between starting each song (ignored with --parallel)')
@click.option('--filename-format', help=FILENAME_FORMAT_HELP)
@click.option('--api-key', envvar='SUNO_API_KEY', help='Suno API key (or set SUNO_API_KEY env var)')
@click.pass_context
def batch(ctx, batch_file: str, output_base: str | None, parallel: bool, interactive: bool, delay: int, filename_format: str | None, api_key: str | None):
    """
    Generate multiple songs from a YAML batch file

    BATCH_FILE: Path or URL to YAML file containing song definitions

    Example YAML format:
        # Global settings
        output_base: ./my-album          # Output directory (optional)
        use_subdirectories: false        # Create subdirs per song (default: false = flat export)

        # Defaults for all songs (all optional, can be overridden per song)
        # Available fields: prompt, style, model, gender, artist, album, cover,
        #                   generate_cover, instrumental, duration, negative_tags,
        #                   style_weight, weirdness, audio_weight, variety,
        #                   persona_id, max_mode
        defaults:
          prompt: ./default-lyrics.txt   # Default prompt for all songs (optional)
          style: "pop rock, energetic"   # Default style for all songs (optional)
          model: V6
          gender: male
          artist: "My Band"
          album: "My Album"
          cover: ./cover.jpg             # Default cover for all songs
          generate_cover: false
          instrumental: false

        songs:
          - title: "Song 1"
            prompt: path/to/lyrics1.txt
            style: "pop, upbeat"
            track: 1
            output: track01              # Custom subdir name (optional)
            # Uses all defaults

          - title: "Song 2"
            prompt: "Verse 1: Walking..."
            style: path/to/style2.txt
            track: 2
            model: V6_1                  # Override default model
            gender: female               # Override default gender

    Priority for all parameters:
        1. Song-specific field (highest priority)
        2. YAML 'defaults' section
        3. Config file settings
        4. Hardcoded defaults (lowest priority)

    Output directory priority:
        1. Song-specific 'output' field
        2. CLI --output-base option
        3. YAML 'output_base' field
        4. Config file default_output_dir

    Examples:
        # All songs in one directory (default)
        suno batch songs.yaml -o ./album

        # One subdirectory per song
        suno batch songs-subdirs.yaml  # (with use_subdirectories: true)

        # Parallel generation
        suno batch songs.yaml --parallel

        # From URL
        suno batch https://example.com/album.yaml
    """
    config = ctx.obj.get('config', Config())

    api_key = require_api_key(config, api_key)
    filename_format = filename_format or config.get('filename_format', DEFAULT_FILENAME_FORMAT)

    if not batch_file.startswith(('http://', 'https://')) and not Path(batch_file).is_file():
        raise click.BadParameter(f"File '{batch_file}' does not exist", param_hint='BATCH_FILE')

    try:
        yaml_content = load_content(batch_file, "batch YAML")
        batch_data = yaml.safe_load(yaml_content) or {}
    except Exception as e:
        console.print(f"[red]Error loading batch file: {e}[/red]")
        sys.exit(1)

    songs = batch_data.get('songs', [])
    if not songs:
        console.print("[red]Error: No songs found in batch file[/red]")
        console.print("Expected format: songs: [...]")
        sys.exit(1)

    use_subdirectories = batch_data.get('use_subdirectories', False)
    yaml_defaults = batch_data.get('defaults') or {}

    # Priority: CLI --output-base > YAML output_base > config default_output_dir
    final_output_base = (
        output_base or batch_data.get('output_base') or config.get('default_output_dir')
    )

    if not final_output_base:
        console.print("[red]Error: No output directory specified[/red]")
        console.print("Specify in YAML (output_base), CLI (-o), or config file (default_output_dir)")
        sys.exit(1)

    console.print(f"[bold]Batch Generation[/bold]: {len(songs)} song(s)")
    console.print(f"[dim]Mode: {'Parallel' if parallel else 'Sequential'}[/dim]")
    console.print(f"[dim]Output: {final_output_base} (subdirectories: {use_subdirectories})[/dim]")

    if interactive and parallel:
        console.print("[yellow]Warning: --interactive is ignored in parallel mode[/yellow]")
        interactive = False
    elif interactive and len(songs) == 1:
        interactive = False  # Nothing to ask with a single song

    if interactive:
        console.print("[dim]Interactive mode: You will be prompted after each song[/dim]")

    # Resolve and validate every song before the first one costs credits
    jobs = [
        build_song_job(idx, song_def, yaml_defaults, config, final_output_base, use_subdirectories)
        for idx, song_def in enumerate(songs, 1)
    ]

    for model in sorted({job.model for job in jobs}):
        warn_if_deprecated(model)

    console.print()

    batch_start_time = datetime.now()

    client = SunoClient(api_key, callback_url=config.get('callback_url'))
    poll_interval = config.get('poll_interval', 10)
    max_wait = config.get('max_wait', 600)

    completed = 0
    failed = 0

    def cancel() -> None:
        console.print("\n[yellow]Cancelled by user[/yellow]")
        console.print(f"[dim]Completed: {completed}/{len(jobs)}, Failed: {failed}/{len(jobs)}[/dim]")
        sys.exit(130)

    def process(job: SongJob, task_id: str, progress: Progress) -> bool:
        progress_task = progress.add_task(f"Waiting for '{job.title}'...", total=None)
        try:
            return finish_song(
                client,
                job,
                task_id,
                filename_format,
                poll_interval,
                max_wait,
                notify=lambda message: progress.update(progress_task, description=message),
            )
        finally:
            progress.remove_task(progress_task)

    def new_progress() -> Progress:
        return Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
            transient=True,
        )

    try:
        if parallel:
            # Start all songs at once, then wait for and download each of them
            console.print("[dim]Starting all songs in parallel...[/dim]\n")

            started = []
            for job in jobs:
                console.print(f"[cyan]{job.idx}/{len(jobs)}[/cyan] Starting: [bold]{job.title}[/bold]")
                try:
                    task_id = start_song(client, job)
                    started.append((job, task_id))
                    console.print(f"  [green]✓[/green] Task ID: {task_id}")
                except SunoAPIError as e:
                    console.print(f"  [red]✗ Failed: {e}[/red]")
                    failed += 1

            if not started:
                console.print("[red]No songs were started successfully[/red]")
                sys.exit(1)

            console.print(f"\n[green]✓[/green] Started {len(started)} generation(s)")
            console.print("[dim]Waiting for all songs to complete...[/dim]\n")

            with new_progress() as progress:
                for job, task_id in started:
                    if process(job, task_id, progress):
                        completed += 1
                    else:
                        failed += 1

        else:
            # Process each song completely before starting the next
            console.print("[dim]Processing songs sequentially...[/dim]\n")

            for job in jobs:
                is_last = job.idx == len(jobs)
                console.print(f"[cyan]{job.idx}/{len(jobs)}[/cyan] Starting: [bold]{job.title}[/bold]")

                try:
                    task_id = start_song(client, job)
                except SunoAPIError as e:
                    console.print(f"  [red]✗ Failed to start: {e}[/red]")
                    failed += 1
                    question = "Continue despite error?"
                else:
                    console.print(f"  [green]✓[/green] Task ID: {task_id}")
                    with new_progress() as progress:
                        succeeded = process(job, task_id, progress)
                    if succeeded:
                        completed += 1
                    else:
                        failed += 1
                    question = "Continue?"

                if is_last:
                    break

                if interactive:
                    try:
                        answer = ask_continue(question)
                    except click.Abort:
                        cancel()
                    if answer == 'N':
                        console.print("[yellow]Stopping batch processing[/yellow]")
                        break
                    if answer == 'A':
                        console.print("[dim]Continuing with all remaining songs...[/dim]")
                        interactive = False

                if delay > 0:
                    console.print(f"  [dim]Waiting {delay}s before next song...[/dim]")
                    time.sleep(delay)

    except KeyboardInterrupt:
        cancel()

    batch_duration = (datetime.now() - batch_start_time).total_seconds()
    console.print("\n[bold green]Batch Complete![/bold green]")
    console.print(f"[green]✓[/green] Completed: {completed}/{len(jobs)}")
    if failed > 0:
        console.print(f"[red]✗[/red] Failed: {failed}/{len(jobs)}")
    console.print(f"[dim]Total time: {batch_duration:.1f}s[/dim]")


@cli.command()
@click.option('--path', type=click.Path(), help='Path to create config file (default: ~/.suno-cli/config.yaml)')
def init_config(path: str | None):
    """
    Create a default config file

    Example:
        suno init-config
        suno init-config --path ./custom-config.yaml
    """
    try:
        config_path = Path(path) if path else Config.DEFAULT_CONFIG_PATH

        if config_path.exists():
            console.print(f"[yellow]Config file already exists: {config_path}[/yellow]")
            if not click.confirm("Overwrite?"):
                console.print("[dim]Cancelled[/dim]")
                return

        Config.create_default_config(config_path)
        console.print(f"[green]✓[/green] Created config file: {config_path}")
        console.print("\n[dim]Edit the file to customize your settings[/dim]")

    except Exception as e:
        console.print(f"[red]Error creating config: {e}[/red]")
        sys.exit(1)


@cli.command()
@click.argument('task_id')
@click.option('--api-key', envvar='SUNO_API_KEY', help='Suno API key')
@click.pass_context
def status(ctx, task_id: str, api_key: str | None):
    """
    Check status of a generation task

    TASK_ID: The task ID to check

    Example:
        suno status abc123def456
    """
    config = ctx.obj.get('config', Config())
    client = SunoClient(require_api_key(config, api_key))

    try:
        result = client.get_status(task_id)
        data = result.get('data')
        if not data:
            raise SunoAPIError(TASK_NOT_FOUND.format(task_id=task_id))
        state = data.get('status', 'UNKNOWN')
        error = task_error(data)

        console.print(f"\n[bold]Task ID:[/bold] {task_id}")
        console.print(f"[bold]Status:[/bold] {state}")

        if state == 'SUCCESS':
            suno_data = (data.get('response') or {}).get('sunoData') or []
            console.print(f"[bold]Variants:[/bold] {len(suno_data)}")
            console.print("\n[green]✓ Generation complete![/green] Use 'suno download' to get the files.")
        elif error:
            console.print(f"\n[red]✗ Generation failed: {error}[/red]")
        else:
            console.print("\n[yellow]⏳ Still generating... Check again in a few minutes.[/yellow]")

        # Show raw data if verbose
        console.print("\n[dim]Raw response:[/dim]")
        console.print(json.dumps(result, indent=2))

    except SunoAPIError as e:
        console.print(f"[red]Error: {e}[/red]")
        sys.exit(1)


@cli.command()
@click.option('--api-key', envvar='SUNO_API_KEY', help='Suno API key')
@click.pass_context
def credits(ctx, api_key: str | None):
    """
    Show the remaining API credits

    Example:
        suno credits
    """
    config = ctx.obj.get('config', Config())
    client = SunoClient(require_api_key(config, api_key))

    try:
        console.print(f"[bold]Remaining credits:[/bold] {client.get_credits():g}")
    except SunoAPIError as e:
        console.print(f"[red]Error: {e}[/red]")
        sys.exit(1)


if __name__ == '__main__':
    cli()
