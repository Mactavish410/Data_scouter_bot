import logging
import re

import aiohttp
from aiogram import Bot
from bs4 import BeautifulSoup

import database as db
from config import settings

logger = logging.getLogger(__name__)

SEARCH_URL = "https://store.steampowered.com/search/"
FEATURED_URL = "https://store.steampowered.com/api/featuredcategories"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}


def _format_rub_from_cents(value: int | None) -> str:
    if value is None:
        return "—"
    rub = value / 100
    if rub == int(rub):
        return f"{int(rub)} руб"
    return f"{rub:.2f}".replace(".", ",") + " руб"


def _parse_discount_percent(raw: str | None) -> int:
    if not raw:
        return 0
    match = re.search(r"(\d+)", raw)
    return int(match.group(1)) if match else 0


async def _fetch_search_specials(session: aiohttp.ClientSession) -> list[dict]:
    params = {
        "specials": 1,
        "maxprice": "any",
        "cc": settings.steam_cc,
        "l": "russian",
        "filter": "globaltopsellers",
    }
    async with session.get(
        SEARCH_URL,
        params=params,
        timeout=aiohttp.ClientTimeout(total=40),
    ) as response:
        response.raise_for_status()
        html = await response.text()

    soup = BeautifulSoup(html, "html.parser")
    deals: list[dict] = []

    for row in soup.select("a.search_result_row"):
        app_id = row.get("data-ds-appid") or row.get("data-ds-bundleid")
        if not app_id:
            continue

        title_el = row.select_one(".title")
        discount_el = row.select_one(
            ".discount_pct, .search_discount span, .search_discount_and_price .discount_pct"
        )
        final_el = row.select_one(".discount_final_price")
        original_el = row.select_one(".discount_original_price")

        discount = _parse_discount_percent(
            discount_el.get_text(strip=True) if discount_el else ""
        )
        if discount < settings.steam_min_discount:
            continue

        href = row.get("href") or f"https://store.steampowered.com/app/{app_id}/"
        deals.append(
            {
                "app_id": str(app_id).split(",")[0],
                "name": title_el.get_text(strip=True) if title_el else f"App {app_id}",
                "discount_percent": discount,
                "final_price": final_el.get_text(" ", strip=True) if final_el else "—",
                "original_price": (
                    original_el.get_text(" ", strip=True) if original_el else None
                ),
                "url": href.split("?")[0],
            }
        )

    return deals


async def _fetch_featured_specials(session: aiohttp.ClientSession) -> list[dict]:
    params = {"cc": settings.steam_cc, "l": "russian"}
    async with session.get(
        FEATURED_URL,
        params=params,
        timeout=aiohttp.ClientTimeout(total=30),
    ) as response:
        response.raise_for_status()
        data = await response.json(content_type=None)

    deals: list[dict] = []
    specials = data.get("specials", {}).get("items", [])
    for item in specials:
        discount = int(item.get("discount_percent") or 0)
        if discount < settings.steam_min_discount:
            continue
        app_id = str(item.get("id"))
        deals.append(
            {
                "app_id": app_id,
                "name": item.get("name") or f"App {app_id}",
                "discount_percent": discount,
                "final_price": _format_rub_from_cents(item.get("final_price")),
                "original_price": _format_rub_from_cents(item.get("original_price")),
                "url": f"https://store.steampowered.com/app/{app_id}/",
            }
        )
    return deals


async def fetch_big_discounts() -> list[dict]:
    """Collect large Steam discounts, sorted by discount desc."""
    timeout = aiohttp.ClientTimeout(total=45)
    async with aiohttp.ClientSession(headers=HEADERS, timeout=timeout) as session:
        search_deals = await _fetch_search_specials(session)
        try:
            featured_deals = await _fetch_featured_specials(session)
        except Exception as exc:
            logger.warning("Featured specials fetch failed: %s", exc)
            featured_deals = []

    merged: dict[str, dict] = {}
    for deal in featured_deals + search_deals:
        app_id = deal["app_id"]
        prev = merged.get(app_id)
        if not prev or deal["discount_percent"] > prev["discount_percent"]:
            merged[app_id] = deal

    deals = sorted(
        merged.values(),
        key=lambda item: (-item["discount_percent"], item["name"].casefold()),
    )
    return deals[: settings.steam_max_items]


def format_deals_message(deals: list[dict]) -> str:
    if not deals:
        return (
            f"😔 Сейчас нет скидок от {settings.steam_min_discount}% "
            "в топе Steam Specials."
        )

    blocks = [
        f"🎮 <b>Крупные скидки Steam</b> (≥{settings.steam_min_discount}%)"
    ]
    for deal in deals:
        original = deal.get("original_price")
        price_part = deal["final_price"]
        if original:
            price_part = f"<s>{original}</s> → {deal['final_price']}"

        blocks.append(
            f"🔥 <b>{deal['name']}</b> — −{deal['discount_percent']}% · {price_part}\n"
            f"{deal['url']}"
        )

    return "\n\n".join(blocks)


async def get_steam_deals_text() -> str:
    try:
        deals = await fetch_big_discounts()
        return format_deals_message(deals)
    except aiohttp.ClientError as exc:
        logger.exception("Steam deals fetch failed: %s", exc)
        return "❌ Не удалось получить скидки Steam. Попробуйте позже."
    except Exception as exc:
        logger.exception("Unexpected Steam parser error: %s", exc)
        return "❌ Ошибка при разборе скидок Steam."


async def check_steam_discounts(bot: Bot) -> None:
    """Daily digest of large Steam discounts for subscribed users."""
    logger.info("Starting Steam discounts check")

    try:
        if await db.is_steam_digest_sent_today():
            logger.info("Steam digest already sent today, skip")
            return

        deals = await fetch_big_discounts()
        text = format_deals_message(deals)
        users = await db.get_steam_users()

        notified = 0
        for user in users:
            try:
                await bot.send_message(user["user_id"], text, parse_mode="HTML")
                notified += 1
            except Exception as exc:
                logger.warning(
                    "Failed to send Steam digest to %s: %s",
                    user["user_id"],
                    exc,
                )

        await db.mark_steam_digest_sent()
        logger.info(
            "Steam digest sent to %d users (%d deals)",
            notified,
            len(deals),
        )
    except Exception as exc:
        logger.exception("Steam discounts check failed: %s", exc)
