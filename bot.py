"""Telegram bot (aiogram 3.x) for reminders: tasks + birthdays."""
from __future__ import annotations

import os
import asyncio
import logging
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, Router, F, types
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext
from aiogram.filters import Command
from states import ReminderState
from utils import (
    load_data,
    save_data,
    validate_date,
    validate_time,
    find_due_reminders,
    mark_sent,
    parse_birthday_input,
    parse_task_datetime,
)

# Load environment variables before reading token
load_dotenv()

# Basic logging configuration
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("TG_BOT_TOKEN") or os.getenv("BOT_TOKEN") or os.getenv("TOKEN")
logger.debug("BOT_TOKEN present: %s", bool(BOT_TOKEN))

bot = Bot(token=BOT_TOKEN) if BOT_TOKEN else None
dp = Dispatcher()
router = Router()


def main_menu_keyboard() -> InlineKeyboardMarkup:
    """Return the main inline keyboard used by /start."""
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎂 День рождения", callback_data="add_birthday")],
        [InlineKeyboardButton(text="📝 Задача", callback_data="add_task")],
        [InlineKeyboardButton(text="📋 Список", callback_data="list")],
    ])
    return kb


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="back")]]
    )


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")]]
    )


def menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🏠 В главное меню", callback_data="back")]]
    )


async def show_main_menu(target: types.Message | types.CallbackQuery) -> None:
    kb = main_menu_keyboard()
    if isinstance(target, types.CallbackQuery):
        await target.message.edit_text("Выберите действие:", reply_markup=kb)
    else:
        await target.answer("Выберите действие:", reply_markup=kb)


@router.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    """Send welcome message with inline options keyboard."""
    try:
        await state.clear()
        kb = main_menu_keyboard()
        await message.answer("Привет! Выберите действие:", reply_markup=kb)
    except Exception:
        logger.exception("Error in /start")


@router.message(Command("cancel"))
async def cmd_cancel(message: types.Message, state: FSMContext):
    try:
        await state.clear()
        await message.answer("Действие отменено.", reply_markup=main_menu_keyboard())
    except Exception:
        logger.exception("Error in /cancel")


@router.callback_query(F.data == "add_birthday")
async def cb_add_birthday(query: types.CallbackQuery, state: FSMContext):
    """Start adding a birthday: save type in FSM and ask for title/text."""
    try:
        await query.answer()
        await state.clear()
        await state.update_data(kind="birthday")
        await state.set_state(ReminderState.waiting_birthday_name)
        await query.message.edit_text(
            "Введите имя и дату рождения в формате: Имя, ДД.ММ.ГГГГ\n"
            "Например: Арлекинон, 09.04.2026",
            reply_markup=cancel_keyboard(),
        )
    except Exception:
        logger.exception("Error in add_birthday callback")


@router.callback_query(F.data == "add_task")
async def cb_add_task(query: types.CallbackQuery, state: FSMContext):
    """Start adding a generic task: save type and ask for title/text."""
    try:
        await query.answer()
        await state.clear()
        await state.update_data(kind="task")
        await state.set_state(ReminderState.waiting_task_text)
        await query.message.edit_text(
            "Введите описание задачи (например: Купить подарок):",
            reply_markup=cancel_keyboard(),
        )
    except Exception:
        logger.exception("Error in add_task callback")


@router.message(Command("add"))
async def cmd_add(message: types.Message, state: FSMContext):
    """Add task reminder.

    - /add без аргументов -> FSM (текст -> дата -> время)
    - /add <текст> | <дата> <время>
    - /add <текст> <дата> <время>
    """
    try:
        text = (message.text or "").strip()
        args = text.split(maxsplit=1)
        if len(args) == 1:
            await state.clear()
            await state.update_data(kind="task")
            await state.set_state(ReminderState.waiting_task_text)
            await message.answer(
                "Введите описание задачи (например: Купить подарок):",
                reply_markup=cancel_keyboard(),
            )
            return

        raw = args[1].strip()
        parsed = _parse_add_command_payload(raw)
        if not parsed:
            await message.answer(
                "Не понял формат.\n\n"
                "Примеры:\n"
                "/add Купить подарок 09.04.2026 15:00\n"
                "/add Купить подарок | 09.04.2026 15:00"
            )
            return

        task_text, date_s, time_s = parsed
        chat_id = str(message.from_user.id)
        data_all = load_data()
        user_list = data_all.get(chat_id) or []
        if not isinstance(user_list, list):
            user_list = []
        user_list.append(
            {"type": "task", "text": task_text, "date": date_s, "time": time_s, "sent": False}
        )
        data_all[chat_id] = user_list
        save_data(data_all)
        logger.info("Added task reminder for %s: %s %s %s", chat_id, task_text, date_s, time_s)

        await message.answer(
            f"Сохранено: 📝 {task_text} — {date_s} {time_s}",
            reply_markup=main_menu_keyboard(),
        )
    except Exception:
        logger.exception("Error in /add")


