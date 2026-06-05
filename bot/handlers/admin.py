import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config.settings import settings
from db.database import (
    add_subscription,
    get_all_user_ids,
    get_stats,
    get_subscriptions,
    remove_subscription,
)
from keyboards.admin import (
    back_to_main_kb,
    broadcast_confirm_kb,
    broadcast_type_kb,
    buttons_ask_kb,
    main_menu_kb,
    subs_menu_kb,
)
from states.admin_states import BroadcastStates, SubStates

logger = logging.getLogger(__name__)
router = Router()


def _is_admin(user_id: int) -> bool:
    return user_id in settings.ADMIN_IDS


# ─── Main panel ───────────────────────────────────────────────────────────────

@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("🔧 <b>Панель администратора</b>", reply_markup=main_menu_kb())


@router.callback_query(F.data == "admin:main")
async def cb_admin_main(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    await state.clear()
    await callback.message.edit_text("🔧 <b>Панель администратора</b>", reply_markup=main_menu_kb())
    await callback.answer()


# ─── Statistics ───────────────────────────────────────────────────────────────

@router.callback_query(F.data == "admin:stats")
async def cb_stats(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        return
    s = await get_stats()
    fail_pct = round(s["fail"] / s["total_requests"] * 100) if s["total_requests"] else 0
    text = (
        "📊 <b>Статистика</b>\n\n"
        f"👥 Пользователей: <b>{s['total_users']}</b>\n\n"
        f"📥 Всего запросов: <b>{s['total_requests']}</b>\n"
        f"  ✅ Успешных: <b>{s['success']}</b>\n"
        f"  ❌ Неудачных: <b>{s['fail']}</b> ({fail_pct}%)\n\n"
        f"📅 Сегодня:\n"
        f"  📥 Запросов: <b>{s['today_requests']}</b>\n"
        f"  ✅ Успешных: <b>{s['today_success']}</b>"
    )
    await callback.message.edit_text(text, reply_markup=back_to_main_kb())
    await callback.answer()


# ─── Broadcast ────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "admin:broadcast")
async def cb_broadcast_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    await state.clear()
    await state.set_state(BroadcastStates.choosing_type)
    await callback.message.edit_text(
        "📢 <b>Рассылка</b>\n\nВыбери формат контента:",
        reply_markup=broadcast_type_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("broadcast_type:"), BroadcastStates.choosing_type)
async def cb_broadcast_type(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    content_type = callback.data.split(":")[1]
    await state.update_data(content_type=content_type)
    await state.set_state(BroadcastStates.waiting_content)

    prompts = {
        "text":  "✏️ Отправь текст для рассылки:",
        "photo": "🖼 Отправь фото (подпись необязательна):",
        "video": "🎥 Отправь видео (подпись необязательна):",
    }
    await callback.message.edit_text(prompts[content_type], reply_markup=None)
    await callback.answer()


@router.message(BroadcastStates.waiting_content)
async def handle_broadcast_content(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    content_type = data["content_type"]

    if content_type == "text":
        if not message.text:
            await message.answer("❌ Отправь текстовое сообщение.")
            return
        await state.update_data(text=message.text, file_id=None, caption=None)

    elif content_type == "photo":
        if not message.photo:
            await message.answer("❌ Отправь фото.")
            return
        await state.update_data(
            text=None,
            file_id=message.photo[-1].file_id,
            caption=message.caption or "",
        )

    elif content_type == "video":
        if not message.video:
            await message.answer("❌ Отправь видео.")
            return
        await state.update_data(
            text=None,
            file_id=message.video.file_id,
            caption=message.caption or "",
        )

    await state.set_state(BroadcastStates.asking_buttons)
    await message.answer(
        "Добавить инлайн-кнопки к рассылке?",
        reply_markup=buttons_ask_kb(),
    )


@router.callback_query(F.data == "broadcast_buttons:no", BroadcastStates.asking_buttons)
async def cb_no_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    await state.update_data(buttons=None)
    await callback.message.edit_reply_markup(reply_markup=None)
    await _show_preview(callback.message, state)
    await callback.answer()


@router.callback_query(F.data == "broadcast_buttons:yes", BroadcastStates.asking_buttons)
async def cb_yes_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    await state.set_state(BroadcastStates.waiting_buttons)
    await callback.message.edit_text(
        "Отправь кнопки в формате:\n\n"
        "<code>Текст кнопки|https://url.com</code>\n\n"
        "Каждая строка — отдельная кнопка.\n"
        "Несколько кнопок в одной строке разделяй через <code>||</code>:\n"
        "<code>Кнопка 1|https://url1.com || Кнопка 2|https://url2.com</code>",
        reply_markup=None,
    )
    await callback.answer()


@router.message(BroadcastStates.waiting_buttons)
async def handle_broadcast_buttons(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    if not message.text:
        await message.answer("❌ Отправь текстовое сообщение с кнопками.")
        return

    rows = []
    for line in message.text.strip().splitlines():
        row = []
        for btn_str in line.split("||"):
            parts = btn_str.strip().split("|", 1)
            if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                row.append({"text": parts[0].strip(), "url": parts[1].strip()})
        if row:
            rows.append(row)

    if not rows:
        await message.answer(
            "❌ Не удалось распознать кнопки.\n"
            "Проверь формат: <code>Название|https://url.com</code>"
        )
        return

    await state.update_data(buttons=rows)
    await _show_preview(message, state)


def _build_markup(buttons: list[list[dict]] | None) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=b["text"], url=b["url"]) for b in row]
            for row in buttons
        ]
    )


async def _show_preview(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    content_type = data["content_type"]
    text = data.get("text")
    file_id = data.get("file_id")
    caption = data.get("caption") or None
    markup = _build_markup(data.get("buttons"))

    await msg.answer("👀 <b>Предпросмотр рассылки:</b>")

    if content_type == "text":
        await msg.answer(text, reply_markup=markup)
    elif content_type == "photo":
        await msg.answer_photo(file_id, caption=caption, reply_markup=markup)
    elif content_type == "video":
        await msg.answer_video(file_id, caption=caption, reply_markup=markup)

    await state.set_state(BroadcastStates.confirming)
    await msg.answer("Подтверди отправку рассылки:", reply_markup=broadcast_confirm_kb())


@router.callback_query(F.data == "broadcast:cancel", BroadcastStates.confirming)
async def cb_broadcast_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    await state.clear()
    await callback.message.edit_text(
        "❌ Рассылка отменена.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ В меню", callback_data="admin:main")]
        ]),
    )
    await callback.answer()


