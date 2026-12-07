import os
import pickle
import json

from dotenv import load_dotenv
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

load_dotenv()

# 1. SETTINGS
# Use the exact URL below for Blogger access
SCOPES = ['https://www.googleapis.com/auth/blogger']

MY_BLOG_ID = os.getenv("BLOGGER_BLOG_ID")

def get_service():
    """Authenticates the user and returns the Blogger API service."""
    if not MY_BLOG_ID:
        raise RuntimeError("BLOGGER_BLOG_ID is not configured.")

    creds = None

    token_json = os.getenv("BLOGGER_TOKEN_JSON")
    token_file = os.getenv("BLOGGER_TOKEN_FILE")
    if token_json:
        try:
            creds = Credentials.from_authorized_user_info(
                json.loads(token_json), SCOPES
            )
        except (json.JSONDecodeError, ValueError) as error:
            raise RuntimeError("BLOGGER_TOKEN_JSON is not valid OAuth token JSON.") from error
    elif token_file:
        try:
            creds = Credentials.from_authorized_user_file(token_file, SCOPES)
        except (OSError, ValueError) as error:
            raise RuntimeError(
                f"Could not load Blogger OAuth token file: {token_file}"
            ) from error
    elif os.path.exists('token.pickle'):
        with open('token.pickle', 'rb') as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if os.getenv("RENDER", "").lower() == "true":
                raise RuntimeError(
                    "Blogger OAuth credentials are missing or expired. Set "
                    "BLOGGER_TOKEN_JSON or BLOGGER_TOKEN_FILE in the hosting environment."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                'client_secret.json', SCOPES)
            creds = flow.run_local_server(port=0)

        if not token_json and not token_file:
            with open('token.pickle', 'wb') as token:
                pickle.dump(creds, token)

    return build('blogger', 'v3', credentials=creds)

def test_connection(blog_id):
    """Fetches blog info to verify the connection is working."""
    try:
        service = get_service()
        # Call the Blogger API to get blog details
        blog = service.blogs().get(blogId=blog_id).execute()
        
        print("\n" + "="*30)
        print("✅ CONNECTION SUCCESSFUL!")
        print(f"Blog Name:  {blog['name']}")
        print(f"Blog URL:   {blog['url']}")
        print(f"Total Posts: {blog['posts']['totalItems']}")
        print("="*30 + "\n")
        
    except Exception as e:
        print("\n" + "!"*30)
        print("❌ CONNECTION FAILED")
        print(f"Error type: {type(e).__name__}")
        print("!"*30 + "\n")

if __name__ == '__main__':
    test_connection(MY_BLOG_ID)
