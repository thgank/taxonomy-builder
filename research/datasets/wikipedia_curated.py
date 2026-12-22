from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from research.datasets.schema import ResearchDocument, write_jsonl


API_URL = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "taxonomy-research/1.0 (local research corpus builder)"

TOPIC_PAGES: dict[str, tuple[str, ...]] = {
    "space": (
        "Space exploration",
        "NASA",
        "Apollo program",
        "Hubble Space Telescope",
        "Mars rover",
        "International Space Station",
        "Moon landing",
        "Space Shuttle",
        "SpaceX",
        "Artemis program",
        "James Webb Space Telescope",
        "Planetary science",
        "Exoplanet",
        "Mars",
        "Satellite",
        "Rocket",
        "Astronaut",
        "Voyager program",
        "European Space Agency",
        "Blue Origin",
    ),
    "machine_learning": (
        "Machine learning",
        "Artificial intelligence",
        "Deep learning",
        "Neural network (machine learning)",
        "Reinforcement learning",
        "Supervised learning",
        "Unsupervised learning",
        "Decision tree learning",
        "Random forest",
        "Support vector machine",
        "Natural language processing",
        "Computer vision",
        "Data mining",
        "Feature engineering",
        "Gradient boosting",
        "Large language model",
        "Generative artificial intelligence",
        "Transformer (deep learning architecture)",
        "Bayesian network",
        "Cluster analysis",
    ),
    "sports": (
        "Association football",
        "Basketball",
        "Tennis",
        "Baseball",
        "Ice hockey",
        "Cricket",
        "Rugby union",
        "Volleyball",
        "Athletics (sport)",
        "Swimming (sport)",
        "Formula One",
        "Olympic Games",
        "FIFA World Cup",
        "National Basketball Association",
        "UEFA Champions League",
        "Marathon",
        "Golf",
        "Boxing",
        "Cycling",
        "Skiing",
    ),
    "medicine_health": (
        "Medicine",
        "Public health",
        "Epidemiology",
        "Vaccine",
        "Antibiotic",
        "Cardiology",
        "Neurology",
        "Oncology",
        "Diabetes",
        "Hypertension",
        "Surgery",
        "Mental health",
        "Nutrition",
        "Physical therapy",
        "Emergency medicine",
        "Intensive care medicine",
        "Pediatrics",
        "Radiology",
        "Pharmacology",
        "Infectious disease (medical specialty)",
    ),
    "cybersecurity": (
        "Computer security",
        "Cryptography",
        "Malware",
        "Phishing",
        "Ransomware",
        "Firewall (computing)",
        "Intrusion detection system",
        "Vulnerability (computing)",
        "Penetration test",
        "Authentication",
        "Authorization",
        "Data breach",
        "Denial-of-service attack",
        "Transport Layer Security",
        "Public-key cryptography",
        "Cyberattack",
        "Information security",
        "Security hacker",
        "Computer virus",
        "Zero-day vulnerability",
    ),
    "climate_energy": (
        "Climate change",
        "Global warming",
        "Renewable energy",
        "Solar power",
        "Wind power",
        "Hydroelectricity",
        "Nuclear power",
        "Fossil fuel",
        "Greenhouse gas",
        "Carbon dioxide",
        "Energy storage",
        "Electric vehicle",
        "Deforestation",
        "Air pollution",
        "Ocean acidification",
        "Sustainable energy",
        "Biofuel",
        "Geothermal energy",
        "Carbon capture and storage",
        "Environmental policy",
    ),
    "finance_business": (
        "Finance",
        "Investment",
        "Stock market",
        "Bond (finance)",
        "Banking",
        "Hedge fund",
        "Mutual fund",
        "Private equity",
        "Venture capital",
        "Corporate finance",
        "Financial risk",
        "Insurance",
        "Cryptocurrency",
        "Bitcoin",
        "Monetary policy",
        "Inflation",
        "Interest rate",
        "Accounting",
        "Market liquidity",
        "Derivative (finance)",
    ),
    "robotics": (
        "Robotics",
        "Robot",
        "Industrial robot",
        "Humanoid robot",
        "Autonomous robot",
        "Robotic surgery",
        "Mobile robot",
        "Unmanned aerial vehicle",
        "Self-driving car",
        "Robot Operating System",
        "Swarm robotics",
        "Machine vision",
        "Simultaneous localization and mapping",
        "Robot kinematics",
        "End effector",
        "Manipulator (device)",
        "Drone",
        "Automation",
        "Mechatronics",
        "Prosthesis",
    ),
    "video_games": (
        "Video game",
        "Video game industry",
        "Game design",
        "Game engine",
        "Esports",
        "Console game",
        "Arcade video game",
        "Role-playing video game",
        "First-person shooter",
        "Massively multiplayer online game",
        "Strategy video game",
        "Simulation video game",
        "Platformer",
        "Multiplayer video game",
        "Game artificial intelligence",
        "Unity (game engine)",
        "Unreal Engine",
        "Nintendo",
        "PlayStation",
        "Xbox",
    ),
    "politics_law": (
        "Democracy",
        "Election",
        "Parliament",
        "Constitution",
        "Supreme court",
        "International law",
        "Human rights",
        "Political party",
        "Federalism",
        "Public policy",
        "Diplomacy",
        "United Nations",
        "European Union",
        "Civil and political rights",
        "Criminal law",
        "Common law",
        "Separation of powers",
        "Referendum",
        "Governance",
        "Political science",
    ),
}


