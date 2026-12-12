import json
import logging
import re
from datetime import datetime, timezone, timedelta
import boto3
import dropbox
from dropbox.exceptions import ApiError
from src.config import get_settings
from src.functions.utils import retry_on_error
from src.functions import ssm_utils

settings = get_settings()
logger = logging.getLogger(__name__)

_dropbox_client = None
_dropbox_credentials = None

ARCHIVE_MONTH_FORMAT = "%Y-%m"
ARCHIVE_MONTH_PATTERN = re.compile(r"\d{4}-\d{2}")
LEGACY_ARCHIVE = "legacy"


def get_dropbox_credentials() -> dict:
    """Get Dropbox credentials from AWS Secrets Manager."""
    global _dropbox_credentials
    if _dropbox_credentials is None:
        secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)
        response = secrets_client.get_secret_value(SecretId=settings.dropbox_credentials_secret_name)
        _dropbox_credentials = json.loads(response["SecretString"])
    return _dropbox_credentials


def get_dropbox_client():
    """Get or create a cached Dropbox client using credentials from Secrets Manager."""
    global _dropbox_client
    if _dropbox_client is None:
        secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)
        response = secrets_client.get_secret_value(SecretId=settings.dropbox_credentials_secret_name)
        creds = json.loads(response["SecretString"])
        _dropbox_client = dropbox.Dropbox(
            app_key=creds["app_key"],
            app_secret=creds["app_secret"],
            oauth2_refresh_token=creds["refresh_token"]
        )
    return _dropbox_client


@retry_on_error()
def create_folder(folder_name: str) -> str | None:
    """Create a folder inside the parent folder. Returns the folder path if created or already exists."""
    try:
        dbx = get_dropbox_client()
        folder_path = f"{ssm_utils.get_dropbox_parent_folder()}/{folder_name}"
        dbx.files_create_folder_v2(folder_path)
        logger.info(f"Created Dropbox folder: {folder_path}")
        return folder_path
    except ApiError as e:
        # If folder already exists, return the path instead of failing
        if e.error.is_path() and e.error.get_path().is_conflict():
            logger.info(f"Dropbox folder already exists: {folder_path}")
            return folder_path
        logger.error(f"Failed to create Dropbox folder: {e}")
        raise


@retry_on_error()
def get_shared_link(folder_path: str) -> str | None:
    """Get or create a shared link for a folder. Returns the URL or None."""
    try:
        dbx = get_dropbox_client()
        shared_link = dbx.sharing_create_shared_link_with_settings(folder_path)
        logger.info(f"Created shared link for: {folder_path}")
        return shared_link.url
    except ApiError as e:
        if e.error.is_shared_link_already_exists():
            links = dbx.sharing_list_shared_links(folder_path, direct_only=True)
            if links.links:
                return links.links[0].url
        logger.error(f"Failed to get shared link: {e}")
        raise


@retry_on_error()
def create_file_request(title: str, folder_path: str) -> str | None:
    """Create a file request for a folder. Returns the file request URL or existing one if already created."""
    try:
        dbx = get_dropbox_client()
        description = "Notes, Homework etc. to be shared between students and MathPracs tutors."
        file_request = dbx.file_requests_create(
            title=title,
            destination=folder_path,
            description=description,
            open=True
        )
        logger.info(f"Created file request: {title}")
        return file_request.url
    except ApiError as e:
        # If file request already exists for this path, find and return it
        if "already a file request" in str(e).lower() or "destination" in str(e).lower():
            try:
                existing_requests = dbx.file_requests_list_v2()
                for req in existing_requests.file_requests:
                    if req.destination == folder_path and req.is_open:
                        logger.info(f"File request already exists for: {folder_path}")
                        return req.url
            except Exception:
                pass
        logger.error(f"Failed to create file request: {e}")
        raise


def get_latest_cursor() -> str | None:
    """Get a cursor for the current state of the parent folder. Used for tracking changes."""
    try:
        dbx = get_dropbox_client()
        result = dbx.files_list_folder_get_latest_cursor(
            path=ssm_utils.get_dropbox_parent_folder(),
            recursive=True
        )
        return result.cursor
    except ApiError as e:
        logger.error(f"Failed to get Dropbox cursor: {e}")
        return None


