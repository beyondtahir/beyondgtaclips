"""Every knob in one place. Override any of them in ~/BeyondGTAClips/settings.json."""

import math
import re

from .common import DATA, Problem, read_json

TEMPLATES = ("hookcard", "stack", "bubble", "cinematic", "news")

DEFAULTS = {
    # finding streams
    "topic": "GTA 6",                # default topic when none is given
    "aliases": {                     # how people really spell a topic in titles
        "gta 6": ["gta 6", "gta vi", "gta6", "grand theft auto vi", "grand theft auto 6"],
    },
    "search_suffixes": ["stream", "live", "gameplay", "first time playing", "reaction", "full game"],
    "search_when": "week",           # hour | today | week | month (YouTube upload window)
    "per_query": 25,                 # results read per search
    "enrich": 24,                    # top candidates looked up in full (age, likes, live viewers)
    "within": "48h",                 # search window: 24h | 48h | week (ask the user)
    "rank": "views",                 # views = most viewed in the window; hot = views per hour
    "recency": 0.6,                  # with rank "hot": 0 = total views, 1 = views per hour
    "min_views": 2000,
    "min_minutes": 20,               # shorter videos are not streams
    "max_age_hours": 168,            # older videos are skipped
    "skip_words": ["compilation", "best moments", "highlights", "top 10", "top 5", "#shorts",
                   "trailer", "review", "reupload", "re-upload", "funny moments", "montage"],
    "trends": True,                  # read today's top Shorts for the topic to learn what's hot
    "prefer_english": True,          # rank English streams above others
    "language_check": True,          # listen to 30 s of the top streams to detect their language
    "max_hours": 10,                 # longest part of a stream considered (from the start)
    "static_screen": 15.0,           # storyboard activity below this = menu / waiting / talking
    "min_motion": 5.0,               # real-frame motion below this = not gameplay, use a backup

    # listening
    "scan_model": "tiny",            # Whisper model for the whole stream (fast)
    "clean_captions": "slurs",       # on-screen text only: "slurs" (starred, platforms flag them) | "all" (swears too) | "off"
    "story_check": True,             # look at each moment's frames, fix the cut and hook
    "caption_model": "base",         # Whisper model for each clip's captions (accurate)
    "language": None,                # None = detect per block, or e.g. "en", "hi", "es"
    "block_minutes": 10,
    "max_blocks": 10,                # transcribe only the 10 hottest 10-min blocks (0 = all)
    "volume_jump_db": 7.0,           # this much louder than the surrounding minutes = a spike
    "chat_jump": 3.0,                # chat this many times its usual speed = a spike
    "chat_replay": True,
    "chat_timeout": 360,

    # picking
    "clips": 4,                      # clips per stream (3-5 recommended)
    "length": "short",               # short (20-45 s) | long (60-90 s, hook -> build -> payoff)
    "min_len": None,                 # None = from `length`
    "max_len": None,
    "part_minutes": 10,
    "part_overlap": 20,
    "picks_per_part": 3,
    "brain_parallel": 2,             # AI calls at the same time
    "agent_blocks": 6,               # agent mode: fewer, bigger transcript parts to read
    "min_score": 40,

    # look
    "template": "hookcard",          # default style #1; all | auto | numbers "1,3" | names
    "accent": None,                  # None = each template's own accent, or a hex like "FF2D2D"
    "width": 1080,
    "height": 1920,
    "cam_share": 0.32,               # stack: share of the height given to the facecam
    "big_face": 0.13,                # face wider than this share of the frame = talking head
    "punch_ins": True,               # quick zoom on the loudest seconds (bubble, stack)
    "sfx": True,                     # a soft whoosh on the hook, made locally (no files)
    "show_creator": True,            # small credit with the streamer's name

    # output
    "video_height": 1080,
    "crf": 18,
    "x264_preset": "medium",
    "loudness": -14,                 # LUFS; None to leave the audio as it is
    "audio_kbps": 192,
}

LENGTHS = {"short": (20, 45), "long": (60, 90)}

NUMBERS = {str(i): name for i, name in enumerate(TEMPLATES, 1)}   # 1 hookcard ... 5 news


def parse_templates(value):
    """'auto', 'all', 'hookcard', '1,3', 'hookcard,bubble' or a list -> 'auto'/'all'/[names]."""
    if isinstance(value, list):
        items = value
    else:
        text = str(value or "auto").strip().lower()
        if text in ("auto", "all"):
            return text
        items = [x.strip() for x in text.replace(" ", ",").split(",") if x.strip()]
    names = []
    for x in items:
        if isinstance(x, bool) or not isinstance(x, (str, int)):
            raise Problem(f"unknown style '{x}'. Use all, auto, numbers 1-5 or: {', '.join(TEMPLATES)}")
        name = NUMBERS.get(str(x), str(x).lower())
        if name not in TEMPLATES:
            raise Problem(f"unknown style '{x}'. Use all, auto, numbers 1-5 or: {', '.join(TEMPLATES)}")
        if name not in names:
            names.append(name)
    if not names:
        raise Problem("no style given")
    return names