@dataclass(frozen=True)
class WikipediaFetchResult:
    docs: tuple[ResearchDocument, ...]
    skipped: tuple[dict, ...]


def build_wikipedia_corpus(
    output_path: str | Path,
    *,
    docs_per_category: int = 20,
    min_chars: int = 900,
    max_chars: int = 5000,
    sleep_sec: float = 0.1,
) -> WikipediaFetchResult:
    docs: list[ResearchDocument] = []
    skipped: list[dict] = []
    for label, titles in TOPIC_PAGES.items():
        kept = 0
        for title in titles:
            if kept >= docs_per_category:
                break
            try:
                resolved_title, text = fetch_wikipedia_extract(title)
            except Exception as exc:
                skipped.append({"label": label, "title": title, "reason": str(exc)})
                continue
            text = clean_extract(text, max_chars=max_chars)
            if len(text) < min_chars:
                skipped.append(
                    {
                        "label": label,
                        "title": title,
                        "resolved_title": resolved_title,
                        "reason": f"too_short:{len(text)}",
                    }
                )
                continue
            docs.append(
                ResearchDocument(
                    doc_id=f"{label}-{kept + 1:02d}",
                    title=resolved_title,
                    text=f"{resolved_title}\n\n{text}",
                    label=label,
                    labels=(label,),
                    source=f"https://en.wikipedia.org/wiki/{urllib.parse.quote(resolved_title.replace(' ', '_'))}",
                )
            )
            kept += 1
            if sleep_sec > 0:
                time.sleep(sleep_sec)
        if kept < docs_per_category:
            raise RuntimeError(f"Only fetched {kept}/{docs_per_category} documents for {label}")
    write_jsonl(output_path, docs)
    return WikipediaFetchResult(docs=tuple(docs), skipped=tuple(skipped))


def fetch_wikipedia_extract(title: str) -> tuple[str, str]:
    params = {
        "action": "query",
        "format": "json",
        "redirects": "1",
        "prop": "extracts",
        "explaintext": "1",
        "exsectionformat": "plain",
        "titles": title,
    }
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    pages = payload.get("query", {}).get("pages", {})
    if not pages:
        raise ValueError("empty query response")
    page = next(iter(pages.values()))
    if "missing" in page:
        raise ValueError("page missing")
    text = str(page.get("extract", "") or "")
    if not text.strip():
        raise ValueError("empty extract")
    return str(page.get("title") or title), text


def clean_extract(text: str, *, max_chars: int) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _cut_before_reference_sections(text)
    text = re.sub(r"\[[^\]]+\]", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = "\n\n".join(_clean_paragraph(paragraph) for paragraph in text.split("\n\n"))
    text = "\n\n".join(paragraph for paragraph in text.split("\n\n") if _is_content_paragraph(paragraph))
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars].rsplit(".", 1)[0].strip()
    return f"{clipped}." if clipped else text[:max_chars].strip()


def _cut_before_reference_sections(text: str) -> str:
    markers = (
        "\nSee also\n",
        "\nReferences\n",
        "\nExternal links\n",
        "\nFurther reading\n",
        "\nBibliography\n",
        "\nNotes\n",
    )
    cut = len(text)
    for marker in markers:
        idx = text.find(marker)
        if idx >= 0:
            cut = min(cut, idx)
    return text[:cut]


def _clean_paragraph(paragraph: str) -> str:
    lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
    return " ".join(lines)


def _is_content_paragraph(paragraph: str) -> bool:
    if len(paragraph) < 80:
        return False
    low = paragraph.lower()
    if low.startswith(("coordinates:", "isbn ", "doi:")):
        return False
    return True


def iter_topic_pages() -> Iterable[tuple[str, str]]:
    for label, titles in TOPIC_PAGES.items():
        for title in titles:
            yield label, title
