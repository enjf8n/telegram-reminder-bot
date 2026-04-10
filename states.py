"""FSM states for creating reminders."""

from aiogram.fsm.state import State, StatesGroup


class ReminderState(StatesGroup):
    # Birthday flow (one message: "Имя, ДД.ММ.ГГГГ")
    waiting_birthday_name = State()

    # Task flow (3 steps)
    waiting_task_text = State()
    waiting_task_date = State()
    waiting_task_time = State()
