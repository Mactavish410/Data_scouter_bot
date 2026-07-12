import logging
import re
from urllib.parse import urljoin

import aiohttp
from aiogram import Bot
from bs4 import BeautifulSoup

import database as db

logger = logging.getLogger(__name__)

BASE_URL = "https://orenburg.ru"
LIST_URL = f"{BASE_URL}/activity/16174/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
}

STREET_PREFIX_RE = re.compile(
    r"\b(?:ул|улица|улице|улицы|улиц|пер|переулок|переулке|переулка|"
    r"пр|проезд|проезду|проезда|пл|площадь|площади)\b\.?",
    re.IGNORECASE,
)
STREET_BLOCK_RE = re.compile(
    r"([а-яёa-z][а-яёa-z\s\-]{1,50}?)\s*\(\s*№?\s*([^)]+)\)",
    re.IGNORECASE,
)
BARE_STREET_RE = re.compile(
    r"(?:по\s+)?(?:улицам?|переулкам?|проездам?|улице|переулке|проезду)\s*:?\s*"
    r"([а-яёa-z,\s\-]+?)(?=\.\s|\Z)",
    re.IGNORECASE,
)

# Longer endings first — for Russian street-name stems.
STREET_ENDINGS = (
    "ского",
    "скому",
    "ской",
    "ская",
    "скую",
    "ские",
    "ских",
    "ного",
    "ному",
    "ной",
    "ная",
    "ную",
    "ные",
    "ных",
    "ого",
    "ому",
    "ой",
    "ая",
    "ую",
    "ые",
    "ых",
    "ий",
    "ый",
    "ое",
    "ее",
    "ев",
    "ов",
    "ин",
    "ын",
    "ам",
    "ям",
    "ом",
    "ем",
    "а",
    "я",
    "у",
    "ю",
    "е",
    "ы",
    "и",
)


