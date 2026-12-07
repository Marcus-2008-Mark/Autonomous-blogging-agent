import json
import pickle
from pathlib import Path


def main():
    token_path = Path("token.pickle")
    if not token_path.is_file():
        raise SystemExit("token.pickle was not found in the project directory.")

    with token_path.open("rb") as token_file:
        credentials = pickle.load(token_file)
    if not hasattr(credentials, "to_json"):
        raise SystemExit("token.pickle does not contain Google OAuth credentials.")

    output_path = Path("blogger_token.json")
    output_path.write_text(
        json.dumps(json.loads(credentials.to_json()), separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(f"OAuth token JSON written to {output_path}. Keep it private.")


if __name__ == "__main__":
    main()
