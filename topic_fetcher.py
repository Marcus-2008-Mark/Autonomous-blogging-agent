# Fetch current Nigeria sports trends and supporting Google Trends context.
import requests
import os
import re
from dotenv import load_dotenv

load_dotenv()

SPORTS_KEYWORDS = [
    "football", "soccer", "basketball", "nba", "wnba", "tennis", "wta", "atp",
    "cricket", "rugby", "boxing", "ufc", "formula 1", "f1", "athletics",
    "olympics", "premier league", "champions league", "afcon", "fifa", "super eagles",
    "coco gauff", "ronaldo", "mbappe", "okoye", "gyokeres", "bruno fernandes",
    "match", " vs ", "versus", "standings", "transfer", "goal", "fixture",
    "score", "playoffs", "grand slam", "wrestling", "golf", "volleyball",
]


def is_sports_topic(topic):
    if not isinstance(topic, str) or not topic.strip():
        return False
    words = re.findall(r"\w+", topic.casefold(), flags=re.UNICODE)
    normalized_topic = f" {' '.join(words)} "
    normalized_keywords = (
        " ".join(re.findall(r"\w+", keyword.casefold(), flags=re.UNICODE))
        for keyword in SPORTS_KEYWORDS
    )
    return any(
        f" {keyword} " in normalized_topic for keyword in normalized_keywords
    )


def get_top_trending_topics_with_main_idea():
    api_key = os.getenv("SERPAPI_KEY")
    if not api_key:
        raise RuntimeError("SERPAPI_KEY is not configured.")

    url = "https://serpapi.com/search.json"
    params = {
        "engine": "google_trends_trending_now",
        "geo": "NG",
        "api_key": api_key
    }

    response = requests.get(url, params=params, timeout=(5, 25))
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError("SerpAPI returned an invalid response.")

    niche_results = []
    for item in data.get("trending_searches", []):
        topic = (item.get("query") or "").strip()
        if not topic or not is_sports_topic(topic):
            continue

        narratives = []
        for article in item.get("articles", [])[:5]:
            title = (article.get("title") or "").strip()
            snippet = (article.get("snippet") or "").strip()
            if title or snippet:
                narratives.append(f"{title}: {snippet}".strip(": "))
        main_idea = " ".join(narratives)
        if not main_idea:
            main_idea = ", ".join(item.get("trend_breakdown", [])[:3])

        niche_results.append({"topic": topic, "main_idea": main_idea})
        if len(niche_results) == 20:
            break

    return niche_results

if __name__ == "__main__":
    results = get_top_trending_topics_with_main_idea()
    print(f"\nCaptured {len(results)} trending sports topics")
    for i, res in enumerate(results, 1):
        print(f"{i}. {res['topic']}")
        print(f"   Main Idea: {res['main_idea'][:150]}...") 
