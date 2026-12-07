from difflib import SequenceMatcher
import re
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlparse

from dotenv import load_dotenv

from blog_writer import ensure_inline_external_links, generate_full_content
from blogger import MY_BLOG_ID, get_service
from IMG_gen import get_blog_ready_image
from post_store import (
    claim_run,
    dashboard_snapshot,
    finish_published_run,
    get_agent_settings,
    is_topic_reserved,
    reserve_topic,
    update_run,
)
from redirection_links import get_all_redirection_links
from topic_fetcher import get_top_trending_topics_with_main_idea
from topic_fetcher import is_sports_topic

load_dotenv()


def _safe_http_url(value):
    parsed_url = urlparse(value or "")
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        return None
    return value


def build_internal_link_card(title, url):
    safe_url = _safe_http_url(url)
    if not safe_url:
        return ""
    return f'''
    <div style="background:#f0f7ff; border-left:5px solid #007bff; padding:15px; margin:20px 0; border-radius:0 6px 6px 0;">
        <strong style="color:#007bff; font-size:11px; text-transform:uppercase; letter-spacing:0.5px;">Read Also</strong><br/>
        <a href="{escape(safe_url, quote=True)}" style="text-decoration:none; color:#1a1a2e; font-weight:bold; font-size:15px; line-height:1.5;">{escape(title)}</a>
    </div>
    '''


def build_external_sources_block(external_links):
    if not external_links:
        return ""

    items_html = ""
    for index, item in enumerate(external_links, 1):
        safe_url = _safe_http_url(item.get("link"))
        title = item.get("title", "").strip()
        if not safe_url or not title:
            continue
        domain = urlparse(safe_url).netloc.removeprefix("www.")
        items_html += f'''
        <div style="display:flex; align-items:flex-start; gap:12px; padding:12px 0; border-bottom:1px solid #e8e8e8;">
            <span style="min-width:22px; height:22px; background:#007bff; color:#fff; border-radius:50%;
                         display:inline-flex; align-items:center; justify-content:center;
                         font-size:11px; font-weight:bold; flex-shrink:0; margin-top:2px;">{index}</span>
            <div>
                <a href="{escape(safe_url, quote=True)}" target="_blank" rel="noopener noreferrer"
                   style="text-decoration:none; color:#1a1a2e; font-weight:600; font-size:14px;
                          line-height:1.5; display:block;">{escape(title)}</a>
                <span style="font-size:12px; color:#888; margin-top:3px; display:block;">
                    Source: {escape(domain)}
                </span>
            </div>
        </div>
        '''

    if not items_html:
        return ""

    return f'''
    <div style="margin:40px 0 20px 0; padding:20px 24px; background:#fafafa;
                border:1px solid #e0e0e0; border-radius:8px;">
        <h3 style="margin:0 0 16px 0; font-size:14px; font-weight:700; color:#555;
                   text-transform:uppercase; letter-spacing:0.8px; border-bottom:2px solid #007bff;
                   padding-bottom:8px; display:inline-block;">
            Sources &amp; Further Reading
        </h3>
        {items_html}
    </div>
    '''


def inject_adsense_layout(article_html, image_data, links_data):
    img_tag = ""
    if image_data and _safe_http_url(image_data.get("url")):
        img_tag = f'''
        <div style="margin-bottom:25px; text-align:center;">
            <img src="{escape(image_data["url"], quote=True)}"
                 alt="{escape(image_data.get("alt", ""), quote=True)}"
                 title="{escape(image_data.get("title", ""), quote=True)}"
                 style="border-radius:8px; box-shadow:rgba(0,0,0,0.1) 0px 4px 10px; max-width:850px; width:100%;" />
        </div>
        '''

    if isinstance(links_data, dict):
        internal_links = links_data.get("internal", [])
        external_links = links_data.get("external", [])
    else:
        internal_links = []
        external_links = []

    paragraphs = article_html.split("</p>")
    rebuilt_html = ""
    link_index = 0
    for index, paragraph in enumerate(paragraphs):
        if index == len(paragraphs) - 1:
            rebuilt_html += paragraph
            continue

        rebuilt_html += paragraph + "</p>"
        if (index + 1) % 3 == 0 and link_index < len(internal_links):
            item = internal_links[link_index]
            rebuilt_html += build_internal_link_card(
                item.get("title", ""), item.get("link", "")
            )
            link_index += 1

    return img_tag + rebuilt_html + build_external_sources_block(external_links)


def _normalized_topic(topic):
    return " ".join(re.findall(r"\w+", topic.casefold(), flags=re.UNICODE))


def _topic_was_published(topic, published_titles):
    stop_words = {
        "a", "an", "and", "at", "fc", "football", "for", "in", "latest",
        "match", "news", "national", "of", "preview", "scores", "standings",
        "team", "the", "today", "vs", "versus",
    }
    topic_key = _normalized_topic(topic)
    if not topic_key:
        return False

    topic_words = set(topic_key.split()) - stop_words
    for title in published_titles:
        title_key = _normalized_topic(title)
        if topic_key == title_key:
            return True

        title_words = set(title_key.split()) - stop_words
        if topic_words and topic_words.issubset(title_words):
            return True
        if len(topic_words) >= 3 and title_words:
            overlap = len(topic_words & title_words)
            if overlap / max(len(topic_words), len(title_words)) >= 0.8:
                return True
        if len(topic_key) >= 12 and SequenceMatcher(
            None, topic_key, title_key
        ).ratio() >= 0.9:
            return True
    return False


