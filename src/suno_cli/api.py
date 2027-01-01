"""
Suno API Client for sunoapi.org
"""

import os
import time
from typing import Dict, List, Optional, Tuple
import requests


class SunoAPIError(Exception):
    """Base exception for Suno API errors"""
    pass


# Task states reported by the API
COMPLETED_STATES = ('SUCCESS',)
PARTIAL_STATES = ('TEXT_SUCCESS', 'FIRST_SUCCESS')
FAILED_STATES = (
    'CREATE_TASK_FAILED',
    'GENERATE_AUDIO_FAILED',
    'CALLBACK_EXCEPTION',
    'SENSITIVE_WORD_ERROR',
    'FAILED',
)

FINAL_URL_FIELDS = ('audioUrl', 'sourceAudioUrl', 'audio_url', 'source_audio_url')
STREAM_URL_FIELDS = (
    'streamAudioUrl',
    'sourceStreamAudioUrl',
    'stream_audio_url',
    'source_stream_audio_url',
)


# Models accepted by the API. Everything before the V6 series is deprecated
# and only kept by the API for backward compatibility.
CURRENT_MODELS = ('V6', 'V6_WILD', 'V6_MINI', 'V6_1', 'V6_1_WILD')
DEPRECATED_MODELS = ('V5_5', 'V5', 'V4_5PLUS', 'V4_5ALL', 'V4_5', 'V4')
MODELS = CURRENT_MODELS + DEPRECATED_MODELS
DEFAULT_MODEL = 'V6'

# Input limits in characters
TITLE_LIMIT = 80
SIMPLE_PROMPT_LIMIT = 3000
# Models that accept a target duration, and its range in seconds
DURATION_MODELS = CURRENT_MODELS + ('V5_5',)
DURATION_RANGE = (10, 360)

# Models that support maxMode (doubles the credit cost)
MAX_MODE_MODELS = CURRENT_MODELS
# Optional custom mode parameters with a weight between 0 and 1
WEIGHT_PARAMS = {
    'style_weight': 'styleWeight',
    'weirdness': 'weirdnessConstraint',
    'audio_weight': 'audioWeight',
}
VARIETY_RANGE = (0, 4)

VOCAL_GENDERS = {'male': 'm', 'm': 'm', 'female': 'f', 'f': 'f'}


def extract_audio_urls(suno_data: List[Dict]) -> Tuple[List[str], bool]:
    """
    Pick one audio URL per variant, preferring the final file over the stream

    Args:
        suno_data: List of variants from the API response

    Returns:
        Tuple of (audio_urls, is_final). is_final is True only if every
        variant already has its final file.
    """
    audio_urls = []
    is_final = bool(suno_data)

    for item in suno_data:
        url = next((item[f] for f in FINAL_URL_FIELDS if item.get(f)), '')
        if not url:
            is_final = False
            url = next((item[f] for f in STREAM_URL_FIELDS if item.get(f)), '')
        if url:
            audio_urls.append(url)

    return audio_urls, is_final and bool(audio_urls)


def task_error(data: Dict) -> Optional[str]:
    """
    Return the error message of a failed task, or None if it has not failed

    Args:
        data: The 'data' object of a status response
    """
    state = data.get('status')
    if state not in FAILED_STATES:
        return None
    message = data.get('errorMessage') or data.get('error')
    return f"{state}: {message}" if message else state


def is_stream_url(url: str) -> bool:
    """Return True if the URL points to the live stream instead of the final file"""
    return '/stream/' in url or 'audiostream.' in url


