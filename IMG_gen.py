import requests
import os
import cloudinary
import cloudinary.uploader
from PIL import Image
from io import BytesIO
from topic_fetcher import get_top_trending_topics_with_main_idea
from dotenv import load_dotenv

load_dotenv()

# Cloudinary Configuration
cloudinary.config(
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key = os.getenv("CLOUDINARY_API_KEY"),
    api_secret = os.getenv("CLOUDINARY_API_SECRET"),
    secure = True
)

SERPAPI_KEY = os.getenv("SERPAPI_KEY")

def get_images(query):
    if not SERPAPI_KEY:
        return []
    url = "https://serpapi.com/search.json"
    params = {"engine": "google_images", "q": query, "api_key": SERPAPI_KEY}
    try:
        response = requests.get(url, params=params, timeout=(5, 20))
        response.raise_for_status()
        return response.json().get("images_results", [])
    except Exception as error:
        print(f"Image search failed ({type(error).__name__}).")
        return []

def download_and_upload_to_cloudinary(image_url, public_id):
    """
    Downloads the image, optimizes it locally, then uploads to Cloudinary.
    """
    try:
        # 1. Download
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(image_url, headers=headers, timeout=10)
        if resp.status_code != 200: return None

        # 2. Optimize Locally (Optional but good for bandwidth)
        img = Image.open(BytesIO(resp.content))
        img = img.convert("RGB")
        temp_path = "temp_img.jpg"
        img.save(temp_path, "JPEG", quality=80)

        # 3. Upload to Cloudinary
        upload_result = cloudinary.uploader.upload(
            temp_path, 
            public_id = public_id,
            folder = "blog_images"
        )

        # Cleanup temp file
        if os.path.exists(temp_path): os.remove(temp_path)

        # Return the secure HTTPS URL
        return upload_result.get("secure_url")
    except Exception as e:
        print(f"Cloudinary upload failed ({type(e).__name__}).")
        return None

def get_blog_ready_image(topic, main_idea):
    print("[LOG] Starting Cloudinary image pipeline...")
    
    query = f"{topic} football match action"
    images = get_images(query)
    
    if not images: return None

    # Use topic as the ID so it's SEO friendly
    clean_id = topic.lower().replace(" ", "_")[:50]

    for img in images[:3]:
        url = img.get("original") or img.get("thumbnail")
        cloudinary_url = download_and_upload_to_cloudinary(url, clean_id)
        
        if cloudinary_url:
            print(f"[LOG] Image hosted at: {cloudinary_url}")
            return {
                "url": cloudinary_url, # This is the real web link!
                "alt": f"{topic} match highlights",
                "title": f"Live coverage of {topic}"
            }
    return None
if __name__ == "__main__":

    results = get_top_trending_topics_with_main_idea()

    if not results:
        print("No trending topics found")
        exit()

    first = results[0]

    topic = first["topic"]
    main_idea = first["main_idea"]

    result = get_blog_ready_image(topic, main_idea)

    if result:
        print("\n=== FINAL RESULT ===")
        print("Image URL:", result["url"])
        print("ALT:", result["alt"])
        print("TITLE:", result["title"])

        print("\n=== BLOGGER HTML ===\n")

        print(f'''
<img src="{result["url"]}"
     alt="{result["alt"]}"
     title="{result["title"]}"
     style="width:100%; max-width:900px; height:auto;" />
''')

    else:
        print("Image pipeline failed.")