# Settings that may be null (None = the documented "off / derive it" meaning).
_NULLABLE = {"min_len", "max_len", "accent", "language", "loudness", "max_hours"}
# Inclusive numeric ranges; anything outside is a typo that would break a run later.
_RANGES = {
    "per_query": (1, None), "enrich": (0, None), "recency": (0, 1),
    "min_views": (0, None), "min_minutes": (0, None), "max_age_hours": (1, None),
    "max_hours": (0, None), "static_screen": (0, None), "min_motion": (0, None),
    "block_minutes": (0, None), "max_blocks": (0, None),
    "volume_jump_db": (0, None), "chat_jump": (0, None), "chat_timeout": (1, None),
    "clips": (1, None), "min_len": (1, None), "max_len": (1, None),
    "part_minutes": (0, None), "part_overlap": (0, None),
    "picks_per_part": (1, None), "brain_parallel": (1, None), "agent_blocks": (1, None),
    "min_score": (0, 100), "width": (2, None), "height": (2, None),
    "cam_share": (0, 1), "big_face": (0, 1), "video_height": (2, None),
    "crf": (0, 51), "loudness": (-70, -5), "audio_kbps": (1, None),
}
# Zero is only meaningful where the docs say so (max_blocks 0 = all); elsewhere it
# would silently disable or empty a stage, so these must be strictly positive.
_POSITIVE = {"max_hours", "block_minutes", "part_minutes", "cam_share", "big_face", "chat_jump"}
_EVEN = {"width", "height", "video_height"}   # yuv420p needs even dimensions
_CHOICES = {
    "search_when": ("hour", "today", "week", "month"), "rank": ("views", "hot"),
    "clean_captions": ("slurs", "all", "off"),
    "x264_preset": ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium",
                    "slow", "slower", "veryslow", "placebo"),
}


def _validate(cfg):
    """Reject wrong types / impossible values up front, with the setting named.

    Without this a settings.json typo (``"clips": "4"``, ``"clips": -1``,
    ``"accent": "red"``) only surfaced deep inside a run, or not at all."""
    for key, default in DEFAULTS.items():
        value = cfg[key]
        if value is None:
            if key not in _NULLABLE:
                raise Problem(f"setting '{key}' must not be null")
            continue
        if key in ("min_len", "max_len"):        # None defaults, but same rule as clips
            default = 1
        if key == "template":                    # text or list; checked below + parse_templates
            continue
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise Problem(f"setting '{key}' must be true or false, got {value!r}")
        elif isinstance(default, float) or key in ("max_hours", "loudness"):
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(value):
                raise Problem(f"setting '{key}' must be a number, got {value!r}")
            cfg[key] = value = float(value)
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(value) or int(value) != value:
                raise Problem(f"setting '{key}' must be a whole number, got {value!r}")
            cfg[key] = value = int(value)
        elif isinstance(default, str):
            if not isinstance(value, str) or not value.strip():
                raise Problem(f"setting '{key}' must be text, got {value!r}")
            cfg[key] = value = value.strip()
        elif isinstance(default, list):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise Problem(f"setting '{key}' must be a list of text, got {value!r}")
        elif isinstance(default, dict):
            if not isinstance(value, dict) or not all(
                    isinstance(k, str) and isinstance(v, list)
                    and all(isinstance(x, str) for x in v) for k, v in value.items()):
                raise Problem(f"setting '{key}' must map text to lists of text, got {value!r}")
        if key in _CHOICES and value not in _CHOICES[key]:
            raise Problem(f"setting '{key}' must be one of {', '.join(_CHOICES[key])}, got {value!r}")
        if key in _RANGES and isinstance(value, (int, float)):
            lo, hi = _RANGES[key]
            if value < lo or (hi is not None and value > hi) \
                    or (key in _POSITIVE and value == 0):
                raise Problem(f"setting '{key}' is out of range: {value!r}")
            if key in _EVEN and value % 2:
                raise Problem(f"setting '{key}' must be even, got {value!r}")
    if cfg["accent"] is not None:
        accent = cfg["accent"].lstrip("#") if isinstance(cfg["accent"], str) else ""
        if not re.fullmatch(r"[0-9a-fA-F]{6}", accent):
            raise Problem(f"accent must be a 6-digit hex colour like FF3B3B, got {cfg['accent']!r}")
        cfg["accent"] = accent.upper()
    if cfg["language"] is not None:
        if not isinstance(cfg["language"], str) or not cfg["language"].strip():
            raise Problem(f"setting 'language' must be a language code like 'en', "
                          f"got {cfg['language']!r}")
        cfg["language"] = cfg["language"].strip()
    if not isinstance(cfg["template"], (str, list)):
        raise Problem(f"setting 'template' must be text or a list, got {cfg['template']!r}")
    return cfg


def load(cli=None):
    cfg = dict(DEFAULTS)
    user = DATA / "settings.json"
    if user.exists():
        data = read_json(user)
        if not isinstance(data, dict):
            raise Problem(f"{user} is not valid JSON")
        unknown = set(data) - set(DEFAULTS)
        if unknown:
            raise Problem(f"{user}: unknown setting(s) {', '.join(sorted(unknown))}")
        cfg.update(data)
    for key, value in (cli or {}).items():
        if value is not None:
            cfg[key] = value
    _validate(cfg)
    if cfg["length"] not in LENGTHS:
        raise Problem(f"length must be one of {', '.join(LENGTHS)}")
    lo, hi = LENGTHS[cfg["length"]]
    # `is None`, not `or`: an explicit 0/negative must be rejected above, not
    # silently replaced by the default length.
    cfg["min_len"] = lo if cfg["min_len"] is None else cfg["min_len"]
    cfg["max_len"] = hi if cfg["max_len"] is None else cfg["max_len"]
    if cfg["min_len"] >= cfg["max_len"]:
        raise Problem("min length must be shorter than max length")
    windows = {"24h": ("today", 24), "48h": ("week", 48), "week": ("week", 168)}
    if cfg["within"] not in windows:
        raise Problem("within must be 24h, 48h or week")
    cfg["search_when"], cfg["max_age_hours"] = windows[cfg["within"]]
    cfg["template"] = parse_templates(cfg["template"])
    return cfg