def list_folder_changes(cursor: str) -> tuple[list[dict], str | None]:
    """
    List changes since the given cursor.
    Returns (list of new/modified files, new_cursor).
    Each file dict contains: name, path, student_name (extracted from path).
    """
    try:
        dbx = get_dropbox_client()
        result = dbx.files_list_folder_continue(cursor)

        files = []
        for entry in result.entries:
            # Only process file additions (not deletions or folders)
            if hasattr(entry, 'name') and hasattr(entry, 'path_display'):
                # Skip if it's a folder
                if hasattr(entry, 'is_downloadable') or entry.__class__.__name__ == 'FileMetadata':
                    # Extract student name from path
                    # Path format: /Student Folders/Aiden MathPracs/homework.pdf
                    path_parts = entry.path_display.split('/')
                    student_name = None
                    if len(path_parts) >= 3:
                        folder_name = path_parts[2]  # "Aiden MathPracs"
                        # Extract first name before "MathPracs"
                        if "MathPracs" in folder_name:
                            student_name = folder_name.replace("MathPracs", "").strip()

                    files.append({
                        "name": entry.name,
                        "path": entry.path_display,
                        "student_name": student_name
                    })

        new_cursor = result.cursor if result.has_more else result.cursor
        return files, new_cursor

    except ApiError as e:
        logger.error(f"Failed to list Dropbox changes: {e}")
        return [], None


def extract_student_name_from_path(path: str) -> str | None:
    """
    Extract student name from Dropbox path.
    Path format: /Student Folders/Aiden MathPracs/homework.pdf -> "Aiden"
    """
    path_parts = path.split('/')
    if len(path_parts) >= 3:
        folder_name = path_parts[2]  # "Aiden MathPracs"
        if "MathPracs" in folder_name:
            return folder_name.replace("MathPracs", "").strip()
    return None


def archive_old_files_to_s3(days_old: int = 15) -> dict:
    import os
    import shutil
    import zipfile
    import tempfile
    from collections import defaultdict
    from botocore.exceptions import ClientError

    dbx = get_dropbox_client()
    s3 = boto3.client("s3", region_name=settings.aws_region)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_old)
    parent_folder = ssm_utils.get_dropbox_parent_folder()

    result = dbx.files_list_folder(parent_folder, recursive=True)
    entries = list(result.entries)
    while result.has_more:
        result = dbx.files_list_folder_continue(result.cursor)
        entries.extend(result.entries)

    month_files = defaultdict(list)
    for entry in entries:
        if entry.__class__.__name__ != 'FileMetadata':
            continue
        modified = entry.server_modified.replace(tzinfo=timezone.utc)
        if modified >= cutoff:
            continue
        student_name = extract_student_name_from_path(entry.path_display)
        if student_name:
            month_files[(student_name, modified.strftime(ARCHIVE_MONTH_FORMAT))].append(entry)

    archived_zips = 0
    total_files = 0
    failed = 0

    for (student_name, month), file_entries in sorted(month_files.items()):
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                zip_key = get_monthly_archive_key(student_name, month)

                existing_zip = os.path.join(tmp_dir, "existing.zip")
                existing_names = set()
                try:
                    s3.download_file(settings.dropbox_archive_bucket, zip_key, existing_zip)
                    with zipfile.ZipFile(existing_zip, 'r') as old_zf:
                        existing_names = set(old_zf.namelist())
                except ClientError as e:
                    if e.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey"):
                        raise

                collected = {}
                for index, entry in enumerate(file_entries):
                    local = os.path.join(tmp_dir, f"new_{index}")
                    dbx.files_download_to_file(local, entry.path_display)
                    name, counter = entry.name, 1
                    while name in existing_names or name in collected:
                        stem, ext = os.path.splitext(entry.name)
                        name = f"{stem} ({counter}){ext}"
                        counter += 1
                    collected[name] = local
                    logger.info(f"Downloaded from Dropbox: {entry.path_display}")

                file_count = len(existing_names) + len(collected)
                new_zip = os.path.join(tmp_dir, f"{month}.zip")
                with zipfile.ZipFile(new_zip, 'w', zipfile.ZIP_DEFLATED) as out_zf:
                    if existing_names:
                        with zipfile.ZipFile(existing_zip, 'r') as old_zf:
                            for info in old_zf.infolist():
                                with old_zf.open(info) as src, out_zf.open(info.filename, 'w', force_zip64=True) as dst:
                                    shutil.copyfileobj(src, dst)
                    for name, path in collected.items():
                        out_zf.write(path, arcname=name)

                s3.upload_file(
                    new_zip,
                    settings.dropbox_archive_bucket,
                    zip_key,
                    ExtraArgs={"Metadata": {"file-count": str(file_count)}},
                )
                logger.info(f"Uploaded ZIP for {student_name} ({month}): {file_count} total files")

                for entry in file_entries:
                    try:
                        dbx.files_delete_v2(entry.path_display)
                        logger.info(f"Deleted from Dropbox: {entry.path_display}")
                    except Exception as e:
                        logger.error(f"Failed to delete from Dropbox {entry.path_display}: {e}")

            archived_zips += 1
            total_files += len(file_entries)
        except Exception as e:
            logger.error(f"Failed to archive files for {student_name} ({month}): {e}")
            failed += len(file_entries)

    logger.info(f"Archive complete: {archived_zips} ZIPs, {total_files} new files, {failed} failed")
    return {"zips": archived_zips, "files": total_files, "failed": failed}


