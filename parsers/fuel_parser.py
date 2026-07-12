import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import aiohttp

logger = logging.getLogger(__name__)

API_URL = "https://gdebenz.ru/api/nearby"
LOCAL_TZ = ZoneInfo("Asia/Yekaterinburg")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

ALLOWED_BRANDS = (
    "газпром",
    "башнефть",
    "лукойл",
    "brent",
    "fueller",
    "татнефть",
)


def _is_allowed_brand(brand: str) -> bool:
    name = (brand or "").casefold()
    return any(token in name for token in ALLOWED_BRANDS)


def _format_last_at(value: str | None) -> str:
    if not value:
        return "—"
    try:
        dt = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc
        )
        return dt.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M")
    except ValueError:
        return value


def _format_fuels(fuels_now) -> str:
    if isinstance(fuels_now, list):
        fuels_now = ", ".join(str(f) for f in fuels_now)
    text = str(fuels_now or "").strip()
    return text or "—"


def _format_confidence(value) -> str:
    try:
        return f"{round(float(value) * 100)}%"
    except (TypeError, ValueError):
        return "—"


async def get_available_fuel(lat: float, lon: float) -> str:
    params = {"lat": lat, "lon": lon, "radius_km": 20}

    try:
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(headers=HEADERS, timeout=timeout) as session:
            async with session.get(API_URL, params=params) as response:
                response.raise_for_status()
                data = await response.json()
    except aiohttp.ClientError as exc:
        logger.exception("Failed to fetch fuel data: %s", exc)
        return "❌ Не удалось получить данные о заправках. Попробуйте позже."
    except Exception as exc:
        logger.exception("Unexpected error in fuel parser: %s", exc)
        return "❌ Произошла ошибка при запросе данных."

    stations = data if isinstance(data, list) else data.get("stations", [])
    available = [
        s
        for s in stations
        if s.get("status") == "yes"
        and _is_allowed_brand(s.get("brand") or s.get("name") or "")
    ]

    if not available:
        return (
            "😔 Среди Газпром / Башнефть / Лукойл / Brent Fueller / Татнефть "
            "нет заправок с топливом в наличии."
        )

    lines: list[str] = []
    for station in available:
        brand = station.get("brand") or station.get("name") or "Неизвестно"
        addr = station.get("addr") or station.get("address") or "Адрес не указан"
        fuels = _format_fuels(station.get("fuels_now") or station.get("fuels"))
        last_at = _format_last_at(station.get("last_at") or station.get("updated_at"))
        confidence = _format_confidence(station.get("confidence_base"))

        lines.append(
            f"⛽️ {brand} — {addr}\n"
            f"🟢 {fuels} · {last_at} · достоверность {confidence}"
        )

    return "\n\n".join(lines)
