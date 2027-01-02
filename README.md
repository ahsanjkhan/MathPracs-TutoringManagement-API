<p align="center">
  <img src="./mathpracs-logo.png" alt="MathPracs Logo" width="350"/>
</p>
<h1 align="center">MathPracs Tutoring API</h1>


A serverless API for managing tutoring sessions, built with FastAPI and designed to run on AWS Lambda.

## Overview

This API automatically syncs with Google Calendar to track tutoring sessions and manages student records. When a new student is detected, it automatically creates:
- A Google Doc for session notes
- A Google Meet link
- A Dropbox folder for homework uploads
- Discord channels for the tutor (tutor, dropbox notifications, feedback, session reminders)

## Features

- **Google Calendar Integration** - Auto-discovers tutors and syncs sessions
- **Student Management** - Auto-creates docs, Meet links, and Dropbox folders
- **Discord Slash Commands** - Serverless bot via HTTP interactions (no EC2 needed)
- **Dropbox Webhooks** - When a student uploads homework, notifies every active tutor from the student's last 3 and next 3 sessions in their Dropbox Discord channel
- **Dropbox Archive** - Every Sunday, moves Dropbox files older than 15 days to S3 as one ZIP per student per month (`zips/<Student>/<YYYY-MM>.zip`); ZIPs from before monthly archiving stay at `zips/<Student>_archived_files.zip`
- **Session Feedback** - AI-powered feedback summaries via Groq
- **AWS Lambda Ready** - Runs serverless via Mangum adapter
- **EventBridge Polling** - Syncs every 3 minutes automatically
- **Session Name Check** - The sync emits `Sync/InvalidSessionName` (alarmed) for any session whose title isn't exactly `<Student> Tutoring`, `<Student> Tutoring Demo`, `<Student> Tutoring (no-show)`, `<Student> Tutoring (Proposed)` or `<Student> Tutoring (Proposed #N)` (N a whole number from 1, no leading zero, for the time options Ahsan or Muaz offer a tutor); the session is still saved. The parent portal finds sessions by these exact titles
- **Metrics & Alarms** - Failures are logged and emit CloudWatch metrics (`MathPracs/TutoringManagement`): one with the exact `Reason`, and one `Failures` count for the whole Lambda, which a single alarm watches. Metrics with their own alarm (`METRICS_WITH_OWN_ALARM` in `src/config.py`) don't count as `Failures`: completed syncs, invalid signatures and calendar doc attach failures. Alarms post to the `#backend-api` Discord channel via the alarm notifier Lambda

## Tech Stack

| Component | Technology |
|-----------|------------|
| Framework | FastAPI |
| Database | DynamoDB |
| Cloud | AWS Lambda + API Gateway |
| Scheduler | AWS EventBridge |
| Storage | Google Drive, Dropbox |
| Discord | HTTP Interactions (serverless) |
| AI | Groq (feedback summaries) |

## Project Structure

```
alarm_notifier/
└── handler/lambda_function.py  # Posts CloudWatch alarms to Discord #backend-api
src/
├── main.py                 # FastAPI app entry point + Lambda handler
├── config.py               # Settings and configuration
├── APIs/
│   ├── discord_api.py      # Discord interactions endpoint
│   └── dropbox_webhook_api.py  # Dropbox webhook endpoint
├── functions/
│   ├── tutor_functions.py  # Tutor business logic
│   ├── session_functions.py# Session business logic
│   ├── student_functions.py# Student business logic
│   ├── business_functions.py# Business partner debt logic
│   ├── sync_functions.py   # Calendar/event sync logic
│   ├── discord_commands.py # Discord slash command handlers
│   ├── discord_utils.py    # Discord API utilities
│   ├── groq_utils.py       # AI feedback summaries
│   ├── google_calendar.py  # Google Calendar API
│   ├── google_docs.py      # Google Drive/Docs API
│   ├── google_meet.py      # Google Meet API
│   ├── dropbox.py          # Dropbox API
│   ├── dynamodb.py         # DynamoDB operations
│   ├── metrics.py          # CloudWatch failure metrics
│   ├── ssm_utils.py        # SSM Parameter Store utilities
│   └── utils.py            # General utilities
├── models/
│   ├── tutor_v2_model.py       # Tutor data models
│   ├── session_model.py        # Session data models
│   ├── student_v2_model.py     # Student data models
│   ├── business_internal_debt_model.py # Business partner debt models
│   ├── business_expense_model.py # Business expense model
│   └── calendar_state_model.py # Sync state model
└── scripts/
    ├── register_discord_commands.py  # Discord command registration
    └── get_google_refresh_token.py   # Google refresh token for first-time setup
```