def _normalize(value: str) -> str:
    text = (value or "").casefold().replace("ё", "е")
    text = text.replace("«", "").replace("»", "").replace('"', "")
    text = STREET_PREFIX_RE.sub(" ", text)
    # Keep №, (), commas and colons for street/house blocks.
    text = re.sub(r"[^\w\s\-./№(),:]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _street_stem(street: str) -> str:
    name = _normalize(street)
    if not name:
        return ""
    for ending in STREET_ENDINGS:
        if len(name) > len(ending) + 3 and name.endswith(ending):
            return name[: -len(ending)]
    return name


def _streets_match(user_street: str, candidate: str) -> bool:
    user_norm = _normalize(user_street)
    cand_norm = _normalize(candidate)
    if not user_norm or not cand_norm:
        return False

    user_stem = _street_stem(user_norm.split()[-1])
    cand_words = cand_norm.split()
    cand_stems = [_street_stem(word) for word in cand_words]

    if len(user_stem) < 3:
        return user_norm == cand_norm

    for cand_stem in cand_stems:
        if len(cand_stem) < 3:
            continue
        if (
            user_stem == cand_stem
            or user_stem.startswith(cand_stem)
            or cand_stem.startswith(user_stem)
        ):
            return True
    return False


def _normalize_house(house: str) -> str:
    value = _normalize(house).replace(" ", "").replace("№", "")
    return value


def _parse_house_token(token: str) -> tuple[int, int | None, str] | None:
    """Parse '46/1', '47а', '2-10', '4а' -> (start, end|None, corpus)."""
    raw = _normalize_house(token)
    if not raw:
        return None

    range_match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", raw)
    if range_match:
        return int(range_match.group(1)), int(range_match.group(2)), ""

    exact = re.fullmatch(r"(\d+)(?:/([0-9]+[а-яa-z]?|[а-яa-z])|([а-яa-z]))?", raw, re.I)
    if not exact:
        return None

    corp = (exact.group(2) or exact.group(3) or "").casefold()
    return int(exact.group(1)), None, corp


def _house_in_spec(user_house: str, spec: str) -> bool:
    """Check if house is listed in specs like '2-10, 46/1, 32, 34, 47а'."""
    target = _parse_house_token(user_house)
    if not target:
        return _normalize_house(user_house) in _normalize(spec).replace("№", "")

    target_num, _, target_corp = target

    for part in re.split(r"[,;]+", spec):
        part = part.strip()
        if not part:
            continue
        # One segment may still contain several tokens: "2-10 46/1"
        tokens = re.findall(
            r"\d+\s*-\s*\d+|\d+(?:/[0-9]+[а-яa-z]?|/[а-яa-z]|[а-яa-z])?",
            part,
            flags=re.IGNORECASE,
        ) or [part]
        for token in tokens:
            parsed = _parse_house_token(token)
            if not parsed:
                continue
            start, end, corp = parsed
            if end is not None:
                if not target_corp and start <= target_num <= end:
                    return True
            elif target_num == start and target_corp == corp:
                return True

    return False


def _clean_street_name(street: str) -> str:
    """Drop lead-in words, keep the actual street name."""
    words = _normalize(street).split()
    stop = {
        "по",
        "и",
        "в",
        "на",
        "улицам",
        "улице",
        "улицы",
        "улица",
        "переулкам",
        "переулке",
        "переулок",
        "проездам",
        "проезду",
        "проезд",
        "оренбурге",
        "поселке",
        "селе",
    }
    while words and words[0] in stop:
        words.pop(0)
    if not words:
        return ""
    # "максима фадеева" / similar two-word names
    if len(words) >= 2:
        return " ".join(words[-2:]) if words[-2] not in stop else words[-1]
    return words[-1]


def _extract_street_blocks(text: str) -> list[tuple[str, str | None]]:
    """Return (street, house_spec|None) pairs from article text."""
    blocks: list[tuple[str, str | None]] = []

    for street, houses in STREET_BLOCK_RE.findall(text):
        cleaned = _clean_street_name(street)
        if cleaned:
            blocks.append((cleaned, houses.strip()))

    for chunk in BARE_STREET_RE.findall(text):
        parts = re.split(r",| и ", chunk)
        for part in parts:
            if "(" in part or "№" in part:
                continue
            cleaned = _clean_street_name(STREET_PREFIX_RE.sub(" ", part))
            if cleaned and not re.search(r"\d", cleaned):
                blocks.append((cleaned, None))

    return blocks


def address_matches(text: str, street: str, house: str) -> bool:
    """Match user address against news text with declensions and house ranges."""
    normalized_text = _normalize(text)
    if not normalized_text or not street or not house:
        return False

    for block_street, house_spec in _extract_street_blocks(normalized_text):
        if not _streets_match(street, block_street):
            continue
        if house_spec is None:
            return True
        if _house_in_spec(house, house_spec):
            return True

    return False


async def _fetch_html(session: aiohttp.ClientSession, url: str) -> str | None:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as response:
            response.raise_for_status()
            return await response.text()
    except aiohttp.ClientError as exc:
        logger.warning("Failed to fetch %s: %s", url, exc)
        return None


async def _get_news_links(session: aiohttp.ClientSession) -> list[str]:
    html = await _fetch_html(session, LIST_URL)
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    seen: set[str] = set()

    # Site may contain several section.list blocks; search the whole page.
    selectors = (
        "section.list h3.list__title a[href]",
        "section.list h3.list_title a[href]",
        "section.list article.list__item a[href*='/presscenter/news/']",
    )
    for selector in selectors:
        for anchor in soup.select(selector):
            href = anchor.get("href", "").strip()
            if not href or "/rss/" in href:
                continue
            url = urljoin(BASE_URL, href)
            if url not in seen:
                seen.add(url)
                links.append(url)
        if links:
            break

    if not links:
        logger.warning("News links not found on %s", LIST_URL)

    return links


async def _get_article_text(session: aiohttp.ClientSession, url: str) -> str | None:
    html = await _fetch_html(session, url)
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    detail = (
        soup.find("div", class_="detail__text")
        or soup.find("div", class_="detail_text")
        or soup.select_one(".detail__text, .detail_text")
    )
    if not detail:
        logger.warning("Article text not found on %s", url)
        return None

    return detail.get_text(separator=" ", strip=True)


async def check_utility_disconnections(bot: Bot) -> None:
    logger.info("Starting utility disconnections check")

    try:
        async with aiohttp.ClientSession(headers=HEADERS) as session:
            links = await _get_news_links(session)
            logger.info("Found %d utility news links", len(links))

            for url in links:
                if await db.is_news_processed(url):
                    continue

                text = await _get_article_text(session, url)
                if text is None:
                    continue

                users = await db.get_active_users()
                notified = 0

                for user in users:
                    if address_matches(text, user["street"], user["house"]):
                        try:
                            await bot.send_message(
                                user["user_id"],
                                f"🚨 Отключение по адресу! {url}",
                            )
                            notified += 1
                        except Exception as exc:
                            logger.warning(
                                "Failed to notify user %s: %s",
                                user["user_id"],
                                exc,
                            )

                await db.add_processed_news(url)
                logger.info("Processed news %s, notified %d users", url, notified)

    except Exception as exc:
        logger.exception("Utility check failed: %s", exc)