def migrate_s3_individual_files_to_zips() -> dict:
    """
    One-time migration: reads existing individual files from S3 (stored under the old
    'Student Folders/...' prefix), groups them by student, builds per-student ZIPs,
    uploads to 'zips/', and deletes the individual files.
    """
    import os
    import zipfile
    import tempfile
    from collections import defaultdict

    s3 = boto3.client("s3", region_name=settings.aws_region)
    parent_folder = ssm_utils.get_dropbox_parent_folder().lstrip('/')

    # List all individual files (exclude zips/ prefix)
    student_keys = defaultdict(list)  # student_name -> [s3_key, ...]
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.dropbox_archive_bucket, Prefix=parent_folder):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            student_name = extract_student_name_from_path("/" + key)
            if student_name:
                student_keys[student_name].append(key)

    migrated_students = 0
    total_files = 0
    failed = 0

    for student_name, keys in student_keys.items():
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                collected = {}

                # Check for existing ZIP and extract it first
                zip_key = f"zips/{student_name}_archived_files.zip"
                existing_zip = os.path.join(tmp_dir, "existing.zip")
                try:
                    s3.download_file(settings.dropbox_archive_bucket, zip_key, existing_zip)
                    with zipfile.ZipFile(existing_zip, 'r') as zf:
                        for name in zf.namelist():
                            out = os.path.join(tmp_dir, name)
                            with zf.open(name) as src, open(out, 'wb') as dst:
                                dst.write(src.read())
                            collected[name] = out
                    logger.info(f"Extracted existing ZIP for {student_name}: {len(collected)} files")
                except Exception:
                    logger.info(f"No existing ZIP for {student_name}")

                # Download individual files from S3
                for key in keys:
                    file_name = key.split("/")[-1]
                    local = os.path.join(tmp_dir, file_name)
                    s3.download_file(settings.dropbox_archive_bucket, key, local)
                    collected[file_name] = local
                    logger.info(f"Downloaded from S3: {key}")

                # Build ZIP
                new_zip = os.path.join(tmp_dir, f"{student_name}_archived_files.zip")
                with zipfile.ZipFile(new_zip, 'w', zipfile.ZIP_DEFLATED) as zf:
                    for name, path in collected.items():
                        zf.write(path, arcname=name)

                # Upload ZIP
                s3.upload_file(
                    new_zip,
                    settings.dropbox_archive_bucket,
                    zip_key,
                    ExtraArgs={"Metadata": {"file-count": str(len(collected))}},
                )
                logger.info(f"Uploaded ZIP for {student_name}: {len(collected)} total files")

                # Delete individual files
                for key in keys:
                    s3.delete_object(Bucket=settings.dropbox_archive_bucket, Key=key)
                    logger.info(f"Deleted individual file: {key}")

            migrated_students += 1
            total_files += len(keys)
        except Exception as e:
            logger.error(f"Migration failed for {student_name}: {e}")
            failed += len(keys)

    logger.info(f"Migration complete: {migrated_students} students, {total_files} files, {failed} failed")
    return {"students": migrated_students, "files": total_files, "failed": failed}


