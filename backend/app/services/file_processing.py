"""
File upload processing: text extraction, S3 storage, presigned URLs.
"""

from __future__ import annotations

import io
import json
import sys
from datetime import datetime

import PyPDF2
import docx

from app.config import settings
from app.dependencies.clients import get_s3


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in settings.allowed_extensions


def extract_text_from_file(file_bytes: bytes, filename: str) -> tuple[str, int]:
    """Extract text and estimated page count from raw file bytes."""
    ext = filename.rsplit(".", 1)[1].lower()

    try:
        if ext == "txt":
            text = file_bytes.decode("utf-8")
            num_pages = max(1, len(text) // 1250)
            return text, num_pages

        elif ext == "pdf":
            pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))
            text = ""
            num_pages = len(pdf_reader.pages)
            for page in pdf_reader.pages:
                text += page.extract_text() + "\n"
            return text, num_pages

        elif ext == "docx":
            doc = docx.Document(io.BytesIO(file_bytes))
            text = "\n".join(p.text for p in doc.paragraphs)
            num_pages = max(1, len(text) // 1250)
            return text, num_pages

    except Exception as e:
        raise Exception(f"Error extracting text from {ext} file: {e}")

    return "", 0


def _upload_s3_key(user_id: str, file_id: str) -> str:
    return f"uploads/{user_id}/{file_id}.json"


def store_upload_in_s3(
    user_id: str,
    file_id: str,
    filename: str,
    text_content: str,
    num_pages: int,
    file_size: int,
) -> str:
    s3 = get_s3()
    key = _upload_s3_key(user_id, file_id)
    payload = json.dumps({
        "file_id": file_id,
        "filename": filename,
        "text_content": text_content,
        "num_pages": num_pages,
        "file_size": file_size,
        "uploaded_at": datetime.utcnow().isoformat(),
        "user_id": user_id,
    })
    s3.put_object(
        Bucket=settings.upload_bucket,
        Key=key,
        Body=payload.encode("utf-8"),
        ContentType="application/json",
    )
    return key


def fetch_upload_from_s3(user_id: str, file_id: str) -> dict | None:
    s3 = get_s3()
    key = _upload_s3_key(user_id, file_id)
    try:
        resp = s3.get_object(Bucket=settings.upload_bucket, Key=key)
        return json.loads(resp["Body"].read().decode("utf-8"))
    except s3.exceptions.NoSuchKey:
        return None
    except Exception as e:
        sys.stderr.write(f"Error fetching upload {key}: {e}\n")
        sys.stderr.flush()
        return None


def generate_presigned_url(
    s3_key: str, expiration: int = 3600, bucket: str | None = None
) -> str | None:
    s3 = get_s3()
    try:
        return s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket or settings.s3_bucket, "Key": s3_key},
            ExpiresIn=expiration,
        )
    except Exception as e:
        print(f"Error generating presigned URL: {e}")
        return None


def build_document_proxy_url(s3_key: str) -> str:
    """Build a URL through our /api/documents/view proxy endpoint.

    This avoids browser extensions appending extra query params
    that break S3 presigned URL signatures.
    """
    from urllib.parse import quote
    return f"/api/documents/view?key={quote(s3_key, safe='')}"


def fetch_full_document_from_s3(s3_key: str) -> str | None:
    s3 = get_s3()
    try:
        response = s3.get_object(Bucket=settings.s3_bucket, Key=s3_key)
        file_content = response["Body"].read()

        if s3_key.endswith(".pdf"):
            pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_content))
            return "".join(page.extract_text() + "\n" for page in pdf_reader.pages)
        elif s3_key.endswith(".docx"):
            doc = docx.Document(io.BytesIO(file_content))
            return "\n".join(p.text for p in doc.paragraphs)
        elif s3_key.endswith(".txt"):
            return file_content.decode("utf-8")
        else:
            return file_content.decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"Error fetching document from S3 ({s3_key}): {e}")
        return None