## API Endpoints

### Discord (Signature Verified)
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/discord/interactions` | Discord slash commands, buttons & modals |

### Dropbox (Signature Verified)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/dropbox/webhook` | Dropbox webhook verification (challenge) |
| POST | `/dropbox/webhook` | Dropbox file change notifications |

### Health
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check |

## Discord Slash Commands

The bot runs serverlessly via HTTP interactions — no EC2 or persistent connection needed.

### Tutor Commands
| Command | Description |
|---------|-------------|
| `/my_sessions` | View your scheduled sessions for the next 24 hours |
| `/my_earnings` | View your earnings for the current month |
| `/student_links <name>` | Get meeting, homework folder, and upload links for a student |
| `/get_archived_files <student_name>` | Pick a month from a dropdown to download a student's archived files |
| `/refresh_commands` | Update pinned onboarding message |

### Admin Commands
| Command | Description |
|---------|-------------|
| `/ping_bot` | Test if bot is connected |
| `/get_tutor <tutor_name>` | View tutor details |
| `/get_student <student_name>` | View student details |
| `/update_tutor <tutor_name>` | Update tutor via modal |
| `/update_student <student_name>` | Update student via modal |
| `/earnings_all_tutors` | View total earnings across all tutors for the current month |
| `/hours_tutored_chart` | Bar chart of total hours tutored per month |
| `/record_student_payment <student_name> <amount> <action_by> <note>` | Record a payment received from a student (CREDIT in Transactions with the reason `payment`, lowers the student's balance). `action_by` is who received it: `muaz`, `ahsan`, or `business` (paid into the business bank account; do not use until we have one). `note` is how the student paid (e.g. Zelle, Apple Pay) |
| `/manually_adjust_student_balance <student_name> <amount> <reason> <note>` | Change a student's balance when no money came in. `amount` is always positive; `reason` is a dropdown that sets the direction: billed too much (CREDIT, `correction`), billed too little (DEBIT, `correction`), promotional credit (CREDIT, `promo`) or write-off (CREDIT, `write_off`). `note` says what happened. Saved in Transactions with `actionBy` `manual-adjustment`, so it never counts in the Ahsan/Muaz settlement |
| `/record_tutor_payment_sent <tutor_name> <amount> <action_by>` | Record a payment sent to a tutor (DEBIT in TutorTransactions, raises the tutor's balance) |
| `/record_partner_payment_received <amount> <action_by>` | Record a payment received from the business partner (CREDIT in BusinessInternalDebts) |
| `/record_business_expense <category> <amount> <paid_by> <note>` | Record a business bill that isn't tied to a student, in BusinessExpenses. `category` is AWS, Twilio, Hostinger, Google Ads, Meta Ads or Other; `paid_by` is `muaz` or `ahsan`; `note` says what the bill was. The date is when it's recorded, so a late entry should say so in the note. Not part of the Ahsan/Muaz settlement |
| `/business_balance` | Show what Ahsan and Muaz owe each other (BusinessInternalDebts) |
| `/profit_muaz` | Profit report for Muaz for the current month |
| `/profit_ahsan` | Profit report for Ahsan for the current month |
| `/help` | Show all commands and descriptions |

### Session Feedback
When a session is completed, tutors receive a feedback prompt with a button in their feedback channel. Clicking it opens a modal to enter feedback, which is then summarized by AI (Groq) and posted to a feedback channel.

## Setup

### Prerequisites

- Python 3.11+
- AWS Account with infrastructure deployed via [MathPracs-TutoringManagement-CDK](https://github.com/ahsanjkhan/MathPracs-TutoringManagement-CDK)

### 1. Install Dependencies

```bash
# For Lambda deployment
pip install -r requirements.txt

# For local development (includes uvicorn)
pip install -r requirements-local.txt
```

### 2. AWS Secrets Manager

Secrets are created by the CDK stack. Their required keys, and the Discord channels and categories whose IDs go into them, are documented in one place: [MathPracs-TutoringManagement-CDK → First-Time Setup](https://github.com/ahsanjkhan/MathPracs-TutoringManagement-CDK#first-time-setup-new-aws-account) (see **Post-Deploy: Populate Secrets** and **Out-of-Code Setup**).

### 3. DynamoDB Tables

Tables are created by the CDK stack:

| Table | Partition Key | Sort Key |
|-------|---------------|----------|
| TutorsV2 | tutorId (S) | - |
| TutorsMetadataV2 | tutorId (S) | - |
| Sessions | tutorId (S) | sessionId (S) |
| StudentsV2 | studentName (S) | - |
| StudentsMetadataV2 | studentName (S) | - |
| Transactions | studentName (S) | transactionKey (S) |
| BusinessExpenses | category (S) | timestamp (S) |
| CalendarListState | syncType (S) | - |

#### Transactions

Holds student transactions only: the history of why each student's balance changed. Tutor payments are in TutorTransactions, and what Ahsan and Muaz owe each other is in BusinessInternalDebts.

Every row has the same 8 fields, all filled in:

| Field | Meaning |
|-------|---------|
| `studentName` | The student |
| `transactionKey` | `transactionType` and `timestamp`, joined with `#` |
| `transactionType` | `DEBIT` raises the student's balance, `CREDIT` lowers it |
| `amount` | Always positive |
| `timestamp` | When the row was added (UTC) |
| `actionBy` | Who or what made the change: `mathpracs-student-payment-reminder`, `muaz`, `ahsan`, `business` or `manual-adjustment` |
| `reason` | Why the balance changed (see below) |
| `note` | The details. Never shown to families |

| `reason` | Type | Added by | Label on the student portal |
|----------|------|----------|-----------------------------|
| `weekly_charge` | DEBIT | The weekly student payment reminder | Weekly charge |
| `payment` | CREDIT | `/record_student_payment` | Payment received |
| `correction` | CREDIT or DEBIT | `/manually_adjust_student_balance` | Billing correction |
| `promo` | CREDIT | `/manually_adjust_student_balance` | Promo credit |
| `write_off` | CREDIT | `/manually_adjust_student_balance` | Balance adjustment |

In Prod, weekly charges and payments through December 27, 2026 have the note "This entry was added before this field was enforced. It is unknown/not recorded".

### 4. Run Locally

```bash
uvicorn src.main:app --reload
```

### 5. Deploy to AWS Lambda

Raising a Pull Request for commits on a feature branch, getting it approved, and squashing and merging into `main` on either this repo or [MathPracs-TutoringManagement-CDK](https://github.com/ahsanjkhan/MathPracs-TutoringManagement-CDK) automatically triggers the CodePipeline, which runs deploys the changes.

#### Manual Deployments (Avoid if possible)
1. Make changes on feature branch.
2. Commit those changes and raise Pull Request as usual.
3. Deploy the changes directly from MathPracs-TutoringManagement-CDK:
   ```bash
   CDK_DOCKER=finch npx cdk deploy MathPracsTutoringManagementCdkStack
   ```


### 6. Register Discord Slash Commands

Run once per account (Beta and Prod, with that account's credentials exported) after the first deploy, and again after any slash command is added or changed:

```bash
python3 -m scripts.register_discord_commands
```

Each command is created or updated individually; existing commands are never deleted. To retire a command, delete it in Discord separately.

Then in Discord Developer Portal, set **Interactions Endpoint URL** to:
```
https://your-api-gateway-url/prod/discord/interactions
```

## Configuration

Environment variables (prefix with `TUTORING_`):

| Variable | Default | Description |
|----------|---------|-------------|
| `AWS_REGION` | us-east-1 | AWS region |
| `TUTORS_TABLE` | TutorsV2 | Tutors DynamoDB table |
| `TUTORS_METADATA_TABLE` | TutorsMetadataV2 | Tutors metadata table |
| `SESSIONS_TABLE` | Sessions | Sessions DynamoDB table |
| `STUDENTS_TABLE` | StudentsV2 | Students DynamoDB table |
| `STUDENTS_METADATA_TABLE` | StudentsMetadataV2 | Students metadata table |
| `TRANSACTIONS_TABLE` | Transactions | Transactions DynamoDB table |
| `CALENDAR_SYNC_TABLE` | CalendarListState | Calendar sync state table |
| `GOOGLE_CREDENTIALS_SECRET_NAME` | tutoring-api/google-credentials-cdk | Google credentials secret |
| `DROPBOX_CREDENTIALS_SECRET_NAME` | tutoring-api/dropbox-credentials-cdk | Dropbox credentials secret |
| `DISCORD_CREDENTIALS_SECRET_NAME` | tutoring-api/discord-credentials-cdk | Discord credentials secret |
| `GROQ_CREDENTIALS_SECRET_NAME` | tutoring-api/groq-credentials-cdk | Groq credentials secret |
| `PARENT_DRIVE_FOLDER_ID_SSM_NAME` | /tutoring-api/parent-drive-folder-id | Google Drive parent folder SSM param |
| `DROPBOX_PARENT_FOLDER_SSM_NAME` | /tutoring-api/dropbox-parent-folder | Dropbox parent folder SSM param |
| `DEFAULT_STUDENT_PHONE_NUMBERS_SSM_NAME` | /tutoring-api/default-student-phone-numbers | SSM param with the phone numbers added to every new student, comma-separated |

## How It Works

### Lambda Handler

The Lambda handler in `main.py` routes three types of events:
1. **Discord async tasks** — fire-and-forget Lambda self-invocations for slow commands
2. **EventBridge scheduled events** — triggers calendar + session sync directly (not via API routes)
3. **API Gateway requests** — handled by FastAPI via Mangum

### Sync Flow

1. **EventBridge** triggers sync every 3 minutes
2. **Calendar Sync** discovers tutors from calendars with "tutoring" in the name
3. **Event Sync** fetches events with "tutoring" keyword
4. **Student Detection** extracts student name from event title (e.g., "Ved Tutoring" → Ved)
5. **Auto-Setup** creates Google Doc, Meet link, Dropbox folder, and Discord channels for new students/tutors
6. **Doc Attachment** attaches the MathPracs doc to calendar events
7. **Feedback Prompt** sends a feedback button to the tutor's feedback channel when a session completes

### Naming Convention

- Calendar events: `{StudentName} Tutoring` (e.g., "Ved Tutoring")
- Google Docs: `{StudentName} MathPracs` (e.g., "Ved MathPracs")
- Dropbox folders: `{StudentName} MathPracs`
- Discord channels: `tutor-{name}`, `dropbox-{name}`, `feedback-{name}`, `session-reminders-{name}`

## Session Statuses

| Status | Description |
|--------|-------------|
| `scheduled` | Upcoming session |
| `completed` | Past session (auto-set based on end time) |

## Tutor Statuses

| Status | Description |
|--------|-------------|
| `active` | Currently tracked |
| `inactive` | Deactivated/removed |