class SunoClient:
    """Client for interacting with Suno AI via sunoapi.org"""

    BASE_URL = "https://api.sunoapi.org/api/v1"

    # successFlag values of a cover task
    COVER_SUCCESS = '1'
    COVER_FAILED = '3'

    def __init__(self, api_key: str, callback_url: Optional[str] = None):
        """
        Initialize Suno API client

        Args:
            api_key: Your sunoapi.org API key
            callback_url: Optional callback URL for async notifications
        """
        self.api_key = api_key
        self.callback_url = callback_url or "https://example.com/callback"
        self.session = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        })

    def _request(
        self, method: str, url: str, action: str, allow_codes: Tuple[int, ...] = (), **kwargs
    ) -> Dict:
        """
        Send an API request and return the decoded response

        The API reports most errors with HTTP 200 and an error code in the body.
        Codes listed in allow_codes are returned to the caller instead of raised.

        Raises:
            SunoAPIError: If the request fails or the API reports an error
        """
        try:
            response = self.session.request(method, url, timeout=30, **kwargs)
            response.raise_for_status()
            result = response.json()
        except (requests.exceptions.RequestException, ValueError) as e:
            raise SunoAPIError(f"Failed to {action}: {e}")

        code = result.get('code')
        if code is not None and code != 200 and code not in allow_codes:
            raise SunoAPIError(f"Failed to {action}: {result.get('msg') or 'API error'} (code {code})")

        return result

    def generate_song(
        self,
        lyrics: str,
        title: Optional[str] = None,
        style: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        vocal_gender: Optional[str] = None,
        instrumental: bool = False,
        duration: Optional[int] = None,
        custom_mode: bool = True,
        negative_tags: Optional[str] = None,
        style_weight: Optional[float] = None,
        weirdness: Optional[float] = None,
        audio_weight: Optional[float] = None,
        variety: Optional[int] = None,
        persona_id: Optional[str] = None,
        max_mode: bool = False,
    ) -> str:
        """
        Generate a song with Suno AI

        Args:
            lyrics: Song lyrics/prompt content
            title: Song title (max 80 chars) - required if custom_mode=True
            style: Style/genre description - required if custom_mode=True
            model: AI model, see MODELS
            vocal_gender: Vocal gender (male/female), only used in custom mode.
                The API treats it as a preference, not a guarantee.
            instrumental: Generate instrumental only (no vocals)
            duration: Desired song length in seconds (10-360, custom mode,
                V5_5 and V6 models only)
            custom_mode: Use custom mode (True) or simple mode (False)
            negative_tags: Styles or traits to exclude (custom mode)
            style_weight: How closely to follow the style, 0-1 (custom mode)
            weirdness: Creative deviation, 0-1 (custom mode)
            audio_weight: Weight of the audio/persona influence, 0-1 (custom mode)
            variety: Variation between the variants, 0 (off) to 4 (max) (custom mode)
            persona_id: Persona or voice ID to sing the song
            max_mode: Higher quality for twice the credits (custom mode, V6 models)

        Returns:
            Task ID for tracking the generation

        Raises:
            SunoAPIError: If generation request fails or validation fails
        """
        # Validate input limits based on model
        model_upper = model.upper()
        if model_upper not in MODELS:
            raise SunoAPIError(f"Unknown model '{model}' (available: {', '.join(MODELS)})")

        # Prompt length limits: lyrics in custom mode, a short description otherwise
        if custom_mode:
            prompt_limit = 3000 if model_upper == "V4" else 5000
        else:
            prompt_limit = SIMPLE_PROMPT_LIMIT
        if len(lyrics) > prompt_limit:
            raise SunoAPIError(
                f"Prompt too long: {len(lyrics)} chars (limit: {prompt_limit} for {model})"
            )

        # Style length limits
        if style:
            style_limit = 200 if model_upper == "V4" else 1000
            if len(style) > style_limit:
                raise SunoAPIError(
                    f"Style too long: {len(style)} chars (limit: {style_limit} for {model})"
                )

        # Title length limits
        if title and len(title) > TITLE_LIMIT:
            raise SunoAPIError(f"Title too long: {len(title)} chars (limit: {TITLE_LIMIT})")

        if duration is not None:
            if not custom_mode or model_upper not in DURATION_MODELS:
                raise SunoAPIError(
                    "Duration requires custom mode and one of these models: "
                    f"{', '.join(DURATION_MODELS)}"
                )
            low, high = DURATION_RANGE
            if not low <= duration <= high:
                raise SunoAPIError(
                    f"Duration must be between {low} and {high} seconds (got {duration})"
                )

        # Options that only exist in custom mode
        weights = {
            'style_weight': style_weight,
            'weirdness': weirdness,
            'audio_weight': audio_weight,
        }
        custom_only = {'negative_tags': negative_tags, 'variety': variety, **weights}
        if max_mode:
            custom_only['max_mode'] = max_mode
        used = [name for name, value in custom_only.items() if value is not None]
        if used and not custom_mode:
            raise SunoAPIError(f"Custom mode (title and style) required for: {', '.join(used)}")

        for name, value in weights.items():
            if value is not None and not 0 <= value <= 1:
                raise SunoAPIError(f"{name} must be between 0 and 1 (got {value})")

        if variety is not None and not VARIETY_RANGE[0] <= variety <= VARIETY_RANGE[1]:
            raise SunoAPIError(f"variety must be between 0 and 4 (got {variety})")

        if max_mode and model_upper not in MAX_MODE_MODELS:
            raise SunoAPIError(f"max_mode requires one of: {', '.join(MAX_MODE_MODELS)}")

        # Build base payload
        payload = {
            "customMode": custom_mode,
            "instrumental": instrumental,
            "prompt": lyrics,
            "model": model_upper,
            "callBackUrl": self.callback_url,
        }

        # Custom mode requires title and style
        if custom_mode:
            if not title or not style:
                raise SunoAPIError("Custom mode requires both title and style")
            payload["title"] = title
            payload["style"] = style

            if vocal_gender and not instrumental:
                gender = VOCAL_GENDERS.get(str(vocal_gender).lower())
                if not gender:
                    raise SunoAPIError(
                        f"Invalid vocal gender '{vocal_gender}' (use male or female)"
                    )
                payload["vocalGender"] = gender
        else:
            # Simple mode - title and style should be empty
            payload["title"] = ""
            payload["style"] = ""

        if duration is not None:
            payload["duration"] = duration

        if negative_tags:
            payload["negativeTags"] = negative_tags
        for name, value in weights.items():
            if value is not None:
                payload[WEIGHT_PARAMS[name]] = round(value, 2)
        if variety is not None:
            payload["variety"] = variety
        if persona_id:
            payload["personaId"] = persona_id
        if max_mode:
            payload["maxMode"] = True

        result = self._request('POST', f"{self.BASE_URL}/generate", "generate song", json=payload)
        return self._task_id(result)

    @staticmethod
    def _task_id(result: Dict) -> str:
        """Read the task ID from a response that started a task"""
        task_id = result.get('taskId') or (result.get('data') or {}).get('taskId')
        if not task_id:
            raise SunoAPIError(f"No taskId in response: {result}")
        return task_id

    def get_credits(self) -> float:
        """
        Get the remaining credits of the account

        Raises:
            SunoAPIError: If the request fails
        """
        result = self._request('GET', f"{self.BASE_URL}/generate/credit", "get credits")
        credits = result.get('data')
        if not isinstance(credits, (int, float)):
            raise SunoAPIError(f"No credits in response: {result}")
        return credits

    def get_status(self, task_id: str) -> Dict:
        """
        Get generation status for a task

        Args:
            task_id: Task ID from generate_song()

        Returns:
            Status dictionary with state and data

        Raises:
            SunoAPIError: If status check fails
        """
        return self._request(
            'GET',
            f"{self.BASE_URL}/generate/record-info",
            "get status",
            params={"taskId": task_id},
        )

    def wait_for_completion(
        self,
        task_id: str,
        poll_interval: int = 10,
        max_wait: int = 600
    ) -> Tuple[List[str], Dict]:
        """
        Wait for song generation to complete

        Args:
            task_id: Task ID to monitor
            poll_interval: Seconds between status checks
            max_wait: Maximum seconds to wait

        Returns:
            Tuple of (audio_urls, metadata). If the final files are still
            missing after max_wait, the stream URLs are returned instead
            (check with is_stream_url).

        Raises:
            SunoAPIError: If generation fails or times out
        """
        start_time = time.time()
        stream_fallback = None

        while True:
            elapsed = time.time() - start_time

            status = self.get_status(task_id)
            data = status.get('data') or {}
            state = data.get('status', 'PENDING')

            response_data = data.get('response') or {}
            suno_data = response_data.get('sunoData') or []

            if state == 'SUCCESS' and not suno_data:
                raise SunoAPIError(f"No sunoData in successful response: {status}")

            # TEXT_SUCCESS and FIRST_SUCCESS only mean that the live stream has
            # started. The stream is a headerless MP3 that many players reject,
            # so keep polling until every variant has its final file.
            # A failed callback does not affect the audio, so CALLBACK_EXCEPTION
            # only counts as a failure if the final files are missing as well.
            if state in COMPLETED_STATES + PARTIAL_STATES + ('CALLBACK_EXCEPTION',):
                audio_urls, is_final = extract_audio_urls(suno_data)
                if is_final:
                    return audio_urls, data
                if audio_urls:
                    stream_fallback = (audio_urls, data)
                elif state in COMPLETED_STATES:
                    raise SunoAPIError(
                        f"No valid audio URLs found in response. sunoData: {suno_data}"
                    )

            error = task_error(data)
            if error:
                raise SunoAPIError(f"Generation failed: {error}")

            if elapsed > max_wait:
                if stream_fallback:
                    return stream_fallback
                raise SunoAPIError(f"Timeout after {max_wait}s waiting for task {task_id}")

            # Still pending, wait and retry
            time.sleep(poll_interval)

    def download_audio(self, url: str, output_path: str) -> None:
        """
        Download an audio or image file from URL

        Args:
            url: Audio file URL
            output_path: Local path to save file

        Raises:
            SunoAPIError: If download fails
        """
        # Download to a temporary file, so an aborted download leaves no broken file
        part_path = f"{output_path}.part"
        try:
            response = requests.get(url, timeout=60, stream=True)
            response.raise_for_status()

            with open(part_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)

            os.replace(part_path, output_path)

        except requests.exceptions.RequestException as e:
            raise SunoAPIError(f"Failed to download {url}: {e}")
        finally:
            if os.path.exists(part_path):
                os.remove(part_path)

    def generate_cover(self, music_task_id: str) -> str:
        """
        Generate cover art for a music task

        Note: This costs additional API credits. The API creates only one cover
        task per music task, a repeated request returns the existing one.

        Args:
            music_task_id: The task ID from generate_song()

        Returns:
            Cover task ID for tracking the generation

        Raises:
            SunoAPIError: If cover generation request fails
        """
        payload = {
            "taskId": music_task_id,
            "callBackUrl": self.callback_url
        }

        # Code 400 with a task ID means that the cover already exists
        result = self._request(
            'POST',
            f"{self.BASE_URL}/suno/cover/generate",
            "generate cover",
            allow_codes=(400,),
            json=payload,
        )
        try:
            return self._task_id(result)
        except SunoAPIError:
            raise SunoAPIError(
                f"Failed to generate cover: {result.get('msg') or 'API error'} "
                f"(code {result.get('code')})"
            )

    def get_cover_status(self, cover_task_id: str) -> Dict:
        """
        Get generation status for a cover task

        Args:
            cover_task_id: Cover task ID from generate_cover()

        Returns:
            Status dictionary, data.successFlag is 0 (pending), 1 (success),
            2 (generating) or 3 (failed)

        Raises:
            SunoAPIError: If status check fails
        """
        return self._request(
            'GET',
            f"{self.BASE_URL}/suno/cover/record-info",
            "get cover status",
            params={"taskId": cover_task_id},
        )

    def get_cover_urls(
        self,
        cover_task_id: str,
        poll_interval: int = 10,
        max_wait: int = 300
    ) -> Tuple[List[str], Dict]:
        """
        Wait for a cover task and return the generated image URLs

        Args:
            cover_task_id: Cover task ID from generate_cover()
            poll_interval: Seconds between status checks
            max_wait: Maximum seconds to wait

        Returns:
            Tuple of (cover_urls, metadata)
            Typically returns 2 cover variants

        Raises:
            SunoAPIError: If cover generation fails or times out
        """
        start_time = time.time()

        while True:
            data = self.get_cover_status(cover_task_id).get('data') or {}
            flag = str(data.get('successFlag'))

            if flag == self.COVER_SUCCESS:
                images = (data.get('response') or {}).get('images') or []
                if not images:
                    raise SunoAPIError(f"No images in cover response: {data}")
                return images, data

            if flag == self.COVER_FAILED:
                error = data.get('errorMessage') or 'Unknown error'
                raise SunoAPIError(f"Cover generation failed: {error}")

            if time.time() - start_time > max_wait:
                raise SunoAPIError(
                    f"Timeout after {max_wait}s waiting for cover task {cover_task_id}"
                )

            time.sleep(poll_interval)
