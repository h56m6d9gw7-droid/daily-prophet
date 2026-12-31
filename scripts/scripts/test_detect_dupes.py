import base64
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "dupe_boxes_preview.png"

BLOCKED_MODEL_PARTS = (
    "tts", "audio", "image", "imagen", "veo", "embedding", "aqa", "lyria",
)


def list_vision_models(api_key: str) -> list[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(api_key)}"
    with urllib.request.urlopen(url, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    usable = []
    for m in data.get("models", []):
        methods = m.get("supportedGenerationMethods", [])
        name = m.get("name", "").replace("models/", "")
        if "generateContent" not in methods or not name:
            continue
        low = name.lower()
        if any(bad in low for bad in BLOCKED_MODEL_PARTS):
            continue
        usable.append(name)

    def rank(name: str) -> tuple[int, str]:
        low = name.lower()
        if "2.5-flash" in low and "lite" not in low:
            return (0, name)
        if "flash-latest" in low:
            return (1, name)
        if "flash" in low:
            return (2, name)
        return (3, name)

    usable.sort(key=rank)
    return usable


def get_box_coords(b: dict) -> list[int] | None:
    for key in ("box_2d", "box"):
        coords = b.get(key)
        if isinstance(coords, list) and len(coords) == 4:
            return coords
    return None


def detect_boxes(image_path: Path, api_key: str) -> tuple[str, list[dict]]:
    models = list_vision_models(api_key)
    if not models:
        raise RuntimeError("Geen geschikte Gemini-modellen gevonden op deze key.")

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((1400, 1800))
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=85)
        img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    prompt = (
        "Inspect this newspaper cover for duplicated, near-identical, or garbled/repeated "
        "text columns or paragraphs side by side or nearby (for example, the same article body "
        "appearing twice in adjacent columns). Also flag the single most suspicious repeated "
        "column if one clearly stands out. Return ONLY valid JSON in this exact format:\n"
        '{"boxes": [{"box_2d": [ymin, xmin, ymax, xmax], "reason": "short note"}]}\n'
        "Use normalized integer coordinates from 0 to 1000. "
        'Only return {"boxes": []} if the page looks completely clean.'
    )

    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                {"text": prompt},
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    body = json.dumps(payload).encode("utf-8")

    last_err = None
    for model in models[:4]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={urllib.parse.quote(api_key)}"
        )
        try:
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.S)
            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError:
                print(f"[{model}] Geen geldige JSON; raw: {raw_text[:400]!r}")
                continue

            boxes = parsed.get("boxes") if isinstance(parsed, dict) else []
            valid = [b for b in boxes if isinstance(b, dict) and get_box_coords(b) is not None]
            if not valid:
                print(f"[{model}] 0 boxes; raw: {raw_text[:400]!r}")
            return model, valid
        except Exception as exc:
            last_err = exc
            print(f"Poging mislukt op {model}: {type(exc).__name__}: {exc}")

    raise RuntimeError(f"Geen model kon vakken teruggeven: {last_err}")

def select_patches(boxes: list[dict], max_patches: int = 3) -> list[dict]:
    coords = []
    for b in boxes:
        raw = b.get("box_2d") or b.get("box")
        if isinstance(raw, list) and len(raw) == 4:
            ymin, xmin, ymax, xmax = [int(v) for v in raw]
            coords.append((ymin, xmin, ymax, xmax, b))

    picked = []
    for ymin, xmin, ymax, xmax, b in coords:
        # Check of dit vak een "buur-paar" is met een al gekozen vak op dezelfde hoogte
        is_pair_dup = False
        for py0, px0, py1, px1, _ in picked:
            ov_y = max(0, min(ymax, py1) - max(ymin, py0))
            min_h = max(1, min(ymax - ymin, py1 - py0))
            if ov_y / min_h > 0.65 and abs(xmin - px0) > 80:
                is_pair_dup = True
                break
        if is_pair_dup:
            continue
        picked.append((ymin, xmin, ymax, xmax, b))
        if len(picked) >= max_patches:
            break

    return [item[4] for item in picked]

def main() -> None:
    if len(sys.argv) < 2:
        print("Gebruik: python scripts/test_detect_dupes.py <pad/naar/cover.jpg>")
        sys.exit(1)

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY ontbreekt.")

    src = Path(sys.argv[1])
    if not src.exists():
        raise FileNotFoundError(f"Bestand niet gevonden: {src}")

    model, boxes = detect_boxes(src, api_key)
    print(f"Model: {model} | Gevonden vakken: {len(boxes)}")

    with Image.open(src) as im:
        canvas = im.convert("RGB")
        w, h = canvas.size
        draw = ImageDraw.Draw(canvas)

        for i, b in enumerate(boxes, start=1):
            coords = get_box_coords(b)
            if not coords:
                continue
            ymin, xmin, ymax, xmax = [int(v) for v in coords]
            x0 = max(0, min(w - 1, int(xmin / 1000 * w)))
            y0 = max(0, min(h - 1, int(ymin / 1000 * h)))
            x1 = max(0, min(w, int(xmax / 1000 * w)))
            y1 = max(0, min(h, int(ymax / 1000 * h)))
            draw.rectangle((x0, y0, x1, y1), outline=(220, 30, 30), width=6)
            print(f"  [{i}] ({x0},{y0})-({x1},{y1}) | {b.get('reason', '')}")

    DEFAULT_OUT.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(DEFAULT_OUT, format="PNG")
    print(f"Preview opgeslagen in {DEFAULT_OUT}")


if __name__ == "__main__":
    main()
