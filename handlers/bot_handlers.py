import logging

from aiogram import F, Router
from aiogram.filters import CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import database as db
from config import settings
from handlers.keyboards import (
    BTN_CANCEL,
    BTN_FUEL,
    BTN_SETTINGS,
    BTN_STEAM,
    CB_NOTIFY_STEAM,
    CB_NOTIFY_UTILITY,
    CB_SET_ADDRESS,
    CB_SET_BACK,
    CB_SET_NOTIFICATIONS,
    CB_SET_ROOT,
    cancel_keyboard,
    main_keyboard,
    notifications_keyboard,
    settings_keyboard,
)
from parsers.fuel_parser import get_available_fuel
from parsers.steam_parser import get_steam_deals_text

logger = logging.getLogger(__name__)

router = Router()


class AddressForm(StatesGroup):
    waiting_for_street = State()
    waiting_for_house = State()


def _settings_text(user: dict) -> str:
    street = user.get("street") or "не указана"
    house = user.get("house") or "не указан"
    return (
        f"⚙️ <b>Настройки</b>\n\n"
        f"🏠 Адрес: {street}, {house}\n"
        f"📍 Координаты: {user.get('lat', settings.default_lat)}, "
        f"{user.get('lon', settings.default_lon)}"
    )


def _notifications_text(user: dict) -> str:
    utility = "включены" if user.get("utility_notify", 1) else "выключены"
    steam = "включены" if user.get("steam_notify", 1) else "выключены"
    return (
        f"🔔 <b>Уведомления</b>\n\n"
        f"🏠 ЖКХ: <b>{utility}</b>\n"
        f"🎮 Steam (≥{settings.steam_min_discount}%): <b>{steam}</b>\n\n"
        "Нажмите кнопку, чтобы переключить."
    )


async def _ensure_user(user_id: int) -> dict:
    user = await db.get_user(user_id)
    if not user:
        await db.register_user(user_id)
        user = await db.get_user(user_id)
    return user


async def _show_settings_message(message: Message, user: dict) -> None:
    await message.answer(
        _settings_text(user),
        reply_markup=settings_keyboard(),
        parse_mode="HTML",
    )


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user_id = message.from_user.id

    try:
        await db.register_user(user_id)
        await message.answer(
            "👋 Добро пожаловать!\n\n"
            "Я помогу найти заправки с топливом, уведомлю об отключениях ЖКХ "
            "и пришлю крупные скидки Steam.",
            reply_markup=main_keyboard(),
        )
    except Exception as exc:
        logger.exception("Start handler error for user %s: %s", user_id, exc)
        await message.answer("❌ Произошла ошибка. Попробуйте позже.")


@router.message(F.text == BTN_FUEL, StateFilter(None))
async def handle_fuel(message: Message) -> None:
    user_id = message.from_user.id

    try:
        user = await _ensure_user(user_id)
        lat = user.get("lat") or settings.default_lat
        lon = user.get("lon") or settings.default_lon

        await message.answer("🔍 Ищу заправки поблизости...")
        result = await get_available_fuel(lat, lon)
        await message.answer(result)
    except Exception as exc:
        logger.exception("Fuel handler error for user %s: %s", user_id, exc)
        await message.answer("❌ Не удалось получить данные о заправках.")


@router.message(F.text == BTN_STEAM, StateFilter(None))
async def handle_steam(message: Message) -> None:
    user_id = message.from_user.id

    try:
        await db.register_user(user_id)
        await message.answer("🎮 Ищу крупные скидки Steam...")
        text = await get_steam_deals_text()
        await message.answer(text, parse_mode="HTML")
    except Exception as exc:
        logger.exception("Steam handler error for user %s: %s", user_id, exc)
        await message.answer("❌ Не удалось получить скидки Steam.")


@router.message(F.text == BTN_SETTINGS, StateFilter(None))
async def handle_settings(message: Message) -> None:
    user_id = message.from_user.id

    try:
        user = await _ensure_user(user_id)
        await _show_settings_message(message, user)
    except Exception as exc:
        logger.exception("Settings handler error for user %s: %s", user_id, exc)
        await message.answer("❌ Не удалось загрузить настройки.")