def _parse_add_command_payload(raw: str) -> Optional[Tuple[str, str, str]]:
    raw = (raw or "").strip()
    if not raw:
        return None

    # Format: "<text> | <date> <time>"
    if "|" in raw:
        left, right = raw.split("|", 1)
        task_text = left.strip()
        right_parts = right.strip().split()
        if len(right_parts) != 2:
            return None
        date_s, time_s = right_parts
        if not task_text or not validate_date(date_s) or not validate_time(time_s):
            return None
        return task_text, date_s, time_s

    # Format: "<text> <date> <time>" (date+time are last 2 tokens)
    parts = raw.split()
    if len(parts) < 3:
        return None
    date_s, time_s = parts[-2], parts[-1]
    task_text = " ".join(parts[:-2]).strip()
    if not task_text or not validate_date(date_s) or not validate_time(time_s):
        return None
    return task_text, date_s, time_s


@router.callback_query(F.data == "list")
async def cb_list(query: types.CallbackQuery):
    """List reminders for current user_id. Uses `reminders.json` structure where
    keys are stringified chat_ids mapping to a list of reminder objects.
    """
    try:
        chat_id = str(query.from_user.id)
        data = load_data()
        user_list = data.get(chat_id) or []
        await query.answer()

        if not user_list:
            await query.message.edit_text("У вас нет напоминаний.", reply_markup=back_keyboard())
            return

        lines = []
        for i, rem in enumerate(user_list, start=1):
            if not isinstance(rem, dict):
                continue
            if rem.get("type") == "birthday":
                lines.append(f"{i}. 🎂 {rem.get('name', '(без имени)')} — {rem.get('date', '—')}")
            else:
                lines.append(
                    f"{i}. 📝 {rem.get('text', '(без текста)')} — {rem.get('date', '—')} {rem.get('time', '')}".rstrip()
                )

        await query.message.edit_text(
            "Ваши напоминания:\n\n" + ("\n".join(lines) if lines else "(пусто)"),
            reply_markup=back_keyboard(),
        )
    except Exception:
        logger.exception("Error in list callback")


@router.message(Command("list"))
async def cmd_list(message: types.Message):
    """Show reminders via /list command"""
    try:
        chat_id = str(message.from_user.id)
        data = load_data()
        user_list = data.get(chat_id) or []
        if not user_list:
            await message.answer("У вас нет напоминаний.", reply_markup=main_menu_keyboard())
            return
        lines = []
        for i, rem in enumerate(user_list, start=1):
            if not isinstance(rem, dict):
                continue
            if rem.get("type") == "birthday":
                lines.append(f"{i}. 🎂 {rem.get('name')} — {rem.get('date')}")
            else:
                lines.append(f"{i}. 📝 {rem.get('text')} — {rem.get('date')} {rem.get('time','')}".rstrip())
        await message.answer("Ваши напоминания:\n\n" + "\n".join(lines), reply_markup=main_menu_keyboard())
    except Exception:
        logger.exception("Error in /list")


@router.callback_query(F.data == "back")
async def cb_back(query: types.CallbackQuery):
    """Return to main menu by editing the message with the main keyboard."""
    try:
        await query.answer()
        kb = main_menu_keyboard()
        await query.message.edit_text("Выберите действие:", reply_markup=kb)
    except Exception:
        logger.exception("Error in back callback")

@router.callback_query(F.data == "cancel")
async def cb_cancel(query: types.CallbackQuery, state: FSMContext):
    try:
        await query.answer()
        await state.clear()
        await query.message.edit_text("Действие отменено.", reply_markup=main_menu_keyboard())
    except Exception:
        logger.exception("Error in cancel callback")

@router.message(ReminderState.waiting_birthday_name)
async def handle_birthday_input(message: types.Message, state: FSMContext):
    try:
        parsed = parse_birthday_input((message.text or "").strip())
        if not parsed:
            await message.answer(
                "Неверный формат.\n"
                "Введите так: Имя, ДД.ММ.ГГГГ\n"
                "Например: Данила, 09.04.2026",
                reply_markup=cancel_keyboard(),
            )
            return

        name, dm = parsed
        chat_id = str(message.from_user.id)
        data_all = load_data()
        user_list = data_all.get(chat_id) or []
        if not isinstance(user_list, list):
            user_list = []
        user_list.append({"type": "birthday", "name": name, "date": dm, "sent": False})
        data_all[chat_id] = user_list
        save_data(data_all)
        logger.info("Added birthday reminder for %s: %s %s", chat_id, name, dm)

        await state.clear()
        await message.answer(
            f"Сохранено: 🎂 {name} — {dm}",
            reply_markup=main_menu_keyboard(),
        )
    except Exception:
        logger.exception("Error in birthday FSM")


