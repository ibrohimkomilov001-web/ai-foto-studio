"""Prompt templates for each AI feature. Model instructions are in English for best quality."""

KINDS = ("generate", "edit", "photoshoot", "enhance", "background", "remove_bg", "restore", "template")
NEEDS_PHOTO = {"edit", "photoshoot", "enhance", "background", "remove_bg", "restore", "template"}

SAFETY = (" Keep the person's identity, face and body proportions natural and recognisable."
          " Do not add text, watermarks or logos. Output a single high-resolution photorealistic image.")

STYLES = {
    "business": ({"uz": "💼 Biznes portret", "ru": "💼 Бизнес-портрет", "en": "💼 Business portrait"},
                 "a professional corporate headshot, tailored dark suit, soft studio lighting, neutral grey backdrop"),
    "studio": ({"uz": "💡 Studiya", "ru": "💡 Студия", "en": "💡 Studio"},
               "a high-end fashion studio portrait, softbox key light, seamless backdrop, magazine quality"),
    "street": ({"uz": "🏙 Shahar", "ru": "🏙 Город", "en": "🏙 Street"},
               "a candid street-style photo in a modern city at golden hour, shallow depth of field"),
    "wedding": ({"uz": "💍 To‘y", "ru": "💍 Свадьба", "en": "💍 Wedding"},
                "an elegant wedding photoshoot, formal wedding attire, romantic garden, soft natural light"),
    "cinematic": ({"uz": "🎬 Kino kadri", "ru": "🎬 Кинокадр", "en": "🎬 Cinematic"},
                  "a cinematic film still, dramatic teal-and-orange grading, anamorphic look, moody lighting"),
    "travel": ({"uz": "✈️ Sayohat", "ru": "✈️ Путешествие", "en": "✈️ Travel"},
               "a travel photo at a famous scenic landmark, bright daylight, vacation outfit"),
    "winter": ({"uz": "❄️ Qishki", "ru": "❄️ Зимняя", "en": "❄️ Winter"},
               "a cosy winter photoshoot, warm knitwear, falling snow, soft bokeh lights"),
    "sport": ({"uz": "🏋️ Sport", "ru": "🏋️ Спорт", "en": "🏋️ Sport"},
              "an athletic sportswear photoshoot in a modern gym, dynamic lighting"),
}

TEMPLATES = {
    "anime": ({"uz": "🌸 Anime", "ru": "🌸 Аниме", "en": "🌸 Anime"},
              "Redraw this photo as a high-quality anime illustration with clean line art and vibrant colours."),
    "cartoon3d": ({"uz": "🧸 3D multfilm", "ru": "🧸 3D мультфильм", "en": "🧸 3D cartoon"},
                  "Turn this photo into a cute 3D animated cartoon character render with soft global illumination."),
    "oil": ({"uz": "🖼 Moybo‘yoq", "ru": "🖼 Масло", "en": "🖼 Oil painting"},
            "Repaint this photo as a classical oil painting with visible brush strokes on canvas."),
    "sketch": ({"uz": "✏️ Qalam chizma", "ru": "✏️ Карандаш", "en": "✏️ Pencil sketch"},
               "Convert this photo into a detailed graphite pencil sketch on textured paper."),
    "cyberpunk": ({"uz": "🌃 Kiberpank", "ru": "🌃 Киберпанк", "en": "🌃 Cyberpunk"},
                  "Restyle this photo as a neon cyberpunk scene at night with rain reflections."),
    "vintage": ({"uz": "📼 Retro plyonka", "ru": "📼 Ретро плёнка", "en": "📼 Vintage film"},
                "Make this photo look like a 1970s analogue film print with warm grain and faded colours."),
    "avatar": ({"uz": "🪪 Profil rasmi", "ru": "🪪 Аватар", "en": "🪪 Profile avatar"},
               "Create a polished social-media profile avatar from this photo: centred head-and-shoulders, clean gradient background, flattering light."),
    "watercolor": ({"uz": "🎨 Akvarel", "ru": "🎨 Акварель", "en": "🎨 Watercolor"},
                   "Repaint this photo as a delicate watercolor painting with soft washes and paper texture."),
}

BACKGROUNDS = {
    "studio_white": ({"uz": "⬜ Oq studiya", "ru": "⬜ Белая студия", "en": "⬜ White studio"}, "a clean seamless white studio backdrop"),
    "office": ({"uz": "🏢 Ofis", "ru": "🏢 Офис", "en": "🏢 Office"}, "a bright modern office interior, softly blurred"),
    "nature": ({"uz": "🌳 Tabiat", "ru": "🌳 Природа", "en": "🌳 Nature"}, "a lush green park in soft sunlight, softly blurred"),
    "beach": ({"uz": "🏖 Plyaj", "ru": "🏖 Пляж", "en": "🏖 Beach"}, "a tropical beach at sunset"),
    "city": ({"uz": "🌆 Shahar", "ru": "🌆 Город", "en": "🌆 City"}, "a modern city skyline at dusk with bokeh lights"),
}


def label(options: dict, key: str, lang: str) -> str:
    names = options[key][0]
    return names.get(lang) or names["uz"]


def build_prompt(kind: str, text: str = "", option: str | None = None) -> str:
    text = (text or "").strip()
    if kind == "generate":
        return f"Create a high-quality, detailed image: {text}. No text or watermarks."
    if kind == "edit":
        return f"Edit this photo as instructed, keeping everything else unchanged: {text}." + SAFETY
    if kind == "photoshoot":
        scene = STYLES[option][1] if option in STYLES else STYLES["studio"][1]
        return f"Using the person in this photo, create {scene}." + SAFETY
    if kind == "enhance":
        return ("Enhance this photo: increase sharpness and detail, remove noise and compression artifacts, "
                "correct exposure and white balance, and upscale it. Do not change the composition or content." + SAFETY)
    if kind == "background":
        scene = text or (BACKGROUNDS[option][1] if option in BACKGROUNDS else BACKGROUNDS["studio_white"][1])
        return (f"Replace the background of this photo with {scene}. Keep the main subject exactly as it is, "
                "with realistic edges, lighting and shadows matching the new background." + SAFETY)
    if kind == "remove_bg":
        return ("Remove the background of this photo completely and place the main subject on a pure, solid white "
                "(#FFFFFF) background with clean, precise edges. Do not alter the subject.")
    if kind == "restore":
        return ("Restore this old or damaged photo: remove scratches, dust, tears and stains, fix fading, sharpen "
                "details, and gently colorize it with natural, historically plausible colours." + SAFETY)
    if kind == "template":
        instruction = TEMPLATES[option][1] if option in TEMPLATES else TEMPLATES["anime"][1]
        return instruction + " Keep the person recognisable. No text or watermarks."
    raise ValueError("Unknown kind")
