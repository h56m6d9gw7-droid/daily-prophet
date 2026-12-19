import html
import json
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"

DIRECT_RSS_URLS = [
    "https://www.vrt.be/vrtnws/nl.rss.articles.xml",
    "https://vrt.be/vrtnws/nl.rss.articles.xml",
    "https://vrtnws.be/nl.rss.articles.xml",
]

BACKUP_RSS_URLS = [
    "https://news.google.com/rss/search?q=site:vrt.be/vrtnws&hl=nl&gl=BE&ceid=BE:nl",
]

GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-1.5-flash",
]


def _clean_text(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    txt = html.unescape(txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    txt = re.sub(r"\s+VRT$", "", txt).strip()
    return txt


def _parse_rss(xml_bytes: bytes, limit: int) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []
    for item in root.findall(".//item")[:limit]:
        title = _clean_text(item.findtext("title") or "")
        desc = _clean_text(item.findtext("description") or "")
        if title or desc:
            items.append({"title": title, "description": desc})
    return items


def fetch_vrt_items(limit: int = 5) -> list[dict]:
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        "Accept-Language": "nl-BE,nl;q=0.9,en;q=0.8",
        "Referer": "https://www.vrt.be/vrtnws/nl.html",
    }

    for url in DIRECT_RSS_URLS:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                items = _parse_rss(resp.read(), limit)
            if items:
                print(f"VRT RSS ok ({len(items)} items) via {url}")
                return items
            print(f"VRT RSS leeg via {url}")
        except Exception as exc:
            print(f"VRT RSS fout via {url}: {type(exc).__name__}: {exc}")

    for url in BACKUP_RSS_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": headers["User-Agent"]})
            with urllib.request.urlopen(req, timeout=15) as resp:
                items = _parse_rss(resp.read(), limit)
            if items:
                print(f"VRT back-up ok ({len(items)} items) via Google News RSS")
                return items
        except Exception as exc:
            print(f"VRT back-up fout: {type(exc).__name__}: {exc}")

    return []


def attach_vrt_tags(edition: dict) -> dict:
    for key in ("A1_BODY", "A2_BODY", "A3_BODY"):
        text = str(edition.get(key, "")).strip()
        if text and "[vrt]" not in text.lower():
            edition[key] = f"{text} [vrt]"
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
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    body = json.dumps(payload).encode("utf-8")
    last_err = None

    for model in GEMINI_MODELS:
        for api_ver in ("v1beta", "v1"):
            url = (
                f"https://generativelanguage.googleapis.com/{api_ver}/models/"
                f"{model}:generateContent?key={urllib.parse.quote(api_key)}"
            )
            try:
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                print(f"Gemini ok via {api_ver}/{model}")
                return json.loads(raw_text)
            except Exception as exc:
                last_err = exc
                print(f"Gemini poging mislukt ({api_ver}/{model}): {type(exc).__name__}: {exc}")

    raise RuntimeError(f"Alle Gemini-modellen faalden: {last_err}")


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

    if items and api_key:
        try:
            edition = editor_with_gemini(items, api_key)
        except Exception as exc:
            print(f"Editor fallback door Gemini-fout: {type(exc).__name__}: {exc}")
            edition = fallback_edition(items)
    else:
        if not items:
            print("Geen VRT-items opgehaald; fallback-editie gebruikt.")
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