@router.callback_query(F.data == "broadcast:confirm", BroadcastStates.confirming)
async def cb_broadcast_confirm(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    if not _is_admin(callback.from_user.id):
        return

    data = await state.get_data()
    await state.clear()

    content_type = data["content_type"]
    text = data.get("text")
    file_id = data.get("file_id")
    caption = data.get("caption") or None
    markup = _build_markup(data.get("buttons"))

    user_ids = await get_all_user_ids()
    await callback.message.edit_text(
        f"📤 Рассылка запущена для <b>{len(user_ids)}</b> пользователей…"
    )
    await callback.answer()

    sent = failed = 0
    for uid in user_ids:
        try:
            if content_type == "text":
                await bot.send_message(uid, text, reply_markup=markup)
            elif content_type == "photo":
                await bot.send_photo(uid, file_id, caption=caption, reply_markup=markup)
            elif content_type == "video":
                await bot.send_video(uid, file_id, caption=caption, reply_markup=markup)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await callback.message.answer(
        f"✅ <b>Рассылка завершена</b>\n\n"
        f"📤 Доставлено: <b>{sent}</b>\n"
        f"❌ Не доставлено: <b>{failed}</b>",
        reply_markup=back_to_main_kb(),
    )


# ─── Subscriptions ────────────────────────────────────────────────────────────

def _subs_text(subs: list[dict]) -> str:
    if not subs:
        return "🔔 <b>Подписки</b>\n\nНет добавленных подписок."
    lines = ["🔔 <b>Подписки</b>\n"]
    for s in subs:
        icon = "🔒" if s["is_required"] else "🔓"
        lines.append(f"{icon} <b>{s['title']}</b> — <code>{s['channel_id']}</code>")
    lines.append("\nНажми на кнопку с 🗑 чтобы удалить.")
    return "\n".join(lines)


@router.callback_query(F.data == "admin:subs")
async def cb_subs(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    await state.clear()
    subs = await get_subscriptions()
    await callback.message.edit_text(_subs_text(subs), reply_markup=subs_menu_kb(subs))
    await callback.answer()


@router.callback_query(F.data.startswith("sub:del:"))
async def cb_sub_delete(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        return
    sub_id = int(callback.data.split(":")[2])
    await remove_subscription(sub_id)
    subs = await get_subscriptions()
    await callback.message.edit_text(_subs_text(subs), reply_markup=subs_menu_kb(subs))
    await callback.answer("✅ Удалено")


@router.callback_query(F.data == "sub:add")
async def cb_sub_add(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    await state.set_state(SubStates.waiting_channel_id)
    await callback.message.edit_text(
        "Введи username или ID канала:\n"
        "Например: <code>@mychannel</code> или <code>-1001234567890</code>",
        reply_markup=None,
    )
    await callback.answer()


@router.message(SubStates.waiting_channel_id)
async def handle_sub_channel_id(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    await state.update_data(channel_id=message.text.strip())
    await state.set_state(SubStates.waiting_title)
    await message.answer("Введи название канала (отображается на кнопке подписки):")


@router.message(SubStates.waiting_title)
async def handle_sub_title(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    await state.update_data(title=message.text.strip())
    await state.set_state(SubStates.waiting_url)
    await message.answer("Введи ссылку-приглашение (<code>https://t.me/...</code>):")


@router.message(SubStates.waiting_url)
async def handle_sub_url(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    await state.update_data(url=message.text.strip())
    await state.set_state(SubStates.waiting_type)
    await message.answer(
        "Выбери тип подписки:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🔒 Обязательная",   callback_data="sub_type:required"),
                InlineKeyboardButton(text="🔓 Необязательная", callback_data="sub_type:optional"),
            ]
        ]),
    )


@router.callback_query(F.data.startswith("sub_type:"), SubStates.waiting_type)
async def handle_sub_type(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        return
    is_required = callback.data.split(":")[1] == "required"
    data = await state.get_data()
    await add_subscription(
        channel_id=data["channel_id"],
        title=data["title"],
        url=data["url"],
        is_required=is_required,
    )
    await state.clear()

    subs = await get_subscriptions()
    label = "обязательная" if is_required else "необязательная"
    await callback.message.edit_text(
        f"✅ Подписка добавлена ({label})\n\n" + _subs_text(subs),
        reply_markup=subs_menu_kb(subs),
    )
    await callback.answer("✅ Сохранено")
