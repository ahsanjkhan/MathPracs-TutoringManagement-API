import getpass
from google_auth_oauthlib.flow import InstalledAppFlow
from src.functions.google_calendar import SCOPES


def main():
    client_id = input("Desktop OAuth client ID: ").strip()
    client_secret = getpass.getpass("Desktop OAuth client secret: ").strip()
    flow = InstalledAppFlow.from_client_config(
        {
            "installed": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=SCOPES,
    )
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    print(f"refresh_token: {credentials.refresh_token}")


if __name__ == "__main__":
    main()
