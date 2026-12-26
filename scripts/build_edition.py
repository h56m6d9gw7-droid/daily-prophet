from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
import random
import urllib.parse
import urllib.request
from PIL import Image, ImageDraw, ImageFile, ImageFilter, ImageFont, ImageOps

WIDTH, HEIGHT = 1600, 2200
EPOCH_DATE = date(1980, 7, 31)
SHOW_ZODIAC_GUIDE = False

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"
OUT_PATH = ROOT / "latest.png"

# Buitenste marges (78 .. 1522) en 'notice' blijven ongewijzigd als referentie.
ZONES = {
    "header": (40, 40, 1560, 305),
    "notice": (78, 326, 618, 484),       # w=540, h=158 (anker)
    "weather": (630, 326, 832, 484),     # w=202, gap=12
    "zodiac": (864, 326, 1066, 484),     # w=202, gap_weather=32
    "edition": (1074, 326, 1245, 484),   # w=180, gap_zodiac=8
    "planets": (1253, 326, 1372, 484),   # w=110, gap=8
    "sun": (1380, 326, 1522, 484),       # w=142, gap=8, buitenste marge=1522
    "news": (78, 502, 1522, 2160),
}

LOCATIONS = [
    ("Home", 51.186, 3.218),        # Sint-Michiels / Brugge
    ("Work", 51.331, 3.207),        # Zeebrugge
    ("Parents", 51.221, 3.619),     # Kaprijke
    ("Jack", 51.095, 2.996),        # Ichtegem
    ("Hogwarts", 56.819, -5.105),   # Schotse Hooglanden
]

ZODIAC_SIGNS = [
    "ARIES", "TAURUS", "GEMINI", "CANCER", "LEO", "VIRGO",
    "LIBRA", "SCORPIO", "SAGITTARIUS", "CAPRICORN", "AQUARIUS", "PISCES",
]

ZODIAC_SHORT = {
    "ARIES": "aries",
    "TAURUS": "taurus",
    "GEMINI": "gemini",
    "CANCER": "cancer",
    "LEO": "leo",
    "VIRGO": "virgo",
    "LIBRA": "libra",
    "SCORPIO": "scorpio",
    "SAGITTARIUS": "sagitt.",
    "CAPRICORN": "capric.",
    "AQUARIUS": "aquar.",
    "PISCES": "pisces",
}

PLANET_ORDER = ["Sol", "Luna", "Mer", "Ven", "Mar", "Jup", "Sat"]

FONT_DIR = ROOT / ".dp_fonts"
FONT_DIR.mkdir(exist_ok=True)
FONT_URLS = {
    "smokum": "https://github.com/google/fonts/raw/main/apache/smokum/Smokum-Regular.ttf",
    "unifraktur": "https://github.com/google/fonts/raw/main/ofl/unifrakturcook/UnifrakturCook-Bold.ttf",
    "ewert": "https://github.com/google/fonts/raw/main/ofl/ewert/Ewert-Regular.ttf",
    "pirata": "https://github.com/google/fonts/raw/main/ofl/pirataone/PirataOne-Regular.ttf",
}
FONT_PATHS = {}
for key, url in FONT_URLS.items():
    dest = FONT_DIR / f"{key}.ttf"
    if not dest.exists():
        try:
            urllib.request.urlretrieve(url, dest)
        except Exception:
            pass
    FONT_PATHS[key] = dest


