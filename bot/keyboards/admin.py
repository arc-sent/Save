from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📊 Статистика", callback_data="admin:stats"),
            InlineKeyboardButton(text="📢 Рассылка",   callback_data="admin:broadcast"),
        ],
        [
            InlineKeyboardButton(text="🔔 Подписки", callback_data="admin:subs"),
        ],
    ])


def back_to_main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ Назад", callback_data="admin:main")],
    ])


def broadcast_type_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📝 Текст", callback_data="broadcast_type:text"),
            InlineKeyboardButton(text="🖼 Фото",  callback_data="broadcast_type:photo"),
            InlineKeyboardButton(text="🎥 Видео", callback_data="broadcast_type:video"),
        ],
        [InlineKeyboardButton(text="◀️ Отмена", callback_data="admin:main")],
    ])


def buttons_ask_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Да",  callback_data="broadcast_buttons:yes"),
            InlineKeyboardButton(text="❌ Нет", callback_data="broadcast_buttons:no"),
        ],
    ])


def broadcast_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Отправить", callback_data="broadcast:confirm"),
            InlineKeyboardButton(text="❌ Отмена",    callback_data="broadcast:cancel"),
        ],
    ])


def subs_menu_kb(subs: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for s in subs:
        icon = "🔒" if s["is_required"] else "🔓"
        rows.append([
            InlineKeyboardButton(
                text=f"🗑 {icon} {s['title']}",
                callback_data=f"sub:del:{s['id']}",
            )
        ])
    rows.append([
        InlineKeyboardButton(text="➕ Добавить", callback_data="sub:add"),
        InlineKeyboardButton(text="◀️ Назад",   callback_data="admin:main"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)
