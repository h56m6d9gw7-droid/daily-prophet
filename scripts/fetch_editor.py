 import json
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"
VRT_RSS_URL = "https://www.vrt.be/vrtnws/nl.rss.articles.xml"

BLOCKED_MODEL_PARTS = (
    "tts",
    "audio",
    "image",
    "imagen",
    "veo",
    "embedding",
    "aqa",
    "lyria",
)


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def fetch_vrt_top_articles(limit: int = 3, max_chars_per_article: int = 1800) -> list[dict]:
    req = urllib.request.Request(VRT_RSS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_data = resp.read()
    root = ET.fromstring(xml_data)

    nodes = [el for el in root.iter() if _local_tag(el.tag) in ("entry", "item")][:limit]
    print(f"Root tag: {root.tag} | Gevonden nodes: {len(nodes)}")

    articles = []
    for node in nodes:
        title = ""
        desc = ""
        link = ""

        for child in node:
            t = _local_tag(child.tag)
            if t == "title" and child.text:
                title = child.text.strip()
            elif t in ("summary", "description", "content") and child.text and not desc:
                desc = BeautifulSoup(child.text, "html.parser").get_text(" ", strip=True)
            elif t == "link":
                if child.attrib.get("href"):
                    link = child.attrib["href"].strip()
                elif child.text:
                    link = child.text.strip()

        body_text = desc
        if link:
            try:
                a_req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(a_req, timeout=10) as a_resp:
                    html = a_resp.read()
                soup = BeautifulSoup(html, "html.parser")
                paragraphs = [
                    p.get_text(" ", strip=True)
                    for p in soup.select("article p, main p")
                    if len(p.get_text(strip=True)) > 40
                ]
                if paragraphs:
                    body_text = " ".join(paragraphs)
            except Exception as exc:
                print(f"Artikeltekst overgeslagen ({link}): {exc}")

        body_text = re.sub(r"\s+", " ", body_text)[:max_chars_per_article]
        if title:
            articles.append({"title": title, "text": body_text, "source": "VRT NWS", "link": link})
    return articles


def list_text_gemini_models(api_key: str) -> list[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(api_key)}"
    with urllib.request.urlopen(url, timeout=15) as resp:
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
        if "2.0-flash" in low and "lite" not in low:
            return (2, name)
        if "flash" in low:
            return (3, name)
        if "pro" in low:
            return (4, name)
        return (5, name)

    usable.sort(key=rank)
    print("Beschikbare tekst-modellen:", ", ".join(usable) if usable else "geen")
    return usable


def editor_with_gemini(articles: list[dict], api_key: str) -> dict:
    models = list_text_gemini_models(api_key)
    if not models:
        raise RuntimeError("Geen geschikte Gemini tekst-modellen gevonden.")

    prompt = (
        "Je bent de redacteur van The Daily Prophet (in het Engels voor de krant, met Muggle-titels behouden). "
        "Maak op basis van deze VRT NWS-artikelen een JSON-object met exact deze sleutels: "
        "A1_HEADLINE, A1_SUBHEADLINE, A1_ILLUSTRATION, A1_CAPTION, A1_BODY, "
        "A2_HEADLINE, A2_BODY, A3_HEADLINE, A3_BODY, CANON_HEADLINE, CANON_BODY, FLUFF_HEADLINE, FLUFF_BODY. "
        "Schrijf volwaardige, korte nieuwsberichten in het Engels in A1_BODY, A2_BODY en A3_BODY. "
        "Zet '[vrt]' aan het einde van A1_BODY, A2_BODY en A3_BODY. "
        "Zet GEEN '[vrt]' bij CANON_BODY of FLUFF_BODY. "
        "Geef alleen geldige JSON terug.\n\n"
        f"VRT artikelen:\n{json.dumps(articles, ensure_ascii=False)}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    body = json.dumps(payload).encode("utf-8")
    last_err = None

    for model in models[:5]:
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
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            print(f"Gemini-redactie geslaagd via {model}.")
            return json.loads(raw_text)
        except Exception as exc:
            last_err = exc
            print(f"Gemini poging mislukt ({model}): {type(exc).__name__}: {exc}")

    raise RuntimeError(f"Geen Gemini-tekstmodel kon de JSON maken: {last_err}")


def attach_vrt_tags(edition: dict) -> dict:
    for key in ("A1_BODY", "A2_BODY", "A3_BODY"):
        text = str(edition.get(key, "")).strip()
        if text and "[vrt]" not in text.lower():
            edition[key] = f"{text} [vrt]"
    for key in ("CANON_BODY", "FLUFF_BODY"):
        if key in edition:
            edition[key] = str(edition[key]).replace(" [vrt]", "").replace("[vrt]", "").strip()
    return edition


def fallback_edition(articles: list[dict]) -> dict:
    def pick(idx: int, fallback_t: str, fallback_d: str):
        if idx < len(articles):
            return articles[idx]["title"] or fallback_t, articles[idx]["text"] or fallback_d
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
    try:
        articles = fetch_vrt_top_articles(limit=3)
        print(f"Opgehaald: {len(articles)} VRT-artikels")
    except Exception as exc:
        print(f"VRT scrape fout: {type(exc).__name__}: {exc}")
        articles = []

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if articles and api_key:
        try:
            edition = editor_with_gemini(articles, api_key)
        except Exception as exc:
            print(f"Editor fallback door Gemini-fout: {type(exc).__name__}: {exc}")
            edition = fallback_edition(articles)
    else:
        edition = fallback_edition(articles)

    edition = attach_vrt_tags(edition)
    EDITION_PATH.write_text(
        json.dumps(edition, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print("edition.json bijgewerkt.")


if __name__ == "__main__":
    main()
