import json
import os
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"
VRT_RSS_URL = "https://vrt.be/vrtnws/nl.rss.articles.xml"


def fetch_vrt_items(limit: int = 5) -> list[dict]:
    req = urllib.request.Request(
        VRT_RSS_URL,
        headers={"User-Agent": "Mozilla/5.0 (DailyProphetBot)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    items = []
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        desc = (item.findtext("description") or "").strip()
        items.append({"title": title, "description": desc})
    return items


def attach_vrt_tags(edition: dict) -> dict:
    for key in ("A1_BODY", "A2_BODY", "A3_BODY"):
        text = str(edition.get(key, "")).strip()
        if text and "[vrt]" not in text.lower():
            edition[key] = f"{text} [vrt]"
    # Zorg dat canon/fluff geen [vrt] krijgen
    for key in ("CANON_BODY", "FLUFF_BODY"):
        if key in edition:
            edition[key] = str(edition[key]).replace(" [vrt]", "").replace("[vrt]", "").strip()
    return edition


def editor_with_gemini(items: list[dict], api_key: str) -> dict:
    prompt = (
        "Je bent de redacteur van The Daily Prophet (in het Engels voor de krant, met Muggle-titels behouden). "
        "Maak op basis van deze VRT NWS-items een JSON-object met exact deze sleutels: "
        "A1_HEADLINE, A1_SUBHEADLINE, A1_ILLUSTRATION, A1_CAPTION, A1_BODY, "
        "A2_HEADLINE, A2_BODY, A3_HEADLINE, A3_BODY, CANON_HEADLINE, CANON_BODY, FLUFF_HEADLINE, FLUFF_BODY. "
        "Zet '[vrt]' aan het einde van A1_BODY, A2_BODY en A3_BODY. "
        "Zet GEEN '[vrt]' bij CANON_BODY of FLUFF_BODY. "
        "Geef alleen geldige JSON terug.\n\n"
        f"VRT items:\n{json.dumps(items, ensure_ascii=False)}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(raw_text)


def fallback_edition(items: list[dict]) -> dict:
    def pick(idx: int, fallback_t: str, fallback_d: str):
        if idx < len(items):
            return items[idx]["title"] or fallback_t, items[idx]["description"] or fallback_d
        return fallback_t, fallback_d

    t1, d1 = pick(0, "Muggle Dispatch", "Latest report from Brussels.")
    t2, d2 = pick(1, "Secondary Report", "Additional regional update.")
    t3, d3 = pick(2, "Briefing", "Short bulletin.")

    return {
        "A1_HEADLINE": t1,
        "A1_SUBHEADLINE": "Owl post summary from the Muggle wire",
        "A1_ILLUSTRATION": "Copper engraving of clerks sorting parchment dispatches",
        "A1_CAPTION": "Dispatches arriving at the Ministry desk.",
        "A1_BODY": f"{d1} [vrt]",
        "A2_HEADLINE": t2,
        "A2_BODY": f"{d2} [vrt]",
        "A3_HEADLINE": t3,
        "A3_BODY": f"{d3} [vrt]",
        "CANON_HEADLINE": "Ministry Archive Note",
        "CANON_BODY": "Auror offices remind owls to avoid crosswinds over the Channel.",
        "FLUFF_HEADLINE": "Cauldron Polish Craze",
        "FLUFF_BODY": "Shopkeepers report brisk sales of self-buffing pewter.",
    }


def main() -> None:
    items = fetch_vrt_items(limit=5)
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if api_key:
        try:
            edition = editor_with_gemini(items, api_key)
        except Exception as exc:
            print("Editor fallback door fout:", exc)
            edition = fallback_edition(items)
    else:
        print("Geen GEMINI_API_KEY gevonden; fallback-editie gebruikt.")
        edition = fallback_edition(items)

    edition = attach_vrt_tags(edition)
    EDITION_PATH.write_text(
        json.dumps(edition, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print("edition.json bijgewerkt.")


if __name__ == "__main__":
    main()
