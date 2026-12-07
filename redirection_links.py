import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("NEWSDATA_API_KEY")
BLOG_ID = os.getenv("BLOGGER_BLOG_ID")

_TOPIC_STOP_WORDS = {
    "a", "an", "and", "at", "against", "fc", "for", "from", "in", "latest",
    "match", "news", "of", "on", "or", "preview", "score", "scores",
    "standings", "team", "the", "today", "transfer", "vs", "versus",
}


def _topic_terms(value):
    return {
        word
        for word in re.findall(r"\w+", value.casefold(), flags=re.UNICODE)
        if len(word) > 2 and word not in _TOPIC_STOP_WORDS
    }


def _source_matches_topic(topic, title, description=""):
    topic_terms = _topic_terms(topic)
    if not topic_terms:
        return False
    source_terms = _topic_terms(f"{title} {description}")
    return len(topic_terms & source_terms) >= min(2, len(topic_terms))


def get_blog_id(service=None):
    """Resolve the Blogger blog ID from env or the active service."""
    blog_id = os.getenv("BLOGGER_BLOG_ID") or os.getenv("BLOG_ID") or BLOG_ID

    if blog_id:
        return blog_id

    try:
        from blogger import MY_BLOG_ID
        if MY_BLOG_ID:
            return str(MY_BLOG_ID)
    except Exception:
        pass

    if service is not None:
        try:
            result = service.blogs().listByUser(userId='self').execute()
            items = result.get('items', [])
            if items:
                return str(items[0].get('id'))
        except Exception:
            pass

    return None


def get_internal_links(service, max_results=3):
    """
    Fetches the most recent live posts from your own Blogger account.
    """
    if service is None:
        return []

    blog_id = get_blog_id(service)
    if not blog_id:
        print("Warning: Could not determine Blogger blog ID for internal links.")
        return []

    try:
        result = service.posts().list(
            blogId=blog_id,
            maxResults=max_results,
            fields="items(title,url)",
            status="LIVE"
        ).execute()

        posts = result.get('items', [])
        internal_links = []
        for post in posts:
            title = post.get('title')
            url = post.get('url')
            if title and url:
                internal_links.append({
                    "title": title,
                    "link": url
                })
        return internal_links

    except Exception as e:
        print(f"Warning: Could not fetch internal links: {e}")
        return []


def get_external_news(api_key, topic, max_results=3):
    """
    Fetches recent English sports reporting matching the current topic.
    """
    if not api_key:
        print("Warning: NEWSDATA_API_KEY is not configured; external links are unavailable.")
        return []
    if not topic:
        return []

    url = "https://newsdata.io/api/1/latest"
    params = {
        'apikey': api_key,
        'q': topic,
        'language': 'en',
        'category': 'sports'
    }

    try:
        response = requests.get(url, params=params, timeout=(5, 15))
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise RuntimeError("NewsData returned an invalid response.")
    except Exception as error:
        print(f"NewsData request failed ({type(error).__name__}).")
        return []

    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    now = datetime.now(timezone.utc)
    recent_sports_articles = []
    for article in data.get("results", []):
        categories = article.get("category") or []
        if isinstance(categories, str):
            categories = [categories]
        if not any(
            str(category).casefold() == "sports"
            for category in categories
        ):
            continue

        published_at = article.get("pubDate")
        if not published_at:
            continue
        try:
            published = datetime.fromisoformat(
                published_at.replace("Z", "+00:00")
            )
        except (AttributeError, TypeError, ValueError):
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        if published < cutoff or published > now + timedelta(minutes=10):
            continue

        title = article.get("title")
        link = article.get("link")
        parsed_link = urlparse(link or "")
        description = article.get("description") or ""
        if (
            title
            and parsed_link.scheme in {"http", "https"}
            and parsed_link.netloc
            and _source_matches_topic(topic, title, description)
        ):
            recent_sports_articles.append({
                "title": title,
                "link": link,
                "description": description,
                "published_at": published.isoformat(),
                "category": "sports",
            })

    recent_sports_articles.sort(
        key=lambda article: article["published_at"], reverse=True
    )
    if not recent_sports_articles:
        print("NewsData returned no fresh, topic-relevant sports articles.")
    return recent_sports_articles[:max_results]


def get_all_redirection_links(service, topic):
    """
    Combines internal blog links and external news links.
    Returns the shape expected by the publishing workflow:
    {
        "internal": [{"title": "...", "link": "..."}],
        "external": [{"title": "...", "link": "...", "source": "bbc.com"}]
    }
    """
    structured_links = {
        "internal": [],
        "external": []
    }

    for item in get_internal_links(service):
        structured_links["internal"].append({
            "title": item["title"],
            "link": item["link"]
        })

    for item in get_external_news(API_KEY, topic):
        try:
            domain = urlparse(item["link"]).netloc.replace("www.", "")
        except Exception:
            domain = "external source"
        structured_links["external"].append({
            "title": item["title"],
            "link": item["link"],
            "source": domain,
            "description": item.get("description", "")
        })

    return structured_links


if __name__ == "__main__":
    print("This file is intended to be imported by main.py")