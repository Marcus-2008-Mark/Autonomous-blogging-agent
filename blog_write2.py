import os
from dotenv import load_dotenv
from google import genai
from google.genai import types
from topic_fetcher import get_top_trending_topics_with_main_idea
import time

load_dotenv()

def clean_html_response(raw_text):
    """Strips out accidental markdown wrapper syntax from the AI model output."""
    if not raw_text:
        return ""
    cleaned = raw_text.strip()
    if cleaned.startswith("```html"):
        cleaned = cleaned[7:]
    elif cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    return cleaned.strip()

try:
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise ValueError("GEMINI_API_KEY not found in .env file")

    client = genai.Client(api_key=api_key)

    def build_article_prompt(topic, main_idea):
        return f"""
    Write a 1100-1400 word SEO-optimized blog article in clean HTML.

    TOPIC: {topic}

    MAIN CONTEXT:
    {main_idea}

    CONTENT TYPE DETECTION:
    - If topic is sports → include match analysis, team performance, fan reaction
    - If entertainment → include cultural impact, audience reception, industry effects

    STRICT OUTPUT:
    - HTML ONLY
    - No markdown formatting wrappers
    - No explanations outside content

    <h2>Why {topic} Is Trending in Nigeria</h2>

    <h2>What Actually Happened?</h2>

    <h2>Detailed Analysis</h2>

    <h2>Expert Insight</h2>

    <h2>Comparison With Similar Events</h2>

    <h2>Key Questions People Are Asking</h2>

    <h2>Future Outlook</h2>

    SEO REQUIREMENTS:
    - Use "{topic}" 6–10 times
    - Short paragraphs
    - High readability
    """

    def build_meta_prompt(topic):
        return f"""
    Generate SEO metadata.

    TOPIC: {topic}

    FORMAT:
    Title:
    Meta Description:
    Slug:
    """

    def generate_full_content(topic, main_idea):
        system_prompt = """
    You are a professional Nigerian SEO blog writer.
    Rules:
    - Output ONLY pure HTML markup
    - No markdown backticks (```html)
    - No explanations
    """
        article_prompt = build_article_prompt(topic, main_idea)
        meta_prompt = build_meta_prompt(topic)

        # Generating HTML Article
        article_response = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=article_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt
            )
        )

        # Generating Metadata
        meta_response = client.models.generate_content(
            model="gemini-1.5-flash",
            contents=meta_prompt
        )

        # Extract and sanitize text fields
        raw_article = article_response.text if article_response else ""
        article = clean_html_response(raw_article)
        meta = meta_response.text if meta_response else ""

        return article, meta

    def get_first_topic():
        results = get_top_trending_topics_with_main_idea()
        if not results or len(results) == 0:
            return None, None

        first = results[0]
        topic = first.get("topic")
        main_idea = first.get("main_idea", "No context available")
        return topic, main_idea

    if __name__ == "__main__":
        topic, main_idea = get_first_topic()

        if not topic:
            print("No topic found")
            exit()

        article, meta = generate_full_content(topic, main_idea)

        print("\n===== ARTICLE =====\n")
        print(article)

        print("\n===== META =====\n")
        print(meta)

except Exception as e:
    error_summary = str(e).split('.')[0].strip()
    print(f"Error during execution: {error_summary}")

    # Secure global placeholders for external routines reading this script
    article = ""
    meta = "Title: Manual Fallback\nMeta Description: Manual Input\nSlug: manual"

    written_Blog = input("\nGeneration failed. Enter blog content manually (or press Enter to skip): ")
    if written_Blog:
        article = written_Blog
        with open("manual_blog_content.html", "w", encoding="utf-8") as f:
            f.write(written_Blog)
        print("Blog content received and saved.")
