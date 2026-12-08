"""A single owner-only entry into the beta control panel."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from czech_tutor.telegram.access_handlers import PILOT_REVIEWER_ID
from czech_tutor.telegram.menu import mini_app_page


def create_pilot_admin_router(
    session_factory=None, *, reviewer_id: int = PILOT_REVIEWER_ID,
    admin_user_ids: frozenset[int] = frozenset(), mini_app_url: str | None = None,
) -> Router:
    """Legacy inspection commands are links, never a second data-access surface."""
    router = Router(name='beta_admin_entry')
    router.message.filter(F.chat.type == 'private', F.from_user.id == reviewer_id,
                          F.chat.id == reviewer_id)

    commands = ['admin']
    if mini_app_url:
        commands.extend(('pilot_stats', 'pilot_reports', 'pilot_feedback',
                         'pilot_requests', 'pilot_budget', 'admit', 'revoke'))

    @router.message(Command(*commands))
    async def open_panel(message: Message) -> None:
        if not mini_app_url:
            await message.answer('Бета-панель временно недоступна.', parse_mode=None)
            return
        await message.answer(
            'Бета-панель: участники, заявки, обращения, расходы и технические события.',
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                text='Открыть бета-панель',
                web_app=WebAppInfo(url=mini_app_page(mini_app_url, 'admin.html')),
            )]]),
        )

    return router
