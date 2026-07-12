from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

BTN_FUEL = "Бензин"
BTN_STEAM = "Steam"
BTN_SETTINGS = "Настройки"
BTN_CANCEL = "❌ Отмена"

CB_SET_BACK = "set:back"
CB_SET_ADDRESS = "set:address"
CB_SET_NOTIFICATIONS = "set:notifications"
CB_SET_ROOT = "set:root"
CB_NOTIFY_UTILITY = "notify:utility"
CB_NOTIFY_STEAM = "notify:steam"


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_FUEL), KeyboardButton(text=BTN_STEAM)],
            [KeyboardButton(text=BTN_SETTINGS)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
        is_persistent=True,
    )


def remove_keyboard() -> ReplyKeyboardRemove:
    return ReplyKeyboardRemove()


def settings_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🏠 Адрес",
                    callback_data=CB_SET_ADDRESS,
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔔 Уведомления",
                    callback_data=CB_SET_NOTIFICATIONS,
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Назад",
                    callback_data=CB_SET_BACK,
                )
            ],
        ]
    )


def notifications_keyboard(
    utility_notify: int,
    steam_notify: int,
) -> InlineKeyboardMarkup:
    utility_label = "включено" if utility_notify else "выключено"
    steam_label = "включено" if steam_notify else "выключено"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"ЖКХ: {utility_label}",
                    callback_data=CB_NOTIFY_UTILITY,
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Steam: {steam_label}",
                    callback_data=CB_NOTIFY_STEAM,
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Назад",
                    callback_data=CB_SET_ROOT,
                )
            ],
        ]
    )
