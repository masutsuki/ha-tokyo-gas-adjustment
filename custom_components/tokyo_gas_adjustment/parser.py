"""Parse published prices. PDF bytes are processed in memory, never saved."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html.parser import HTMLParser
from io import BytesIO
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from pypdf import PdfReader

PAGE_URL = "https://home.tokyo-gas.co.jp/gas_power/plan/power/adjustment.html"
ARCHIVE_URL = "https://home.tokyo-gas.co.jp/gas_power/plan/power/price.html"
TOKYO = timezone(timedelta(hours=9), name="Asia/Tokyo")


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("\u2212", "-")


def shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    index = year * 12 + month - 1 + offset
    return index // 12, index % 12 + 1


def expected_month(now: datetime) -> str:
    """10 Dec through 9 Jan uses the January PDF, regardless of HA timezone."""
    if now.tzinfo is None:
        raise ValueError("An aware timestamp is required")
    local = now.astimezone(TOKYO)
    year, month = shift_month(local.year, local.month, int(local.day >= 10))
    return f"{year:04d}-{month:02d}"


def billing_dates(price_month: str) -> tuple[str, str]:
    """Return inclusive first and last billing dates in Tokyo."""
    year, month = map(int, price_month.split("-"))
    prev_year, prev_month = shift_month(year, month, -1)
    return f"{prev_year:04d}-{prev_month:02d}-10", f"{year:04d}-{month:02d}-09"


def official_pdf(href: str, base: str = PAGE_URL) -> str:
    url = urljoin(base, href)
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != "home.tokyo-gas.co.jp"
            or not parsed.path.lower().endswith(".pdf")):
        raise ValueError("The selected link is not an official Tokyo Gas PDF")
    return url


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if not self.skip and tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.parts.append(f"[[LINK_{len(self.links)}]]")
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if tag in ("p", "h1", "h2", "h3", "h4", "li") and not self.skip:
            self.parts.append("\n")

    def handle_data(self, text):
        if not self.skip:
            self.parts.append(text)


def latest_pdf_url(html: str) -> str:
    parser = Links()
    parser.feed(html)
    text = re.sub(r"\s+", "", normalize("".join(parser.parts)))
    matches = re.findall(r"最新の燃料費調整単価は[、,:：]*\[\[LINK_(\d+)\]\]", text)
    if len(matches) != 1:
        raise ValueError("Could not uniquely locate the latest-price PDF link")
    return official_pdf(parser.links[int(matches[0])])


def archive_pdf_url(html: str, month: str) -> str:
    """Use a published archive link if the latest notice is already next cycle."""
    parser = Links()
    parser.feed(html)
    year, number = map(int, month.split("-"))
    # Scope links to a year heading, then match its visible month label.
    text = normalize("".join(parser.parts))
    year_block = re.search(rf"(?:^|\n)\s*{year}年\s*\n(.*?)(?=\n\s*\d{{4}}年\s*\n|\Z)", text, re.S)
    if not year_block:
        raise ValueError(f"The archive has no heading for {year}")
    matches = re.findall(rf"\[\[LINK_(\d+)\]\]\s*0?{number}月分(?!\d)", year_block[1])
    if len(matches) != 1:
        raise ValueError(f"The archive has no unique link for {month}")
    return official_pdf(parser.links[int(matches[0])], ARCHIVE_URL)


@dataclass(frozen=True)
class Price:
    price_month: str
    fuel_a: Decimal
    island_b: Decimal
    total_ab: Decimal


def parse_layout(text: str) -> Price:
    text = normalize(text)
    months = {(int(y), int(m)) for y, m in re.findall(r"(\d{4})年\s*(\d{1,2})月分", text)}
    if len(months) != 1:
        raise ValueError("The PDF does not identify exactly one price month")
    year, month = months.pop()
    if not 1 <= month <= 12:
        raise ValueError("Invalid price month")
    number = r"[+-]?\d+(?:\.\d+)?"
    row = re.compile(
        rf"^\s*東京電力エリア\s+({number})\s*円\s*/\s*kWh\s+"
        rf"({number}\s*円\s*/\s*kWh|[-ー―—–])\s+({number})\s*円\s*/\s*kWh\s*$",
        re.M,
    )
    matches = row.findall(text)
    if len(matches) != 1:
        raise ValueError("Could not uniquely parse the Tokyo-area A/B/total row")
    a_text, b_text, total_text = matches[0]
    a, total = Decimal(a_text), Decimal(total_text)
    b_match = re.match(number, b_text)
    b = Decimal(b_match[0]) if b_match else Decimal(0)
    if a + b != total:
        raise ValueError("The printed total does not equal A+B")
    return Price(f"{year:04d}-{month:02d}", a, b, total)


def parse_pdf(content: bytes) -> Price:
    if not content.startswith(b"%PDF-"):
        raise ValueError("The response is not a PDF")
    reader = PdfReader(BytesIO(content))
    if not 1 <= len(reader.pages) <= 5:
        raise ValueError("Unexpected PDF page count")
    text = "\n".join(page.extract_text(
        extraction_mode="layout", layout_mode_space_vertically=False
    ) for page in reader.pages)
    return parse_layout(text)