def get_monthly_archive_key(student_name: str, month: str) -> str:
    return f"zips/{student_name}/{month}.zip"


def get_legacy_archive_key(student_name: str) -> str:
    return f"zips/{student_name}_archived_files.zip"


def list_archived_zips(student_name: str) -> list[str]:
    from botocore.exceptions import ClientError

    s3 = boto3.client("s3", region_name=settings.aws_region)
    months = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.dropbox_archive_bucket, Prefix=f"zips/{student_name}/"):
        for obj in page.get("Contents", []):
            month = obj["Key"].rsplit("/", 1)[-1].removesuffix(".zip")
            if ARCHIVE_MONTH_PATTERN.fullmatch(month):
                months.append(month)
    archives = sorted(months, reverse=True)

    try:
        s3.head_object(Bucket=settings.dropbox_archive_bucket, Key=get_legacy_archive_key(student_name))
        archives.append(LEGACY_ARCHIVE)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey"):
            raise
    return archives


def get_archived_zip_url(student_name: str, archive: str, expiry_seconds: int = 3600) -> tuple[str | None, int]:
    from botocore.exceptions import ClientError

    if archive == LEGACY_ARCHIVE:
        zip_key = get_legacy_archive_key(student_name)
    elif ARCHIVE_MONTH_PATTERN.fullmatch(archive or ""):
        zip_key = get_monthly_archive_key(student_name, archive)
    else:
        return None, 0

    s3 = boto3.client("s3", region_name=settings.aws_region)
    try:
        head = s3.head_object(Bucket=settings.dropbox_archive_bucket, Key=zip_key)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey"):
            raise
        return None, 0
    file_count = int(head.get("Metadata", {}).get("file-count", "0"))

    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.dropbox_archive_bucket, "Key": zip_key},
        ExpiresIn=expiry_seconds,
    )
    return url, file_count


def get_recent_changes() -> list[dict]:
    """
    Get recent file changes from Dropbox.
    Stores cursor in DynamoDB to track processed changes.
    Returns list of file entries with path_display, name, and .tag
    """
    from src.functions import dynamodb

    CURSOR_KEY = {"syncType": "dropboxCursor"}

    # Get stored cursor from DynamoDB
    cursor_item = dynamodb.get_item(settings.calendar_sync_table, CURSOR_KEY)
    cursor = cursor_item.get("cursor") if cursor_item else None

    try:
        dbx = get_dropbox_client()
        parent_folder = ssm_utils.get_dropbox_parent_folder()

        if cursor:
            # Get changes since last cursor
            result = dbx.files_list_folder_continue(cursor)
        else:
            # First time - get current state and save cursor
            result = dbx.files_list_folder(parent_folder, recursive=True)

        # Collect all entries
        entries = []
        for entry in result.entries:
            entry_dict = {
                "path_display": getattr(entry, "path_display", ""),
                "name": getattr(entry, "name", ""),
                ".tag": entry.__class__.__name__.lower().replace("metadata", "")
            }
            entries.append(entry_dict)

        # Handle pagination
        while result.has_more:
            result = dbx.files_list_folder_continue(result.cursor)
            for entry in result.entries:
                entry_dict = {
                    "path_display": getattr(entry, "path_display", ""),
                    "name": getattr(entry, "name", ""),
                    ".tag": entry.__class__.__name__.lower().replace("metadata", "")
                }
                entries.append(entry_dict)

        # Save new cursor to DynamoDB
        dynamodb.put_item(settings.calendar_sync_table, {
            "syncType": "dropboxCursor",
            "cursor": result.cursor
        })

        logger.info(f"Dropbox changes found: {len(entries)} entries")
        return entries

    except ApiError as e:
        # If cursor is invalid, reset and start fresh
        if "reset" in str(e).lower() or "expired" in str(e).lower():
            logger.warning("Dropbox cursor expired, resetting...")
            dynamodb.delete_item(settings.calendar_sync_table, CURSOR_KEY)
            return []
        logger.error(f"Failed to get Dropbox changes: {e}")
        return []
