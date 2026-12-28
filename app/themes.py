"""VoiceType visual themes — exact 5 pinned hardware & glass profiles."""

THEMES = {
    "titanium": {
        "id": "titanium",
        "name": "Titanium Rounded",
        "subtitle": "Default",
        "accent": "#2C5E48",
        "success": "#2C5E48",
        "rec": "#C4362B",
        "muted": "#8F897E",
        "error": "#C4362B",
    },
    "retro": {
        "id": "retro",
        "name": "1978 Tape Deck",
        "subtitle": "Retro VU",
        "accent": "#3E8C5B",
        "success": "#3E8C5B",
        "rec": "#D9522B",
        "muted": "#8F877A",
        "error": "#B83227",
    },
    "obsidian": {
        "id": "obsidian",
        "name": "Dynamic Island Obsidian",
        "subtitle": "Obsidian",
        "accent": "#22C55E",
        "success": "#22C55E",
        "rec": "#EF4444",
        "muted": "#8E99A8",
        "error": "#EF4444",
    },
    "aurora": {
        "id": "aurora",
        "name": "Frosted Glass Aurora",
        "subtitle": "Aurora",
        "accent": "#34D399",
        "success": "#34D399",
        "rec": "#38BDF8",
        "muted": "#94A3B8",
        "error": "#F87171",
    },
    "amber": {
        "id": "amber",
        "name": "Minimal Tactile Amber",
        "subtitle": "Tactile",
        "accent": "#4ADE80",
        "success": "#4ADE80",
        "rec": "#F59E0B",
        "muted": "#8E8B84",
        "error": "#EF4444",
    },
}

THEME_ORDER = ["titanium", "retro", "obsidian", "aurora", "amber"]
DEFAULT_THEME = "titanium"


def get_theme(theme_id):
    return THEMES.get(theme_id, THEMES[DEFAULT_THEME])
