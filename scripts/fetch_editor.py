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
SCIENCEDAILY_RSS_URL = "https://www.sciencedaily.com/rss/top/science.xml"
SD_SEEN_PATH = ROOT / "data" / "sd_seen.json"
MIN_A1_CHARS = 700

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

HTTP_HEADERS = {
    "User-Agent": "DailyProphetBot/1.0 (+https://github.com/h56m6d9gw7-droid/daily-prophet)",
    "Accept-Language": "nl-BE,nl;q=0.9,en;q=0.8",
}


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    txt = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", txt).strip()


def _extract_link(node: ET.Element) -> str:
    for child in node:
        if _local_tag(child.tag) == "link":
            href = (child.attrib.get("href") or child.text or "").strip()
            rel = (child.attrib.get("rel") or "").lower()
            if href.startswith("http") and rel != "enclosure":
                return href
    return ""


def fetch_vrt_top_articles(limit: int = 2, max_chars_per_article: int = 1800) -> list[dict]:
    req = urllib.request.Request(VRT_RSS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_data = resp.read()
    root = ET.fromstring(xml_data)

    nodes = [el for el in root.iter() if _local_tag(el.tag) in ("entry", "item")][:limit]
    print(f"VRT root tag: {root.tag} | Gevonden nodes: {len(nodes)}")

    articles = []
    for node in nodes:
        title = ""
        desc = ""
        link = _extract_link(node)

        for child in node:
            t = _local_tag(child.tag)
            if t == "title" and child.text and not title:
                title = child.text.strip()
            elif t in ("summary", "description", "content") and child.text and not desc:
                desc = _clean_html(child.text)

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
                    if len(p.get_text(" ", strip=True)) > 40
                ]
                if paragraphs:
                    body_text = " ".join(paragraphs)
            except Exception as exc:
                print(f"Artikeltekst overgeslagen ({link}): {exc}")

        body_text = re.sub(r"\s+", " ", body_text)[:max_chars_per_article]
        if title:
            articles.append({
                "role": "vrt",
                "title": title,
                "text": body_text,
                "source": "VRT NWS",
                "tag": "[vrt]",
                "link": link,
            })
    return articles


SD_SEEN_PATH = ROOT / "data" / "sd_seen.json"


def _load_sd_seen(max_keep: int = 80) -> list[str]:
    if not SD_SEEN_PATH.exists():
        return []
    try:
        data = json.loads(SD_SEEN_PATH.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()][-max_keep:]
    except Exception:
        pass
    return []