@router.callback_query(F.data == CB_SET_BACK)
async def cb_settings_back(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    try:
        await callback.message.edit_text(
            "🏠 Главное меню\n\nВыберите действие кнопками ниже.",
        )
    except Exception:
        await callback.message.answer(
            "🏠 Главное меню\n\nВыберите действие кнопками ниже.",
            reply_markup=main_keyboard(),
        )


@router.callback_query(F.data == CB_SET_ROOT)
async def cb_settings_root(callback: CallbackQuery) -> None:
    await callback.answer()
    try:
        user = await _ensure_user(callback.from_user.id)
        await callback.message.edit_text(
            _settings_text(user),
            reply_markup=settings_keyboard(),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.exception("Settings root error: %s", exc)
        await callback.answer("❌ Ошибка", show_alert=True)


@router.callback_query(F.data == CB_SET_NOTIFICATIONS)
async def cb_settings_notifications(callback: CallbackQuery) -> None:
    await callback.answer()
    try:
        user = await _ensure_user(callback.from_user.id)
        await callback.message.edit_text(
            _notifications_text(user),
            reply_markup=notifications_keyboard(
                user.get("utility_notify", 1),
                user.get("steam_notify", 1),
            ),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.exception("Notifications screen error: %s", exc)
        await callback.answer("❌ Ошибка", show_alert=True)


@router.callback_query(F.data == CB_SET_ADDRESS)
async def cb_change_address(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(AddressForm.waiting_for_street)
    await callback.message.answer(
        "🏠 Введите название улицы:\n\nИли нажмите «Отмена».",
        reply_markup=cancel_keyboard(),
    )


@router.message(
    F.text == BTN_CANCEL,
    StateFilter(AddressForm.waiting_for_street, AddressForm.waiting_for_house),
)
async def cancel_address(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = await _ensure_user(message.from_user.id)
    await message.answer(
        "↩️ Ввод адреса отменён.",
        reply_markup=main_keyboard(),
    )
    await _show_settings_message(message, user)


@router.message(AddressForm.waiting_for_street)
async def process_street(message: Message, state: FSMContext) -> None:
    street = (message.text or "").strip()
    if not street:
        await message.answer(
            "⚠️ Улица не может быть пустой. Введите название улицы:",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(street=street)
    await state.set_state(AddressForm.waiting_for_house)
    await message.answer(
        "🏠 Введите номер дома:",
        reply_markup=cancel_keyboard(),
    )


@router.message(AddressForm.waiting_for_house)
async def process_house(message: Message, state: FSMContext) -> None:
    house = (message.text or "").strip()
    if not house:
        await message.answer(
            "⚠️ Номер дома не может быть пустым. Введите номер дома:",
            reply_markup=cancel_keyboard(),
        )
        return

    data = await state.get_data()
    street = data.get("street", "")
    user_id = message.from_user.id

    try:
        await db.update_user_address(user_id, street, house)
        await state.clear()
        user = await _ensure_user(user_id)
        await message.answer(
            f"✅ Адрес сохранён: {street}, {house}",
            reply_markup=main_keyboard(),
        )
        await _show_settings_message(message, user)
    except Exception as exc:
        logger.exception("Address save error for user %s: %s", user_id, exc)
        await message.answer(
            "❌ Не удалось сохранить адрес. Попробуйте снова.",
            reply_markup=main_keyboard(),
        )
        await state.clear()


@router.callback_query(F.data == CB_NOTIFY_UTILITY)
async def cb_toggle_utility(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id

    try:
        new_value = await db.toggle_utility_notify(user_id)
        label = "включены" if new_value else "выключены"
        await callback.answer(f"ЖКХ: {label}")

        user = await _ensure_user(user_id)
        await callback.message.edit_text(
            _notifications_text(user),
            reply_markup=notifications_keyboard(
                new_value,
                user.get("steam_notify", 1),
            ),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.exception("Toggle utility error for user %s: %s", user_id, exc)
        await callback.answer("❌ Ошибка", show_alert=True)


@router.callback_query(F.data == CB_NOTIFY_STEAM)
async def cb_toggle_steam(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id

    try:
        new_value = await db.toggle_steam_notify(user_id)
        label = "включены" if new_value else "выключены"
        await callback.answer(f"Steam: {label}")

        user = await _ensure_user(user_id)
        await callback.message.edit_text(
            _notifications_text(user),
            reply_markup=notifications_keyboard(
                user.get("utility_notify", 1),
                new_value,
            ),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.exception("Toggle steam error for user %s: %s", user_id, exc)
        await callback.answer("❌ Ошибка", show_alert=True)
