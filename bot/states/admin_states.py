from aiogram.fsm.state import State, StatesGroup


class BroadcastStates(StatesGroup):
    choosing_type   = State()  # select text / photo / video
    waiting_content = State()  # receive the actual content from admin
    asking_buttons  = State()  # yes/no: add inline buttons?
    waiting_buttons = State()  # receive button layout text
    confirming      = State()  # preview shown, waiting for confirm/cancel


class SubStates(StatesGroup):
    waiting_channel_id = State()
    waiting_title      = State()
    waiting_url        = State()
    waiting_type       = State()  # required / optional
