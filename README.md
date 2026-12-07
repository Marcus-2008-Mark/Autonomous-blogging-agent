# AutoBlog

AutoBlog schedules three **sports-news article** publishing attempts each day at **08:00, 14:00, and 20:00 Africa/Lagos time**. The first unused sports trend with recent sports-category reporting is selected for each slot. It checks live Blogger titles as well as saved run history before selecting a topic. Successfully published topics are never selected again; a topic whose publish result is uncertain stays reserved until checked in Blogger.

Articles cover sports news only and include inline links to reporting published within the last 48 hours, plus a sources section. Sources must match the topic, be categorized as sports, and have a valid publication time and URL. If current, relevant reporting is unavailable, the topic is skipped rather than publishing uncited or unrelated material. A missed slot is not run later as a catch-up post.

## Run locally

1. Copy `.env.example` to `.env`; configure real API credentials and set a unique `ADMIN_PASSWORD` (at least 16 characters) and `SECRET_KEY` (at least 32 random characters). Never commit `.env` or OAuth tokens.
2. Install dependencies: `python -m pip install -r requirements.txt`.
3. Configure Blogger OAuth credentials. Locally, OAuth can create `token.pickle`; Git ignores this file. For hosting, export it to `blogger_token.json` and store it as a secret environment variable.
4. Run `python main.py`. This starts the scheduler and dashboard, then opens the local sign-in page in your default browser. Sign in with `ADMIN_PASSWORD`. You can also run `python app.py` for the same behavior.

For a presentation that must not publish live posts, run `$env:DASHBOARD_ONLY="true"; python app.py` in PowerShell (or `DASHBOARD_ONLY=true python app.py` in a POSIX shell). This binds the dashboard to localhost and disables the scheduler. Set `AUTO_OPEN_BROWSER=false` to prevent the local browser from opening automatically. Hosted services do not open a browser.

The dashboard updates automatically and shows the daily target, schedule, run outcomes, and published posts. The local SQLite database is stored under `data/` unless `DATA_DIR` is set.

The dashboard includes a Groq-powered editorial operations chat. It remembers the administrator's chat, saved notes, run history, and public Blogger post metadata. When explicitly asked, it can save an editorial note, change the three daily posting times, set a target from one to three posts, or queue a sports article for immediate publication. A publication request runs asynchronously and appears in the activity feed.

Publishing remains constrained on the server: sports-only topic validation, recent external sports sources, live Blogger duplicate checks, persistent topic reservations, and a hard maximum of three daily posts (including manually requested posts). A request to discuss, draft, or recommend does not authorize publication. The agent cannot run arbitrary code, SQL, shell commands, or file operations. These server-side guards remain in force regardless of what the model returns.

The rules-based dashboard report analyzes actual run outcomes. Groq chat uses prior conversation, saved notes, recent run history, and public post titles/URLs as context; this is persistent-context learning, not model training.

## Deploy on Render

1. Create a Render Blueprint from this repository and apply `render.yaml`. The service uses a paid always-on instance and a persistent disk mounted at `/var/data`; a sleeping/free web service cannot reliably run scheduled jobs.
2. In Render's environment settings, set the API keys, `BLOGGER_BLOG_ID`, and a strong `ADMIN_PASSWORD` (at least 16 characters). Render generates `SECRET_KEY`.
3. On the machine with the existing Blogger OAuth token, run `python export_blogger_token.py`. Add the contents of the generated, git-ignored `blogger_token.json` as the secret `BLOGGER_TOKEN_JSON` value in Render. Alternatively, upload the token JSON as a Render Secret File and set `BLOGGER_TOKEN_FILE` to its path. Never commit or share the token.
4. Deploy and wait for `/healthz` to report `ok`; then sign in at the service URL.

The database, topic reservations, and run history persist on the Render disk across restarts. Startup verifies required credentials and makes a read-only Blogger API request before enabling the scheduler. Daily quota checks include today's live Blogger posts and pending local reservations. There must be a single running service instance: each instance owns its own scheduler. Back up the disk/database regularly.

## GitHub and credentials

GitHub Actions runs the unit suite on pushes and pull requests. API credentials and OAuth tokens must only be supplied through local ignored environment files or hosting secrets. If a credential was ever committed, rotate or revoke it and remove it from repository history before pushing to GitHub; removing it from the latest commit alone is not sufficient.

## Runtime configuration

`POSTING_TIMEZONE` and `POSTING_SLOTS` can change the timezone and the three daily slots. `DATA_DIR` controls where the SQLite database is stored. The scheduler records each slot before running and prevents duplicate slot execution.
