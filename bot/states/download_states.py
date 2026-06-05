from aiogram.fsm.state import State, StatesGroup


class DownloadStates(StatesGroup):
    # Состояние ожидания выбора качества видео пользователем
    waiting_for_quality = State()
