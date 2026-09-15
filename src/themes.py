THEMES = {
    "dark": {
        "id": "dark",
        "name": "Тёмная",
        "accent": "#10B981",
        "border": (16, 185, 129, 190),
        "glow": (16, 185, 129, 45),
        "card_bg": (18, 19, 22, 252),
        "bar_colors": [
            (16, 185, 129),
            (5, 150, 105),
            (52, 211, 153),
            (5, 150, 105),
            (16, 185, 129)
        ],
        "text": (240, 253, 244)
    },
    "light": {
        "id": "light",
        "name": "Светлая",
        "accent": "#3B82F6",
        "border": (59, 130, 246, 190),
        "glow": (59, 130, 246, 45),
        "card_bg": (26, 29, 36, 252),
        "bar_colors": [
            (59, 130, 246),
            (37, 99, 235),
            (96, 165, 250),
            (37, 99, 235),
            (59, 130, 246)
        ],
        "text": (241, 245, 249)
    },
    "minimal": {
        "id": "minimal",
        "name": "Минимал",
        "accent": "#F97316",
        "border": (249, 115, 22, 190),
        "glow": (249, 115, 22, 45),
        "card_bg": (18, 19, 22, 252),
        "bar_colors": [
            (249, 115, 22),
            (234, 88, 12),
            (251, 146, 60),
            (234, 88, 12),
            (249, 115, 22)
        ],
        "text": (255, 247, 237)
    },
    "claude": {
        "id": "claude",
        "name": "Claude",
        "accent": "#E2555F",
        "border": (226, 85, 95, 190),
        "glow": (226, 85, 95, 45),
        "card_bg": (22, 22, 27, 252),
        "bar_colors": [
            (226, 85, 95),
            (235, 95, 105),
            (245, 110, 120),
            (235, 95, 105),
            (226, 85, 95)
        ],
        "text": (250, 248, 244)
    },
    "cyan": {
        "id": "cyan",
        "name": "Cyan",
        "accent": "#06B6D4",
        "border": (6, 182, 212, 190),
        "glow": (6, 182, 212, 45),
        "card_bg": (12, 18, 28, 248),
        "bar_colors": [
            (6, 182, 212),
            (59, 130, 246),
            (96, 165, 250),
            (59, 130, 246),
            (6, 182, 212)
        ],
        "text": (241, 245, 249)
    },
    "emerald": {
        "id": "emerald",
        "name": "Emerald",
        "accent": "#10B981",
        "border": (16, 185, 129, 190),
        "glow": (16, 185, 129, 45),
        "card_bg": (12, 22, 18, 248),
        "bar_colors": [
            (16, 185, 129),
            (5, 150, 105),
            (52, 211, 153),
            (5, 150, 105),
            (16, 185, 129)
        ],
        "text": (240, 253, 244)
    },
    "purple": {
        "id": "purple",
        "name": "Violet",
        "accent": "#8B5CF6",
        "border": (139, 92, 246, 190),
        "glow": (139, 92, 246, 45),
        "card_bg": (18, 14, 28, 248),
        "bar_colors": [
            (139, 92, 246),
            (168, 85, 247),
            (192, 132, 252),
            (168, 85, 247),
            (139, 92, 246)
        ],
        "text": (245, 243, 255)
    },
    "crimson": {
        "id": "crimson",
        "name": "Crimson",
        "accent": "#EF4444",
        "border": (239, 68, 68, 190),
        "glow": (239, 68, 68, 45),
        "card_bg": (24, 12, 16, 248),
        "bar_colors": [
            (239, 68, 68),
            (244, 63, 94),
            (251, 113, 133),
            (244, 63, 94),
            (239, 68, 68)
        ],
        "text": (255, 241, 242)
    },
    "amber": {
        "id": "amber",
        "name": "Amber",
        "accent": "#F59E0B",
        "border": (245, 158, 11, 190),
        "glow": (245, 158, 11, 45),
        "card_bg": (24, 20, 12, 248),
        "bar_colors": [
            (245, 158, 11),
            (251, 191, 36),
            (252, 211, 77),
            (251, 191, 36),
            (245, 158, 11)
        ],
        "text": (254, 252, 232)
    }
}

def get_theme(theme_id: str) -> dict:
    if theme_id in ("claude", "emerald"):
        return THEMES["dark"]
    if theme_id in ("cyan", "purple"):
        return THEMES["light"]
    if theme_id in ("amber", "crimson"):
        return THEMES["minimal"]
    return THEMES.get(theme_id, THEMES["dark"])