@router.message(ReminderState.waiting_task_text)
async def handle_task_text(message: types.Message, state: FSMContext):
    try:
        txt = (message.text or "").strip()
        if not txt:
            await message.answer("Текст задачи не может быть пустым. Введите ещё раз:", reply_markup=cancel_keyboard())
            return
        await state.update_data(text=txt)
        await state.set_state(ReminderState.waiting_task_date)
        await message.answer("Введите дату в формате ДД.ММ.ГГГГ:", reply_markup=cancel_keyboard())
    except Exception:
        logger.exception("Error in task_text FSM")


@router.message(ReminderState.waiting_task_date)
async def handle_task_date(message: types.Message, state: FSMContext):
    try:
        date_s = (message.text or "").strip()
        if not validate_date(date_s):
            await message.answer("Неверная дата. Нужно ДД.ММ.ГГГГ. Введите ещё раз:", reply_markup=cancel_keyboard())
            return
        await state.update_data(date=date_s)
        await state.set_state(ReminderState.waiting_task_time)
        await message.answer("Введите время в формате ЧЧ:ММ:", reply_markup=cancel_keyboard())
    except Exception:
        logger.exception("Error in task_date FSM")


@router.message(ReminderState.waiting_task_time)
async def handle_task_time(message: types.Message, state: FSMContext):
    try:
        time_s = (message.text or "").strip()
        if not validate_time(time_s):
            await message.answer("Неверное время. Нужно ЧЧ:ММ. Введите ещё раз:", reply_markup=cancel_keyboard())
            return

        data = await state.get_data()
        text = str(data.get("text") or "").strip()
        date_s = str(data.get("date") or "").strip()
        if not text or not date_s:
            await state.clear()
            await message.answer("Состояние сбилось. Начните заново.", reply_markup=main_menu_keyboard())
            return

        if not parse_task_datetime(date_s, time_s):
            await message.answer("Не удалось распознать дату/время. Введите время ещё раз:", reply_markup=cancel_keyboard())
            return

        chat_id = str(message.from_user.id)
        data_all = load_data()
        user_list = data_all.get(chat_id) or []
        if not isinstance(user_list, list):
            user_list = []
        user_list.append({"type": "task", "text": text, "date": date_s, "time": time_s, "sent": False})
        data_all[chat_id] = user_list
        save_data(data_all)
        logger.info("Added task reminder for %s: %s %s %s", chat_id, text, date_s, time_s)

        await state.clear()
        await message.answer(
            f"Сохранено: 📝 {text} — {date_s} {time_s}",
            reply_markup=main_menu_keyboard(),
        )
    except Exception:
        logger.exception("Error in task_time FSM")


async def check_reminders_loop(bot: Bot) -> None:
    """Background loop that checks reminders every minute and sends due ones."""
    logger.info("Reminders loop started")
    while True:
        try:
            now = datetime.now()
            due = find_due_reminders(now)
            if due:
                logger.info("Found %d due reminders", len(due))
            for chat_id, idx, rem in due:
                try:
                    target = int(chat_id)
                    if rem.get("type") == "birthday":
                        name = rem.get("name", "кто-то")
                        date_dm = rem.get("date", "")
                        text = f"Напоминание: день рождения {name} — {date_dm}"
                    else:
                        text = f"Напоминание: {rem.get('text')} — {rem.get('date')} {rem.get('time')}"
                    await bot.send_message(target, text)
                    mark_sent(chat_id, idx)
                    logger.info("Sent reminder to %s (idx=%s, type=%s)", chat_id, idx, rem.get("type"))
                except Exception:
                    logger.exception("Failed to send reminder to %s", chat_id)
        except Exception:
            logger.exception("Error in reminders loop")
        # sleep until next minute tick
        await asyncio.sleep(60)


# Register router on the global dispatcher. If this module is imported and dp is used
# in main program, ensure this router is included there as well.
dp.include_router(router)


async def main() -> None:
    """Start the bot: ensure router is included, create Bot if needed and begin polling."""
    logger.info("Bot starting...")

    token = os.getenv("TG_BOT_TOKEN") or os.getenv("BOT_TOKEN") or os.getenv("TOKEN")
    if not token:
        logger.error("No bot token found in TG_BOT_TOKEN or TOKEN environment variables. Exiting.")
        return

    # ensure bot object exists and is initialized with token
    global bot, dp, router
    if bot is None:
        bot = Bot(token=token)

    # Ensure router is included on dispatcher (safe to call multiple times)
    try:
        dp.include_router(router)
    except Exception:
        # already included or other harmless issue
        pass

    # start background reminders loop
    try:
        asyncio.create_task(check_reminders_loop(bot))
    except Exception:
        logger.exception("Failed to start reminders loop task")

    logger.info("Polling started")
    try:
        await dp.start_polling(bot)
    finally:
        try:
            await bot.session.close()
        except Exception as ex:
            logger.warning("Error closing bot session: %s", ex)
        logger.info("Bot stopped")


if __name__ == '__main__':
    asyncio.run(main())
