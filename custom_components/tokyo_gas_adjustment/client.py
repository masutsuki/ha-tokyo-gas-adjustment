"""Fetch public notices without writing HTML or PDF files."""

from datetime import datetime
from typing import Any

from aiohttp import ClientTimeout

from .parser import (
    ARCHIVE_URL, PAGE_URL, archive_pdf_url, expected_month,
    latest_pdf_url, official_pdf, parse_pdf,
)


async def read_url(session: Any, url: str, limit: int) -> bytes:
    async with session.get(url, timeout=ClientTimeout(total=35)) as response:
        response.raise_for_status()
        chunks = []
        size = 0
        async for chunk in response.content.iter_chunked(65536):
            size += len(chunk)
            if size > limit:
                raise ValueError("The downloaded notice is unexpectedly large")
            chunks.append(chunk)
        return b"".join(chunks)


async def fetch_price(session: Any, executor: Any, now: datetime):
    target = expected_month(now)
    page = await read_url(session, PAGE_URL, 2_000_000)
    pdf_url = latest_pdf_url(page.decode("utf-8"))
    content = await read_url(session, pdf_url, 5_000_000)
    result = await executor(parse_pdf, content)
    # Initial installation/manual refresh on days 1-9 may find the next notice.
    # Resolve an actually published archive link, never guess a PDF filename.
    if result.price_month != target:
        archive = await read_url(session, ARCHIVE_URL, 2_000_000)
        pdf_url = archive_pdf_url(archive.decode("utf-8"), target)
        content = await read_url(session, pdf_url, 5_000_000)
        result = await executor(parse_pdf, content)
    if result.price_month != target:
        raise ValueError(f"Expected {target}; the PDF says {result.price_month}")
    return result, official_pdf(pdf_url)