def _get_published_posts(service):
    posts = []
    page_token = None
    while True:
        request = service.posts().list(
            blogId=MY_BLOG_ID,
            maxResults=500,
            status="LIVE",
            fields="items(title,published),nextPageToken",
            pageToken=page_token,
        )
        response = request.execute()
        posts.extend(
            {
                "title": post.get("title", "").strip(),
                "published": post.get("published"),
            }
            for post in response.get("items", [])
            if post.get("title")
        )
        page_token = response.get("nextPageToken")
        if not page_token:
            return posts


def _count_posts_published_on(posts, day, posting_timezone):
    count = 0
    for post in posts:
        published_at = post.get("published")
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
        if published.astimezone(posting_timezone).date().isoformat() == day:
            count += 1
    return count


def run_blog_pipeline(slot_id, scheduled_for, requested_topic=None):
    print(f"\nStarting scheduled blog run: {slot_id}")
    if not claim_run(slot_id, scheduled_for):
        print(f"Run {slot_id} was already processed; skipping.")
        return

    try:
        from app import POSTING_SLOTS, POSTING_TIMEZONE

        settings = get_agent_settings(POSTING_SLOTS)
        service = get_service()
        published_posts = _get_published_posts(service)
        run_date = datetime.now(POSTING_TIMEZONE).date().isoformat()
        live_published_today = _count_posts_published_on(
            published_posts, run_date, POSTING_TIMEZONE
        )
        published_today = max(
            live_published_today,
            dashboard_snapshot(run_date, [])["published_today"],
        )
        if published_today >= settings["daily_target"]:
            update_run(
                slot_id,
                status="skipped",
                message=(
                    f"Daily publishing target of {settings['daily_target']} "
                    "already reached"
                ),
                topic=requested_topic,
            )
            return

        update_run(slot_id, status="running", message="Fetching trending topics")
        results = get_top_trending_topics_with_main_idea()
        if not results:
            update_run(slot_id, status="failed", message="No trending topics found")
            return

        if requested_topic:
            if not is_sports_topic(requested_topic):
                update_run(
                    slot_id,
                    status="failed",
                    topic=requested_topic,
                    message="Requested topic is outside the sports-news policy",
                )
                return
            matching_topic = next(
                (
                    item
                    for item in results
                    if _normalized_topic(item.get("topic", ""))
                    == _normalized_topic(requested_topic)
                ),
                None,
            )
            results = [matching_topic] if matching_topic else [
                {"topic": requested_topic, "main_idea": ""}
            ]

        published_titles = [post["title"] for post in published_posts]
        for topic_data in results:
            topic = topic_data.get("topic", "").strip()
            main_idea = topic_data.get("main_idea", "").strip()
            topic_key = _normalized_topic(topic)
            if (
                not topic
                or not topic_key
                or not is_sports_topic(topic)
                or is_topic_reserved(topic_key)
            ):
                continue
            if _topic_was_published(topic, published_titles):
                print(f"Skipping previously published sports topic: {topic}")
                continue

            update_run(
                slot_id,
                status="running",
                topic=topic,
                message="Gathering external sources",
            )
            links = get_all_redirection_links(service, topic)
            external_links = links.get("external", [])
            if not any(
                item.get("title", "").strip()
                and _safe_http_url(item.get("link"))
                for item in external_links
            ):
                print(f"No valid external sources for {topic}; trying another topic.")
                continue

            update_run(slot_id, status="running", message="Generating article")
            article, meta = generate_full_content(topic, main_idea, external_links)
            if not article or len(article) < 100:
                print(f"AI returned insufficient content for {topic}; trying another topic.")
                continue

            article = ensure_inline_external_links(article, external_links)
            if not re.search(r"<a\b[^>]*\bhref=", article, flags=re.IGNORECASE):
                update_run(
                    slot_id,
                    status="failed",
                    topic=topic,
                    message="Article had no usable inline source link",
                )
                continue

            try:
                image_data = get_blog_ready_image(topic, main_idea)
            except Exception as error:
                print(
                    "Image generation failed; publishing without a hero image: "
                    f"{type(error).__name__}"
                )
                image_data = None
            final_blog_html = inject_adsense_layout(article, image_data, links)

            final_title = topic
            if "Title:" in meta:
                generated_title = meta.split("Title:", 1)[1].split("\n", 1)[0].strip()
                if generated_title:
                    final_title = generated_title

            if not reserve_topic(
                topic_key,
                topic,
                slot_id,
                daily_target=settings["daily_target"],
                live_published_today=live_published_today,
            ):
                continue

            update_run(
                slot_id,
                status="publishing",
                topic=topic,
                title=final_title,
                message="Publishing article to Blogger",
            )
            try:
                result = service.posts().insert(
                    blogId=MY_BLOG_ID,
                    body={"title": final_title, "content": final_blog_html},
                    isDraft=False,
                ).execute()
            except Exception as error:
                update_run(
                    slot_id,
                    status="uncertain",
                    topic=topic,
                    title=final_title,
                    message=(
                        f"Publish result is uncertain ({type(error).__name__}); "
                        "topic reserved to prevent duplicates. Check Blogger."
                    ),
                )
                print(
                    "Publishing result is uncertain "
                    f"({type(error).__name__}); verify the post in Blogger."
                )
                return

            finish_published_run(
                slot_id,
                topic_key,
                topic,
                final_title,
                result.get("url", ""),
            )
            print(f"SUCCESS: Post live at: {result.get('url')}")
            return

        update_run(
            slot_id,
            status="failed",
            message="No new topic with usable external sources was available",
        )
    except Exception as error:
        update_run(
            slot_id,
            status="failed",
            message=f"Run failed ({type(error).__name__}); check service logs",
        )
        print(f"Blog run failed ({type(error).__name__}); see secured service logs.")


if __name__ == "__main__":
    from app import run_server

    run_server()