def _save_sd_seen(keys: list[str], max_keep: int = 80) -> None:
    SD_SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    trimmed = list(dict.fromkeys(k for k in keys if k))[-max_keep:]
    SD_SEEN_PATH.write_text(
        json.dumps(trimmed, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def fetch_sciencedaily_top_article(
    max_chars: int = 1200,
    pool_size: int = 15,
    mark_seen: bool = True,
) -> dict | None:
    try:
        req = urllib.request.Request(SCIENCEDAILY_RSS_URL, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=15) as resp:
            xml_data = resp.read()

        root = ET.fromstring(xml_data)
        nodes = [el for el in root.iter() if _local_tag(el.tag) in ("entry", "item")][:pool_size]
        if not nodes:
            return None

        candidates = []
        for node in nodes:
            title = desc = ""
            link = _extract_link(node)
            for child in node:
                t = _local_tag(child.tag)
                if t == "title" and child.text and not title:
                    title = child.text.strip()
                elif t in ("summary", "description", "content") and child.text and not desc:
                    desc = _clean_html(child.text)
            if title:
                key = link or title.lower()
                candidates.append({
                    "key": key,
                    "title": title,
                    "text": desc[:max_chars],
                    "link": link,
                })

        if not candidates:
            return None

        seen = _load_sd_seen()
        seen_set = set(seen)

        # Kies het eerste nog niet eerder gebruikte artikel
        chosen = next((c for c in candidates if c["key"] not in seen_set), None)
        if chosen is None:
            # Fallback als alle 15 feed-items al gebruikt zijn: pak de oudste uit de pool
            chosen = candidates[-1]
            print("ScienceDaily: alle recente items al gezien, fallback op laatste in pool.")

        if mark_seen:
            seen.append(chosen["key"])
            _save_sd_seen(seen)

        return {
            "role": "science",
            "title": chosen["title"],
            "text": chosen["text"],
            "source": "ScienceDaily",
            "tag": "[SD]",
            "link": chosen["link"],
        }
    except Exception as exc:
        print(f"ScienceDaily overgeslagen: {type(exc).__name__}: {exc}")
        return None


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
        "Maak op basis van deze artikelen een JSON-object met exact deze sleutels: "
        "A1_HEADLINE, A1_SUBHEADLINE, A1_ILLUSTRATION, A1_CAPTION, A1_BODY, "
        "A2_HEADLINE, A2_BODY, A3_HEADLINE, A3_BODY, CANON_HEADLINE, CANON_BODY, FLUFF_HEADLINE, FLUFF_BODY. "
        "Gebruik de VRT NWS-artikelen (role='vrt') voor A1 en A3, en het ScienceDaily-artikel (role='science') voor A2. "
        "Schrijf volwaardige, korte nieuwsberichten in het Engels in A1_BODY, A2_BODY en A3_BODY. "
        "Zet '[vrt]' aan het einde van A1_BODY en A3_BODY. "
        "Zet '[SD]' aan het einde van A2_BODY (of '[vrt]' als A2 uit een VRT-fallback komt). "
        "Zet '[CN]' aan het einde van CANON_BODY. "
        "Zet '[WF]' aan het einde van FLUFF_BODY. "
        "Beschrijf A1_ILLUSTRATION altijd als een statische zwart-wit kopergravure of sepia-ets (engraving / etching / crosshatching) voor een krant — NOOIT als een 'moving photograph', video, animatie of foto. "
        "Geef alleen geldige JSON terug.\n\n"
        f"Artikelen:\n{json.dumps(articles, ensure_ascii=False)}"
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


def attach_source_tags(edition: dict, a2_is_sciencedaily: bool = True) -> dict:
    expected = {
        "A1_BODY": "[vrt]",
        "A2_BODY": "[SD]" if a2_is_sciencedaily else "[vrt]",
        "A3_BODY": "[vrt]",
    }
    for key, tag in expected.items():
        text = str(edition.get(key, "")).strip()
        if not text:
            continue
        text = re.sub(r"\s*\[(vrt|sd)\]\s*", " ", text, flags=re.IGNORECASE).strip()
        edition[key] = f"{text} {tag}".strip()

    for key in ("CANON_BODY", "FLUFF_BODY"):
        if key in edition:
            text = str(edition[key])
            edition[key] = re.sub(r"\s*\[(vrt|sd)\]\s*", " ", text, flags=re.IGNORECASE).strip()
    return edition


def fallback_edition(articles: list[dict], a2_is_sciencedaily: bool = True) -> dict:
    def pick(idx: int, fallback_t: str, fallback_d: str):
        if idx < len(articles):
            return articles[idx]["title"] or fallback_t, articles[idx]["text"] or fallback_d
        return fallback_t, fallback_d

    t1, d1 = pick(0, "Muggle Dispatch", "Latest report from Brussels.")
    t2, d2 = pick(1, "Secondary Report", "Additional science update.")
    t3, d3 = pick(2, "Briefing", "Short bulletin.")
    a2_tag = "[SD]" if a2_is_sciencedaily else "[vrt]"
    return {
        "A1_HEADLINE": t1,
        "A1_SUBHEADLINE": "Owl post summary from the Muggle wire",
        "A1_ILLUSTRATION": "Copper engraving of clerks sorting parchment dispatches",
        "A1_CAPTION": "Dispatches arriving at the Ministry desk.",
        "A1_BODY": f"{d1} [vrt]",
        "A2_HEADLINE": t2,
        "A2_BODY": f"{d2} {a2_tag}",
        "A3_HEADLINE": t3,
        "A3_BODY": f"{d3} [vrt]",
        "CANON_HEADLINE": "Ministry Archive Note",
        "CANON_BODY": "Auror offices remind owls to avoid crosswinds over the Channel.",
        "FLUFF_HEADLINE": "Cauldron Polish Craze",
        "FLUFF_BODY": "Shopkeepers report brisk sales of self-buffing pewter.",
    }


def main() -> None:
    vrt_articles: list[dict] = []
    try:
        vrt_articles = fetch_vrt_top_articles(limit=8)
        print(f"Opgehaald: {len(vrt_articles)} VRT-artikels")
    except Exception as exc:
        print(f"VRT scrape fout: {type(exc).__name__}: {exc}")

    sd_article = fetch_sciencedaily_top_article()
    a2_is_sciencedaily = sd_article is not None

    lead_article = next(
        (a for a in vrt_articles if len((a.get("text") or "").strip()) >= MIN_A1_CHARS),
        vert_articles[0] if vrt_articles else none,
    )

    articles: list[dict] = []
    if lead_article:
        articles.append(lead_article)
    if sd_article:
        articles.append(sd_article)
    elif len(vrt_articles) > 1:
        extra = next(((a for a in vrt_articles if a is not lead_article), vrt_articles[1])
        articles.append(extra)

    remaining = [a for a in vrt_articles if a is not lead_article]
    if remaining:
        articles.append(remaining[-1])

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if articles and api_key:
        try:
            edition = editor_with_gemini(articles, api_key)
        except Exception as exc:
            print(f"Editor fallback door Gemini-fout: {type(exc).__name__}: {exc}")
            edition = fallback_edition(articles, a2_is_sciencedaily=a2_is_sciencedaily)
    else:
        edition = fallback_edition(articles, a2_is_sciencedaily=a2_is_sciencedaily)

    edition = attach_source_tags(edition, a2_is_sciencedaily=a2_is_sciencedaily)
    EDITION_PATH.write_text(
        json.dumps(edition, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print("edition.json bijgewerkt.")


if __name__ == "__main__":
    main()