def get_font(key: str, size: int):
    path = FONT_PATHS.get(key)
    if path and path.exists():
        try:
            return ImageFont.truetype(str(path), size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def load_asset(base_name: str) -> Image.Image:
    candidates = [
        f"{base_name}.PNG", f"{base_name}.png",
        f"{base_name.capitalize()}.PNG", f"{base_name.capitalize()}.png",
        f"{base_name}.JPEG", f"{base_name}.jpeg",
        f"{base_name}.JPG", f"{base_name}.jpg",
    ]
    for name in candidates:
        p = ROOT / name
        if p.exists():
            try:
                with Image.open(p) as im:
                    return im.convert("RGBA")
            except OSError:
                ImageFile.LOAD_TRUNCATED_IMAGES = True
                with Image.open(p) as im:
                    return im.convert("RGBA")
    raise FileNotFoundError(f"Geen bestand gevonden voor '{base_name}'.")


def find_cover() -> Path | None:
    for name in (
        "cover_today.png",
        "cover_today.PNG",
        "cover_today.JPG",
        "cover_today.JPEG",
        "cover_today.jpg",
        "cover_today.jpeg",
        "cover_today.webp",
    ):
        p = ROOT / name
        if p.exists():
            return p
    return None


def sample_header_tint(header_img: Image.Image | None) -> tuple[int, int, int]:
    fallback = (208, 182, 142)
    if header_img is None:
        return fallback
    rgb = header_img.convert("RGB")
    w, h = rgb.size
    samples = []
    strips = [
        (0, 0, max(1, int(w * 0.08)), h),
        (max(0, int(w * 0.92)), 0, w, h),
        (0, 0, w, max(1, int(h * 0.12))),
    ]
    for x0, y0, x1, y1 in strips:
        crop = rgb.crop((x0, y0, x1, y1)).resize((24, 24), Image.Resampling.BILINEAR)
        for r, g, b in crop.getdata():
            if r > 145 and g > 120 and r >= b:
                samples.append((r, g, b))
    if not samples:
        return fallback
    samples.sort(key=lambda c: c[0] + c[1] + c[2])
    mid = samples[len(samples) // 2]
    return (
        min(238, int(mid[0] * 1.03)),
        min(226, int(mid[1] * 1.03)),
        min(206, int(mid[2] * 1.03)),
    )


def build_parchment_background(
    width: int,
    height: int,
    seed: int = 19800731,
    base_color: tuple[int, int, int] = (208, 182, 142),
) -> Image.Image:
    rng = random.Random(seed)
    canvas = Image.new("RGB", (width, height), base_color)

    cloud_w, cloud_h = max(32, width // 16), max(32, height // 16)
    cloud = Image.new("RGB", (cloud_w, cloud_h), base_color)
    cdraw = ImageDraw.Draw(cloud)
    for _ in range(95):
        cx = rng.randint(-cloud_w // 4, cloud_w + cloud_w // 4)
        cy = rng.randint(-cloud_h // 4, cloud_h + cloud_h // 4)
        rad = rng.randint(10, 34)
        delta = rng.randint(-18, 12)
        col = (
            max(0, min(255, base_color[0] + delta)),
            max(0, min(255, base_color[1] + int(delta * 0.92))),
            max(0, min(255, base_color[2] + int(delta * 0.76))),
        )
        cdraw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=col)
    cloud = cloud.resize((width, height), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(radius=18))
    canvas = Image.blend(canvas, cloud, alpha=0.50)

    grain_w, grain_h = width // 2, height // 2
    grain = Image.effect_noise((grain_w, grain_h), 24).resize((width, height), Image.Resampling.BILINEAR)
    grain_rgb = Image.merge("RGB", (grain, grain, grain))
    canvas = Image.blend(canvas, grain_rgb, alpha=0.08)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    fiber_dark = (
        max(0, base_color[0] - 58),
        max(0, base_color[1] - 54),
        max(0, base_color[2] - 46),
    )
    fiber_light = (
        min(255, base_color[0] + 22),
        min(255, base_color[1] + 20),
        min(255, base_color[2] + 16),
    )

    for _ in range(320):
        x0 = rng.randint(0, width - 1)
        y0 = rng.randint(0, height - 1)
        length = rng.randint(10, 52)
        angle = rng.uniform(0, math.pi * 2)
        x1 = x0 + math.cos(angle) * length
        y1 = y0 + math.sin(angle) * length
        alpha = rng.randint(8, 22)
        rgb = fiber_dark if rng.random() < 0.78 else fiber_light
        odraw.line((x0, y0, x1, y1), fill=(rgb[0], rgb[1], rgb[2], alpha), width=1)

    for _ in range(135):
        x = rng.randint(0, width - 1)
        y = rng.randint(0, height - 1)
        r = rng.randint(2, 20)
        alpha = rng.randint(6, 18)
        odraw.ellipse((x - r, y - r, x + r, y + r), fill=(fiber_dark[0], fiber_dark[1], fiber_dark[2], alpha))

    vignette = Image.new("L", (width, height), 0)
    vdraw = ImageDraw.Draw(vignette)
    steps = 12
    for i in range(steps):
        pad = int((i / steps) * min(width, height) * 0.14)
        val = int(46 * (1.0 - i / steps))
        vdraw.rectangle((pad, pad, width - pad, height - pad), outline=val, width=max(1, min(width, height) // 35))
    vignette = vignette.filter(ImageFilter.GaussianBlur(radius=44))
    dark_edge = Image.new("RGBA", (width, height), (fiber_dark[0], fiber_dark[1], fiber_dark[2], 0))
    dark_edge.putalpha(vignette)

    out = canvas.convert("RGBA")
    out = Image.alpha_composite(out, overlay)
    out = Image.alpha_composite(out, dark_edge)
    return out.convert("RGB")


def wmo_to_prophet(code: int, wind_kmh: float = 0.0) -> str:
    if code == 0:
        return "clear skies"
    if code in (1, 2):
        return "sunny spells"
    if code == 3:
        return "overcast"
    if code in (45, 48):
        return "mist"
    if code in (51, 53, 55, 56, 57):
        return "drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code in (95, 96, 99):
        return "storms"
    return "gusts" if wind_kmh >= 35 else "changeable"


def fetch_weather_rows():
    rows = []
    for label, lat, lon in LOCATIONS:
        qs = urllib.parse.urlencode({
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,weather_code,wind_speed_10m",
            "timezone": "Europe/Brussels",
        })
        url = f"https://api.open-meteo.com/v1/forecast?{qs}"
        try:
            with urllib.request.urlopen(url, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cur = data["current"]
            temp = f"{round(float(cur['temperature_2m']))}c"
            desc = wmo_to_prophet(int(cur["weather_code"]), float(cur.get("wind_speed_10m", 0.0)))
            rows.append((label, desc, temp))
        except Exception:
            rows.append((label, "delayed", "-c"))
    return rows


def compute_ephemeris(target_date: date) -> dict[str, tuple[float, float]]:
    dt = datetime(target_date.year, target_date.month, target_date.day, 12, 0, tzinfo=timezone.utc)
    d = (dt.timestamp() / 86400.0 + 2440587.5) - 2451545.0
    sun_l = (280.460 + 0.9856474 * d) % 360.0
    sun_g = math.radians((357.528 + 0.9856003 * d) % 360.0)
    sun_lon = (sun_l + 1.915 * math.sin(sun_g) + 0.020 * math.sin(2 * sun_g)) % 360.0
    moon_l = (218.316 + 13.176396 * d) % 360.0
    moon_m = math.radians((134.963 + 13.064993 * d) % 360.0)
    moon_lon = (moon_l + 6.289 * math.sin(moon_m)) % 360.0
    moon_lat = 5.14 * math.sin(math.radians((93.272 + 13.229350 * d) % 360.0))
    return {
        "Sol": (sun_lon, 0.0),
        "Luna": (moon_lon, moon_lat),
        "Mer": ((sun_lon + 18.0 * math.sin(math.radians(d * 4.09))) % 360.0, 1.2 * math.sin(math.radians(d * 4.09))),
        "Ven": ((sun_lon + 36.0 * math.sin(math.radians(d * 1.60))) % 360.0, -0.8 * math.cos(math.radians(d * 1.60))),
        "Mar": ((19.373 + 0.524039 * d) % 360.0, -1.4 * math.sin(math.radians(d * 0.524))),
        "Jup": ((34.351 + 0.083091 * d) % 360.0, 0.6 * math.sin(math.radians(d * 0.083))),
        "Sat": ((50.077 + 0.033444 * d) % 360.0, 1.8 * math.cos(math.radians(d * 0.033))),
    }


def deg_to_sign_index(deg: float) -> int:
    return int((deg % 360.0) // 30.0) % 12


def shortest_angle(a: float, b: float) -> float:
    diff = abs((a - b) % 360.0)
    return 360.0 - diff if diff > 180.0 else diff


def moon_phase_label(sun_lon: float, moon_lon: float) -> str:
    elong = (moon_lon - sun_lon) % 360.0
    if elong < 22.5 or elong >= 337.5:
        return "new"
    if elong < 67.5:
        return "wax. cres."
    if elong < 112.5:
        return "first qtr."
    if elong < 157.5:
        return "wax. gibb."
    if elong < 202.5:
        return "full"
    if elong < 247.5:
        return "wan. gibb."
    if elong < 292.5:
        return "last qtr."
    return "wan. cres."


def build_zodiac_and_planets(target_date: date):
    eph = compute_ephemeris(target_date)
    lons = {k: v[0] for k, v in eph.items()}
    sun_sign = ZODIAC_SIGNS[deg_to_sign_index(lons["Sol"])]
    moon_sign = ZODIAC_SIGNS[deg_to_sign_index(lons["Luna"])]

    aspect_defs = [
        (0.0, 8.0, "conj."),
        (60.0, 6.0, "sext."),
        (90.0, 7.0, "sq."),
        (120.0, 7.0, "tri."),
        (180.0, 8.0, "opp."),
    ]
    bodies = ["Sol", "Luna", "Mer", "Ven", "Mar", "Jup"]
    aspects = []
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            b1, b2 = bodies[i], bodies[j]
            ang = shortest_angle(lons[b1], lons[b2])
            for exact, orb, code in aspect_defs:
                diff = abs(ang - exact)
                if diff <= orb:
                    aspects.append((diff, ang, b1, b2, code))
                    break
    aspects.sort(key=lambda item: item[0])

    sun_asp = next((a for a in aspects if "Sol" in (a[2], a[3])), None)
    sun_note = sun_asp[4] if sun_asp else f"{lons['Sol'] % 30:.0f}°"

    planet_asp = next(
        (a for a in aspects if "Sol" not in (a[2], a[3]) and "Luna" not in (a[2], a[3])),
        aspects[0] if aspects else (0.0, 0.0, "Mar", "Jup", "conj."),
    )
    second_asp = aspects[1] if len(aspects) > 1 else (aspects[0] if aspects else (0.0, 60.0, "Sol", "Jup", "sext."))

    p1_sign = ZODIAC_SIGNS[deg_to_sign_index(lons[planet_asp[2]])]
    s2_sign = ZODIAC_SIGNS[deg_to_sign_index(lons[second_asp[2]])]

    zodiac_tokens_rows = [
        [("icon", "luna"), ("text", "Luna - "), ("sign", moon_sign), ("text", f" {ZODIAC_SHORT[moon_sign]} - {moon_phase_label(lons['Sol'], lons['Luna'])}")],
        [("icon", "sol"), ("text", "Sol - "), ("sign", sun_sign), ("text", f" {ZODIAC_SHORT[sun_sign]} - {sun_note}")],
        [("icon", "asp"), ("text", f"{planet_asp[2]}*{planet_asp[3]} - "), ("sign", p1_sign), ("text", f" {ZODIAC_SHORT[p1_sign]}")],
        [("sign", s2_sign), ("text", f" {ZODIAC_SHORT[s2_sign]} - {second_asp[4]} {round(second_asp[1])}°")],
    ]

    planet_rows = []
    for k in PLANET_ORDER:
        lon, lat = eph[k]
        sign_name = ZODIAC_SIGNS[deg_to_sign_index(lon)]
        digit = str(min(9, int((lon % 30.0) // 3.0)))
        ns = "N." if lat >= 0 else "S."
        in_sign = lon % 30.0
        deg_i = int(in_sign)
        min_i = int((in_sign - deg_i) * 60.0)
        dm = f"{deg_i:02d}°{min_i:02d}"
        planet_rows.append((k, digit, sign_name, ns, dm))
    return sun_sign, zodiac_tokens_rows, planet_rows


def draw_astro_icon(canvas, box, kind: str, ink=(20, 18, 16)):
    x0, y0, x1, y1 = box
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    icon_file = ROOT / "icons" / f"{kind}.png"
    if icon_file.exists():
        im = Image.open(icon_file).convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
        canvas.paste(im, (x0, y0), im)
        return
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = w / 2.0, h / 2.0
    r = min(w, h) * 0.36
    if kind == "sol":
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=ink, width=2)
        d.point((cx, cy), fill=ink)
    elif kind == "luna":
        d.pieslice((cx - r, cy - r, cx + r, cy + r), 95, 265, fill=ink)
        d.ellipse((cx - r * 0.15, cy - r * 0.85, cx + r * 1.05, cy + r * 0.85), fill=(216, 194, 156, 255))
    elif kind == "asp":
        d.line((cx - r, cy, cx + r, cy), fill=ink, width=2)
        d.line((cx, cy - r, cx, cy + r), fill=ink, width=2)
    canvas.paste(layer, (x0, y0), layer)


def draw_planet_glyph(canvas, box, body: str, ink=(20, 18, 16)):
    x0, y0, x1, y1 = box
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    png_path = ROOT / "icons" / f"planet_{body.lower()}.png"
    if png_path.exists():
        im = Image.open(png_path).convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
        canvas.paste(im, (x0, y0), im)
        return
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = w / 2.0, h / 2.0
    r = min(w, h) * 0.30
    lw = 2
    if body == "Sol":
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=ink, width=lw)
        d.ellipse((cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5), fill=ink)
    elif body == "Luna":
        d.pieslice((cx - r, cy - r, cx + r, cy + r), 90, 270, fill=ink)
        d.ellipse((cx - r * 0.25, cy - r * 0.95, cx + r * 1.15, cy + r * 0.95), fill=(216, 194, 156, 255))
    elif body == "Mer":
        d.ellipse((cx - r * 0.85, cy - r * 0.2, cx + r * 0.85, cy + r * 1.5), outline=ink, width=lw)
        d.line((cx, cy + r * 1.5, cx, h - 1), fill=ink, width=lw)
        d.line((cx - r * 0.7, cy + h * 0.38, cx + r * 0.7, cy + h * 0.38), fill=ink, width=lw)
        d.arc((cx - r * 0.8, 0, cx + r * 0.8, r * 1.2), 0, 180, fill=ink, width=lw)
    elif body == "Ven":
        d.ellipse((cx - r * 0.9, 1, cx + r * 0.9, 1 + r * 1.8), outline=ink, width=lw)
        d.line((cx, 1 + r * 1.8, cx, h - 1), fill=ink, width=lw)
        d.line((cx - r * 0.75, h * 0.74, cx + r * 0.75, h * 0.74), fill=ink, width=lw)
    elif body == "Mar":
        d.ellipse((cx - r * 0.85, h * 0.28, cx + r * 0.85, h - 1), outline=ink, width=lw)
        d.line((cx + r * 0.55, h * 0.38, w - 2, 2), fill=ink, width=lw)
        d.line((w - 6, 2, w - 2, 2), fill=ink, width=lw)
        d.line((w - 2, 2, w - 2, 6), fill=ink, width=lw)
    elif body == "Jup":
        d.arc((2, 2, cx + r * 0.4, cy + r * 0.4), 180, 360, fill=ink, width=lw)
        d.line((2, cy + r * 0.4, w - 2, cy + r * 0.4), fill=ink, width=lw)
        d.line((cx + r * 0.4, 2, cx + r * 0.4, h - 1), fill=ink, width=lw)
    else:
        d.line((cx - r * 0.5, 2, cx - r * 0.5, h - 2), fill=ink, width=lw)
        d.line((2, cy - r * 0.3, cx + r * 0.4, cy - r * 0.3), fill=ink, width=lw)
        d.arc((cx - r * 0.5, cy - r * 0.1, w - 2, h - 1), 240, 120, fill=ink, width=lw)
    canvas.paste(layer, (x0, y0), layer)


def draw_zodiac_sign_glyph(canvas, box, sign: str, ink=(20, 18, 16)):
    x0, y0, x1, y1 = box
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    png_path = ROOT / "icons" / f"sign_{sign.lower()}.png"
    if png_path.exists():
        im = Image.open(png_path).convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
        canvas.paste(im, (x0, y0), im)
        return
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pad, lw = 2, 2
    if sign == "ARIES":
        d.arc((pad, pad, w / 2 + 1, h * 0.75), 160, 360, fill=ink, width=lw)
        d.arc((w / 2 - 1, pad, w - pad, h * 0.75), 180, 20, fill=ink, width=lw)
        d.line((w / 2, pad + 2, w / 2, h - pad), fill=ink, width=lw)
    elif sign == "TAURUS":
        d.ellipse((pad + 2, h * 0.35, w - pad - 2, h - pad), outline=ink, width=lw)
        d.arc((pad + 1, pad - 2, w - pad - 1, h * 0.55), 0, 180, fill=ink, width=lw)
    elif sign == "GEMINI":
        d.line((pad + 3, pad + 1, w - pad - 3, pad + 1), fill=ink, width=lw)
        d.line((pad + 3, h - pad - 1, w - pad - 3, h - pad - 1), fill=ink, width=lw)
        d.line((w * 0.33, pad + 1, w * 0.33, h - pad - 1), fill=ink, width=lw)
        d.line((w * 0.67, pad + 1, w * 0.67, h - pad - 1), fill=ink, width=lw)
    elif sign == "CANCER":
        d.arc((pad + 1, pad + 1, w * 0.72, h * 0.58), 180, 360, fill=ink, width=lw)
        d.ellipse((pad + 1, pad + 2, pad + 6, pad + 7), outline=ink, width=lw)
        d.arc((w * 0.28, h * 0.42, w - pad - 1, h - pad - 1), 0, 180, fill=ink, width=lw)
        d.ellipse((w - pad - 6, h - pad - 7, w - pad - 1, h - pad - 2), outline=ink, width=lw)
    elif sign == "LEO":
        d.ellipse((pad + 1, h * 0.52, pad + 8, h - pad - 1), outline=ink, width=lw)
        d.arc((pad + 4, pad + 2, w - pad - 2, h * 0.85), 180, 350, fill=ink, width=lw)
        d.arc((w * 0.55, h * 0.45, w - pad, h - pad), 260, 110, fill=ink, width=lw)
    elif sign == "VIRGO":
        for i in range(3):
            x_i = pad + 2 + i * (w * 0.24)
            d.line((x_i, pad + 2, x_i, h - pad - 3), fill=ink, width=lw)
            d.arc((x_i, pad + 2, x_i + w * 0.24, h * 0.75), 180, 360, fill=ink, width=lw)
        d.arc((w * 0.45, h * 0.35, w - pad, h - pad), 270, 120, fill=ink, width=lw)
    elif sign == "LIBRA":
        d.line((pad + 1, h * 0.72, w - pad - 1, h * 0.72), fill=ink, width=lw)
        d.line((pad + 1, h * 0.52, w * 0.32, h * 0.52), fill=ink, width=lw)
        d.line((w * 0.68, h * 0.52, w - pad - 1, h * 0.52), fill=ink, width=lw)
        d.arc((w * 0.25, pad + 2, w * 0.75, h * 0.62), 180, 360, fill=ink, width=lw)
    elif sign == "SCORPIO":
        for i in range(3):
            x_i = pad + 2 + i * (w * 0.24)
            d.line((x_i, pad + 2, x_i, h - pad - 3), fill=ink, width=lw)
            d.arc((x_i, pad + 2, x_i + w * 0.24, h * 0.75), 180, 360, fill=ink, width=lw)
        d.line((w * 0.74, h * 0.4, w - pad, h - pad - 2), fill=ink, width=lw)
        d.line((w - pad - 4, h - pad - 2, w - pad, h - pad - 2), fill=ink, width=lw)
        d.line((w - pad, h - pad - 6, w - pad, h - pad - 2), fill=ink, width=lw)
    elif sign == "SAGITTARIUS":
        d.line((pad + 2, h - pad - 2, w - pad - 2, pad + 2), fill=ink, width=lw)
        d.line((w * 0.45, pad + 2, w - pad - 2, pad + 2), fill=ink, width=lw)
        d.line((w - pad - 2, pad + 2, w - pad - 2, h * 0.55), fill=ink, width=lw)
        d.line((pad + 3, h * 0.4, w * 0.6, h - pad - 3), fill=ink, width=lw)
    elif sign == "CAPRICORN":
        d.line((pad + 2, pad + 2, w * 0.55, h - pad - 2), fill=ink, width=lw)
        d.arc((w * 0.35, h * 0.25, w - pad, h - pad), 250, 140, fill=ink, width=lw)
    elif sign == "AQUARIUS":
        d.line((pad + 1, h * 0.36, w * 0.35, h * 0.22), fill=ink, width=lw)
        d.line((w * 0.35, h * 0.22, w * 0.65, h * 0.36), fill=ink, width=lw)
        d.line((w * 0.65, h * 0.36, w - pad - 1, h * 0.22), fill=ink, width=lw)
        d.line((pad + 1, h * 0.72, w * 0.35, h * 0.58), fill=ink, width=lw)
        d.line((w * 0.35, h * 0.58, w * 0.65, h * 0.72), fill=ink, width=lw)
        d.line((w * 0.65, h * 0.72, w - pad - 1, h * 0.58), fill=ink, width=lw)
    else:
        d.arc((-w * 0.45, pad + 1, w * 0.55, h - pad - 1), 270, 90, fill=ink, width=lw)
        d.arc((w * 0.45, pad + 1, w * 1.45, h - pad - 1), 90, 270, fill=ink, width=lw)
        d.line((pad + 1, h / 2, w - pad - 1, h / 2), fill=ink, width=lw)
    canvas.paste(layer, (x0, y0), layer)


def measure_label_with_pirata_k(draw, label: str, f_base, f_k) -> float:
    return sum(draw.textlength("k", font=f_k) if ch in ("k", "K") else draw.textlength(ch, font=f_base) for ch in label)


def draw_label_with_pirata_k(draw, x: float, y: float, label: str, f_base, f_k, ink) -> float:
    cur_x = x
    for ch in label:
        if ch in ("k", "K"):
            draw.text((cur_x, y + 1), "k", font=f_k, fill=ink)
            cur_x += draw.textlength("k", font=f_k)
        else:
            draw.text((cur_x, y), ch, font=f_base, fill=ink)
            cur_x += draw.textlength(ch, font=f_base)
    return cur_x


def _text_width(draw, text: str, font) -> float:
    bbox = draw.textbbox((0, 0), text, font=font)
    return max(float(draw.textlength(text, font=font)), float(bbox[2] - bbox[0]))


def _font_line_height(font, gap: int = 2) -> float:
    try:
        ascent, descent = font.getmetrics()
        return float(ascent + descent + gap)
    except Exception:
        return 14.0


def draw_weather_block(canvas, box, rows, base_y: int, ink=(20, 18, 16)):
    x0, y0, x1, y1 = box
    box_w, box_h = x1 - x0, y1 - y0
    layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)

    title = "National Weather"
    t_size = 39
    while t_size > 23:
        t_font = get_font("smokum", t_size)
        if _text_width(ldraw, title, t_font) <= box_w - 4:
            break
        t_size -= 1
    t_font = get_font("smokum", t_size)
    t_bbox = ldraw.textbbox((0, 0), title, font=t_font)
    title_x = 2
    weather_right_x = box_w - 2
    title_y = (base_y - y0) - t_bbox[1]
    ldraw.text((title_x, title_y), title, font=t_font, fill=ink)

    body_top = title_y + (t_bbox[3] - t_bbox[1]) + 10
    avail_h = max(20, box_h - body_top - 4)
    n_rows = max(1, len(rows))

    body_size = 19
    for cand in (19, 18, 17, 16, 15):
        f = get_font("unifraktur", cand)
        fk = get_font("pirata", cand)
        max_lbl = max((measure_label_with_pirata_k(ldraw, lbl, f, fk) for lbl, _, _ in rows), default=0)
        max_tmp = max((_text_width(ldraw, tmp, f) for _, _, tmp in rows), default=0)
        dash_x = title_x + max_lbl + 8
        dash_right = dash_x + _text_width(ldraw, "-", f)
        rh = max(ldraw.textbbox((0, 0), "Ag", font=f)[3] - ldraw.textbbox((0, 0), "Ag", font=f)[1], 1)
        if dash_right + 30 < weather_right_x - max_tmp - 6 and (rh + 2) * n_rows <= avail_h:
            body_size = cand
            break

    f = get_font("unifraktur", body_size)
    fk = get_font("pirata", body_size)
    max_lbl = max((measure_label_with_pirata_k(ldraw, lbl, f, fk) for lbl, _, _ in rows), default=0)
    dash_x = title_x + max_lbl + 8
    dash_right = dash_x + _text_width(ldraw, "-", f)
    row_h = max(ldraw.textbbox((0, 0), "Ag", font=f)[3] - ldraw.textbbox((0, 0), "Ag", font=f)[1], 1)
    step_y = avail_h / n_rows

    for idx, (lbl, desc, tmp) in enumerate(rows):
        y = body_top + idx * step_y + max(0.0, (step_y - row_h) * 0.35)
        if y + row_h > box_h:
            break
        tmp_w = _text_width(ldraw, tmp, f)
        temp_x = max(dash_right + 24, weather_right_x - tmp_w)
        draw_label_with_pirata_k(ldraw, title_x, y, lbl, f, fk, ink)
        ldraw.text((dash_x, y), "-", font=f, fill=ink)

        slot_left, slot_right = dash_right + 6, temp_x - 6
        slot_w = max(10.0, slot_right - slot_left)
        d_txt = desc
        while len(d_txt) > 2 and _text_width(ldraw, d_txt, f) > slot_w:
            d_txt = d_txt[:-1].rstrip()
        desc_x = slot_left + max(0.0, (slot_w - _text_width(ldraw, d_txt, f)) / 2.0)
        ldraw.text((desc_x, y), d_txt, font=f, fill=ink)
        ldraw.text((temp_x, y), tmp, font=f, fill=ink)

    canvas.paste(layer, (x0, y0), layer)

def draw_zodiac_block(canvas, draw, box, token_rows, base_y: int, ink=(20, 18, 16)):
    x0, y0, x1, y1 = box
    if SHOW_ZODIAC_GUIDE:
        draw.rectangle(box, outline=(170, 60, 60), width=1)

    t_font = get_font("unifraktur", 27)
    t_bbox = draw.textbbox((0, 0), "Zodiac * Aspects", font=t_font)
    title_y = base_y - t_bbox[1] + 5
    draw.text((x0 + 2, title_y), "Zodiac * Aspects", font=t_font, fill=ink)

    body_top = title_y + (t_bbox[3] - t_bbox[1]) + 10
    avail_h = max(20, y1 - body_top - 4)
    step_y = avail_h / max(1, len(token_rows))

    for idx, tokens in enumerate(token_rows[:4]):
        y = body_top + idx * step_y + max(0.0, (step_y - 18.0) * 0.25)
        cur_x = float(x0 + 2)
        font_size = 18
        for cand in (18, 17, 16, 15):
            rf = get_font("unifraktur", cand)
            est_w = sum(_text_width(draw, val, rf) if kind == "text" else 18.0 for kind, val in tokens)
            if cur_x + est_w <= x1 - 2:
                font_size = cand
                break

        rf = get_font("unifraktur", font_size)
        for kind, val in tokens:
            if kind == "icon":
                draw_astro_icon(canvas, (int(cur_x), int(y + 2), int(cur_x + 16), int(y + 18)), val, ink=ink)
                cur_x += 18.0
            elif kind == "sign":
                draw_zodiac_sign_glyph(canvas, (int(cur_x), int(y + 2), int(cur_x + 16), int(y + 18)), val, ink=ink)
                cur_x += 18.0
            else:
                draw.text((cur_x, y), val, font=rf, fill=ink)
                cur_x += draw.textlength(val, font=rf)


def _draw_justified_line(draw, x: float, y: float, line: str, target_w: float, font, ink, is_last: bool):
    words = line.split(" ")
    if is_last or len(words) <= 1:
        draw.text((x, y), line, font=font, fill=ink)
        return
    words_w = sum(_text_width(draw, w, font) for w in words)
    gaps = len(words) - 1
    extra = target_w - words_w
    if extra <= 0 or extra > gaps * 8:
        draw.text((x, y), line, font=font, fill=ink)
        return
    cur_x = x
    step = extra / gaps
    base_space = draw.textlength(" ", font=font)
    for i, w in enumerate(words):
        draw.text((cur_x, y), w, font=font, fill=ink)
        cur_x += _text_width(draw, w, font)
        if i < gaps:
            cur_x += base_space + step


def _wrap_to_pixel_width(draw, text: str, max_w: float, font) -> list[str]:
    safe_w = max(40.0, max_w - 8.0)
    lines = []
    for para in text.split("\n"):
        words = para.split()
        cur = []
        for w in words:
            trial = " ".join(cur + [w])
            if not cur or _text_width(draw, trial, font) <= safe_w:
                cur.append(w)
            else:
                lines.append(" ".join(cur))
                cur = [w]
        if cur:
            lines.append(" ".join(cur))
    return lines


def draw_edition_block(canvas, draw, box, issue_no: int, today_dt: date, today_sign: str, base_y: int, ink=(20, 18, 16)):
    x0, y0, x1, y1 = box
    box_w, box_h = x1 - x0, y1 - y0
    layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)

    title = "FIRST-SECOND EDITION"
    t_font = get_font("ewert", 17)
    while t_font.size > 11 and _text_width(ldraw, title, t_font) > box_w - 4:
        t_font = get_font("ewert", t_font.size - 1)
    t_bbox = ldraw.textbbox((0, 0), title, font=t_font)
    title_w = _text_width(ldraw, title, t_font)
    title_left = max(2.0, (box_w - title_w) / 2.0)
    title_cx = box_w / 2.0
    title_y = (base_y - y0) - t_bbox[1] + 7

    ldraw.text((title_left, title_y), title, font=t_font, fill=ink)
    ey = title_y + (t_bbox[3] - t_bbox[1]) + 4

    issue_line = f"N° {issue_no:07d} - {today_dt.strftime('%d/%m')} - BE"
    i_font = get_font("unifraktur", 20)
    while i_font.size > 12 and _text_width(ldraw, issue_line, i_font) > box_w - 4:
        i_font = get_font("unifraktur", i_font.size - 1)
    iw = _text_width(ldraw, issue_line, i_font)
    ldraw.text((title_cx - iw / 2.0, ey), issue_line, font=i_font, fill=ink)
    ey += ldraw.textbbox((0, 0), issue_line, font=i_font)[3] + 4

    t_size, s_size, icon_sz = 22, 14, 16
    while True:
        f_today = get_font("pirata", t_size)
        f_in = get_font("unifraktur", max(11, t_size - 4))
        f_sign = get_font("ewert", s_size)
        total_w = (
            _text_width(ldraw, "TODAY ", f_today)
            + icon_sz
            + _text_width(ldraw, " in ", f_in)
            + _text_width(ldraw, today_sign, f_sign)
        )
        if total_w <= box_w - 4 or t_size <= 12:
            break
        t_size -= 1
        s_size = max(9, s_size - 1)
        icon_sz = max(12, icon_sz - 1)

    tx = title_cx - total_w / 2.0
    ldraw.text((tx, ey), "TODAY ", font=f_today, fill=ink)
    tx += _text_width(ldraw, "TODAY ", f_today)
    draw_astro_icon(layer, (int(tx), int(ey + 2), int(tx + icon_sz), int(ey + 2 + icon_sz)), "sol", ink=ink)
    tx += icon_sz + 2
    ldraw.text((tx, ey + 2), "in ", font=f_in, fill=ink)
    tx += _text_width(ldraw, "in ", f_in)
    ldraw.text((tx, ey + 4), today_sign, font=f_sign, fill=ink)
    ey += ldraw.textbbox((0, 0), "TODAY", font=f_today)[3] + 5

    note_text = (
        "Letters or vibes to the Editor\n"
        'should be sent "by owl post"\n'
        "and with a clear mind to\n"
        "The Daily Prophet - UK"
    )
    
    avail_h = max(16.0, float(box_h - ey - 2))
    pad_x = 4.0
    col_w = max(80.0, box_w - pad_x * 2.0)

    chosen_font = get_font("unifraktur", 15)
    chosen_lines = _wrap_to_pixel_width(ldraw, note_text, col_w + 8.0, chosen_font)
    chosen_gap = 1
    for cand_size in (14, 13, 12, 11, 10):
        nf = get_font("unifraktur", cand_size)
        lines = _wrap_to_pixel_width(ldraw, note_text, col_w + 8.0, nf)
        gap = 1
        line_step = _font_line_height(nf, gap=gap)
        if len(lines) * line_step - gap <= avail_h:
            chosen_font = nf
            chosen_lines = lines
            chosen_gap = gap
            break

    line_step = _font_line_height(chosen_font, gap=chosen_gap)
    ny = float(ey)
    for line in chosen_lines:
        if ny + line_step - chosen_gap > box_h:
            break
        lw = _text_width(ldraw, line, chosen_font)
        lx = max(pad_x, (box_w - lw) / 2.0)
        ldraw.text((lx, ny), line, font=chosen_font, fill=ink)
        ny += line_step

    canvas.paste(layer, (x0, y0), layer)
    
def draw_planets_block(canvas, draw, box, planet_rows, center_box, ink=(20, 18, 16)):
    x0, y0, x1, y1 = box
    rows = planet_rows[:7]
    if not rows:
        return
    cy0, cy1 = center_box
    avail_h = max(20.0, float(cy1 - cy0))
    step_y = avail_h / len(rows)
    glyph_sz = min(20, max(14, int(step_y * 0.85)))
    f_digit = get_font("unifraktur", 22)
    f_ns = get_font("unifraktur", 20)
    f_dm = get_font("unifraktur", 22)
    right_edge = float(x1 - 2)

    for idx, (body, digit, sign_name, ns, dm) in enumerate(rows):
        row_top = cy0 + idx * step_y + max(0.0, (step_y - glyph_sz) * 0.5)
        digit_w = draw.textlength(digit, font=f_digit)
        ns_w = draw.textlength(ns, font=f_ns)
        dm_w = draw.textlength(dm, font=f_dm)
        group_w = glyph_sz + 2 + digit_w + 2 + glyph_sz + 2 + ns_w + dm_w
        cur_x = max(float(x0 + 1), right_edge - group_w)

        draw_planet_glyph(canvas, (int(cur_x), int(row_top), int(cur_x + glyph_sz), int(row_top + glyph_sz)), body, ink=ink)
        cur_x += glyph_sz + 2
        draw.text((cur_x, row_top - 1), digit, font=f_digit, fill=ink)
        cur_x += digit_w + 2
        draw_zodiac_sign_glyph(canvas, (int(cur_x), int(row_top), int(cur_x + glyph_sz), int(row_top + glyph_sz)), sign_name, ink=ink)
        cur_x += glyph_sz + 2
        draw.text((cur_x, row_top), ns, font=f_ns, fill=ink)
        cur_x += ns_w
        draw.text((cur_x, row_top - 1), dm, font=f_dm, fill=ink)

def ensure_vrt_tags(data: dict) -> dict:
    expected = {
        "A1_BODY": "[vrt]",
        "A2_BODY": "[SD]",
        "A3_BODY": "[vrt]",
    }
    for key, tag in expected.items():
        val = str(data.get(key, "")).strip()
        if not val:
            continue
        low = val.lower()
        if "[vrt]" in low or "[sd]" in low:
            continue
        data[key] = f"{val} {tag}"
    return data


def build_page(weather_rows, zodiac_token_rows, planet_rows, today_sign, output_path=OUT_PATH):
    today = date.today()
    issue_no = max(1, (today - EPOCH_DATE).days + 1)

    hx0, hy0, hx1, hy1 = ZONES["header"]
    h_img = load_asset("header").resize((hx1 - hx0, hy1 - hy0), Image.Resampling.LANCZOS)
    header_tint = sample_header_tint(h_img)

    cover_path = find_cover()
    cover_img = None
    if cover_path is not None:
        with Image.open(cover_path) as cov:
            cover_img = cov.convert("RGB")

    page_tint = sample_header_tint(cover_img) if cover_img is not None else header_tint

    canvas = build_parchment_background(
        WIDTH,
        HEIGHT,
        seed=int(today.strftime("%Y%m%d")),
        base_color=page_tint,
    )
    draw = ImageDraw.Draw(canvas)
    ink = (20, 18, 16)

    canvas.paste(h_img, (hx0, hy0), h_img)

    nx0, ny0, nx1, ny1 = ZONES["notice"]
    n_img = load_asset("notice").resize((nx1 - nx0, ny1 - ny0), Image.Resampling.LANCZOS)
    canvas.paste(n_img, (nx0, ny0), n_img)

    sx0, sy0, sx1, sy1 = ZONES["sun"]
    side = min(sx1 - sx0, sy1 - sy0)
    s_img = load_asset("sun").resize((side, side), Image.Resampling.LANCZOS)
    sy_centered = sy0 + ((sy1 - sy0) - side) // 2
    canvas.paste(s_img, (sx1 - side, sy_centered), s_img)

    base_y = ZONES["notice"][1] + 6
    draw_weather_block(canvas, ZONES["weather"], weather_rows, base_y, ink=ink)
    draw_zodiac_block(canvas, draw, ZONES["zodiac"], zodiac_token_rows, base_y, ink=ink)
    draw_edition_block(canvas, draw, ZONES["edition"], issue_no, today, today_sign, base_y, ink=ink)
    draw_planets_block(
        canvas,
        draw,
        ZONES["planets"],
        planet_rows,
        center_box=(sy_centered, sy_centered + side),
        ink=ink,
    )

    bx0, by0, bx1, by1 = ZONES["news"]
    frame_w = 6
    cover_path = find_cover()
    if cover_path is not None:
        with Image.open(cover_path) as cov:
            avail_w = (bx1 - bx0) - frame_w * 2
            avail_h = (by1 - by0) - frame_w * 2
            fitted = ImageOps.contain(
                cov.convert("RGB"),
                (avail_w, avail_h),
                method=Image.Resampling.LANCZOS,
            )
            px = bx0 + (bx1 - bx0 - fitted.width) // 2
            py = by0 + (by1 - by0 - fitted.height) // 2
            canvas.paste(fitted, (px, py))

            draw.rectangle(
                (
                    px - frame_w,
                    py - frame_w,
                    px + fitted.width + frame_w - 1,
                    py + fitted.height + frame_w - 1,
                ),
                outline=ink,
                width=frame_w,
            )
    else:
        draw.rectangle((bx0, by0, bx1, by1), outline=ink, width=frame_w)
    canvas.save(output_path, format="PNG")
    return output_path


def main():
    if EDITION_PATH.exists():
        data = json.loads(EDITION_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = ensure_vrt_tags(data)
            EDITION_PATH.write_text(
                json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

    today_dt = date.today()
    live_weather = fetch_weather_rows()
    sun_sign, zodiac_token_rows, planet_rows = build_zodiac_and_planets(today_dt)

    out = build_page(
        weather_rows=live_weather,
        zodiac_token_rows=zodiac_token_rows,
        planet_rows=planet_rows,
        today_sign=sun_sign,
        output_path=OUT_PATH,
    )
    print("Klaar:", out)


if __name__ == "__main__":
    main()
