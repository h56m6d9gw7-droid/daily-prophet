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


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def fetch_vrt_top_articles(limit: int = 3, max_chars_per_article: int = 1800) -> list[dict]:
    req = urllib.request.Request(VRT_RSS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_data = resp.read()
    root = ET.fromstring(xml_data)

    # Werkt voor zowel Atom (<entry>) als RSS (<item>)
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


def pick_gemini_model(api_key: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(api_key)}"
    with urllib.request.urlopen(url, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    usable = []
    for m in data.get("models", []):
        methods = m.get("supportedGenerationMethods", [])
        name = m.get("name", "")
        if "generateContent" in methods and name:
            short = name.replace("models/", "")
            usable.append(short)

    for preferred in ("flash", "pro"):
        for name in usable:
            if preferred in name.lower():
                print(f"Gekozen Gemini-model: {name}")
                return name

    if usable:
        print(f"Gekozen Gemini-model (eerste beschikbare): {usable[0]}")
        return usable[0]
    raise RuntimeError("Geen Gemini-modellen met generateContent gevonden voor deze API-key.")


def editor_with_gemini(articles: list[dict], api_key: str) -> dict:
    model = pick_gemini_model(api_key)
    prompt = (
        "Je bent de redacteur van The Daily Prophet (in het Engels voor de krant, met Muggle-titels behouden). "
        "Maak op basis van deze VRT NWS-artikelen een JSON-object met exact deze sleutels: "
        "A1_HEADLINE, A1_SUBHEADLINE, A1_ILLUSTRATION, A1_CAPTION, A1_BODY, "
        "A2_HEADLINE, A2_BODY, A3_HEADLINE, A3_BODY, CANON_HEADLINE, CANON_BODY, FLUFF_HEADLINE, FLUFF_BODY. "
        "Schrijf volwaardige, korte nieuwsberichten in A1_BODY, A2_BODY en A3_BODY (geen losse kop). "
        "Zet '[vrt]' aan het einde van A1_BODY, A2_BODY en A3_BODY. "
        "Zet GEEN '[vrt]' bij CANON_BODY of FLUFF_BODY. "
        "Geef alleen geldige JSON terug.\n\n"
        f"VRT artikelen:\n{json.dumps(articles, ensure_ascii=False)}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={urllib.parse.quote(api_key)}"
    )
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
            print("Gemini-redactie geslaagd.")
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
