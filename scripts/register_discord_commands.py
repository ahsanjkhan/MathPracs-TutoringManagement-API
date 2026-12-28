"""
Register Discord slash commands with the Discord API.
Run this script once whenever you add or update slash commands.

Usage:
    python -m scripts.register_discord_commands
"""
import json
import sys
import boto3
import httpx
from src.config import get_settings
from src.functions.utils import retry_on_error

settings = get_settings()

ADMIN_ONLY = {"default_member_permissions": "0"}

COMMANDS = [
    # ── Tutor commands ──────────────────────────────────────────────────────
    {
        "name": "my_sessions",
        "description": "View your scheduled sessions for the next 24 hours",
    },
    {
        "name": "my_earnings",
        "description": "View your earnings for the current month",
    },
    {
        "name": "student_links",
        "description": "Get meeting, homework folder and upload links for a student",
        "options": [
            {
                "name": "name",
                "description": "Student name",
                "type": 3,  # STRING
                "required": True,
            }
        ],
    },
    {
        "name": "refresh_commands",
        "description": "Update the pinned message with latest commands",
    },
    {
        "name": "get_archived_files",
        "description": "Get download links for a student's archived files from Cloud",
        "options": [
            {
                "name": "student_name",
                "description": "Student name",
                "type": 3,  # STRING
                "required": True,
            }
        ],
    },
    # ── Admin commands ───────────────────────────────────────────────────────
    {
        "name": "ping_bot",
        "description": "Test if the bot is connected",
        **ADMIN_ONLY,
    },
    {
        "name": "get_tutor",
        "description": "Get details for a tutor",
        "options": [
            {
                "name": "tutor_name",
                "description": "Tutor name or ID",
                "type": 3,  # STRING
                "required": True,
            }
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "get_student",
        "description": "Get details for a student",
        "options": [
            {
                "name": "student_name",
                "description": "Student name",
                "type": 3,  # STRING
                "required": True,
            }
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "update_tutor",
        "description": "Update tutor details",
        "options": [
            {
                "name": "tutor_name",
                "description": "Tutor name or ID",
                "type": 3,  # STRING
                "required": True,
            }
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "update_student",
        "description": "Update student details",
        "options": [
            {
                "name": "student_name",
                "description": "Student name",
                "type": 3,  # STRING
                "required": True,
            }
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "earnings_all_tutors",
        "description": "View total earnings across all tutors for the current month",
        **ADMIN_ONLY,
    },
    {
        "name": "hours_tutored_chart",
        "description": "Bar chart of total hours tutored per month (2026)",
        **ADMIN_ONLY,
    },
    {
        "name": "record_student_payment",
        "description": "Record a payment received from a student",
        "options": [
            {
                "name": "student_name",
                "description": "Student name",
                "type": 3,  # STRING
                "required": True,
            },
            {
                "name": "amount",
                "description": "Payment amount (positive number)",
                "type": 10,  # NUMBER
                "required": True,
            },
            {
                "name": "action_by",
                "description": "Who received the payment",
                "type": 3,  # STRING
                "required": True,
                "choices": [
                    {"name": "Muaz", "value": "muaz"},
                    {"name": "Ahsan", "value": "ahsan"},
                    {"name": "Business (DO NOT USE YET. To adjust a balance, use /manually_adjust_student_balance)", "value": "business"},
                ],
            },
            {
                "name": "note",
                "description": "How the student paid (e.g. Zelle, Apple Pay)",
                "type": 3,  # STRING
                "required": True,
            },
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "manually_adjust_student_balance",
        "description": "Raise or lower a student's balance when no money came in",
        "options": [
            {
                "name": "student_name",
                "description": "Student name",
                "type": 3,  # STRING
                "required": True,
            },
            {
                "name": "amount",
                "description": "Amount to adjust by (positive number)",
                "type": 10,  # NUMBER
                "required": True,
                "min_value": 0.01,
            },
            {
                "name": "reason",
                "description": "Why the balance is changing",
                "type": 3,  # STRING
                "required": True,
                "choices": [
                    {"name": "Billing error: we billed the student too much by this amount.", "value": "billed_too_much"},
                    {"name": "Billing error: we billed the student too little by this amount.", "value": "billed_too_little"},
                    {"name": "Promotional credit: given for google reviews, referrals, etc.", "value": "promo"},
                    {"name": "Write-off: we were not able to collect this amount from the student.", "value": "write_off"},
                ],
            },
            {
                "name": "note",
                "description": "What happened (e.g. no-show was charged as a real session)",
                "type": 3,  # STRING
                "required": True,
            },
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "record_tutor_payment_sent",
        "description": "Record a payment sent to a tutor",
        "options": [
            {
                "name": "tutor_name",
                "description": "Tutor name",
                "type": 3,  # STRING
                "required": True,
            },
            {
                "name": "amount",
                "description": "Payment amount (positive number)",
                "type": 10,  # NUMBER
                "required": True,
            },
            {
                "name": "action_by",
                "description": "Who sent the payment (muaz, ahsan)",
                "type": 3,  # STRING
                "required": True,
            },
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "record_partner_payment_received",
        "description": "Record a payment received from your business partner",
        "options": [
            {
                "name": "amount",
                "description": "Payment amount (positive number)",
                "type": 10,  # NUMBER
                "required": True,
            },
            {
                "name": "action_by",
                "description": "Who received the payment (muaz, ahsan)",
                "type": 3,  # STRING
                "required": True,
            },
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "record_business_expense",
        "description": "Record a business bill that isn't tied to a student",
        "options": [
            {
                "name": "category",
                "description": "What the bill is for",
                "type": 3,  # STRING
                "required": True,
                "choices": [
                    {"name": "AWS", "value": "aws"},
                    {"name": "Twilio", "value": "twilio"},
                    {"name": "Hostinger", "value": "hostinger"},
                    {"name": "Google Ads", "value": "google_ads"},
                    {"name": "Meta Ads", "value": "meta_ads"},
                    {"name": "Other", "value": "other"},
                ],
            },
            {
                "name": "amount",
                "description": "Bill amount (positive number)",
                "type": 10,  # NUMBER
                "required": True,
                "min_value": 0.01,
            },
            {
                "name": "paid_by",
                "description": "Who paid the bill",
                "type": 3,  # STRING
                "required": True,
                "choices": [
                    {"name": "Muaz", "value": "muaz"},
                    {"name": "Ahsan", "value": "ahsan"},
                ],
            },
            {
                "name": "note",
                "description": "What the bill was (e.g. December bill, domain renewal)",
                "type": 3,  # STRING
                "required": True,
            },
        ],
        **ADMIN_ONLY,
    },
    {
        "name": "business_balance",
        "description": "Show what Ahsan and Muaz owe each other",
        **ADMIN_ONLY,
    },
    {
        "name": "profit_muaz",
        "description": "Profit report for Muaz for the current month",
        **ADMIN_ONLY,
    },
    {
        "name": "profit_ahsan",
        "description": "Profit report for Ahsan for the current month",
        **ADMIN_ONLY,
    },
    {
        "name": "help",
        "description": "Show all commands and their descriptions",
        **ADMIN_ONLY,
    },
]


def get_discord_credentials() -> dict:
    secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)
    response = secrets_client.get_secret_value(SecretId=settings.discord_credentials_secret_name)
    return json.loads(response["SecretString"])


def register_commands():
    creds = get_discord_credentials()
    bot_token = creds.get("bot_token")
    application_id = creds.get("application_id") or creds.get("bot_id")
    guild_id = creds.get("guild_id")

    if not bot_token or not application_id or not guild_id:
        print("ERROR: bot_token, application_id/bot_id, or guild_id not found in Secrets Manager")
        sys.exit(1)

    url = f"https://discord.com/api/v10/applications/{application_id}/guilds/{guild_id}/commands"
    headers = {
        "Authorization": f"Bot {bot_token}",
        "Content-Type": "application/json",
    }

    created = 0
    updated = 0
    for command in COMMANDS:
        try:
            response = register_command(url, headers, command)
        except Exception as e:
            print(f"ERROR registering /{command['name']}: {e}")
            sys.exit(1)

        if response.status_code == 201:
            created += 1
            print(f"  /{command['name']} — created (new)")
        else:
            updated += 1
            print(f"  /{command['name']} — updated (already existed)")

    print(f"Successfully registered {len(COMMANDS)} commands ({created} created, {updated} updated)")


@retry_on_error()
def register_command(url: str, headers: dict, command: dict) -> httpx.Response:
    response = httpx.post(url, headers=headers, json=command, timeout=30.0)
    response.raise_for_status()
    return response


if __name__ == "__main__":
    register_commands()
