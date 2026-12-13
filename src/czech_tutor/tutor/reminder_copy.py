"""Short paired invitations and Czech conversation starters, without learner data."""

from secrets import token_hex

# Keep the order stable. A sent message and its button share the same variant.
_PROMPTS = (
    (
        "Есть минутка продолжить разговор? Расскажи по-чешски об одной хорошей мелочи за сегодня ☀️",
        "Є хвилинка для практики? Можемо продовжити розмову. Що приємного сталося сьогодні? ☀️",
        "Got a minute for Czech? Tell me about one little thing that made you smile today ☀️",
        "Co ti dnes udělalo radost?",
    ),
    (
        "☕ Представь, что мы в кафе. Как закажешь свой любимый напиток по-чешски?",
        "☕ Уяви, що ми в кав’ярні. Як замовиш свій улюблений напій чеською?",
        "☕ Imagine we’re in a café. How would you order your favourite drink in Czech?",
        "Dobrý den! Co si dáte k pití?",
    ),
    (
        "Встреча через час, а ты не успеваешь. Попробуем договориться о другом времени по-чешски?",
        "Зустріч за годину, а ти не встигаєш. Спробуємо домовитися чеською про інший час?",
        "Our meeting is in an hour and you can’t make it. Can we find another time in Czech?",
        "Tak za hodinu před kinem. Platí to?",
    ),
    (
        "Если бы завтра был свободный день, куда бы мы поехали? Предложи место по-чешски 🚆",
        "Якби завтра був вільний день, куди б ми поїхали? Запропонуй місце чеською 🚆",
        "Imagine we have tomorrow off. Suggest somewhere to go in Czech 🚆",
        "Kam pojedeme na výlet a proč zrovna tam?",
    ),
    (
        "Давай сыграем в угадайку. Опиши по-чешски предмет рядом с тобой, а я попробую угадать.",
        "Зіграємо у вгадайку? Опиши чеською предмет поруч із тобою, а я спробую вгадати.",
        "Let’s play a guessing game. Describe something nearby in Czech and see if I can guess it.",
        "Zkus začít slovy „Hádej, co to je!“ Jak to vypadá a k čemu to je?",
    ),
    (
        "🍲 Сегодня ты выбираешь ужин. Как по-чешски объяснишь, что будем готовить?",
        "🍲 Сьогодні ти обираєш вечерю. Як поясниш чеською, що будемо готувати?",
        "🍲 Dinner is your choice tonight. Tell me in Czech what we’re cooking.",
        "Co si dnes uvaříme? Co máme koupit?",
    ),
    (
        "Мини-сценка на чешском. В магазине тебе дали не тот размер. Как попросишь другой?",
        "Мінісценка чеською. У магазині тобі дали не той розмір. Як попросиш інший?",
        "A quick scene in Czech. The shop assistant brought the wrong size. Ask for another one.",
        "Jak vám to tričko sedí?",
    ),
    (
        "🎬 Помоги выбрать фильм на вечер. Посоветуй что-нибудь по-чешски, только без спойлеров!",
        "🎬 Допоможи обрати фільм на вечір. Порадь щось чеською, тільки без спойлерів!",
        "🎬 Help me pick a film for tonight. Give me a recommendation in Czech, no spoilers!",
        "Na co se mám dnes podívat? Proč se ti ten film líbí?",
    ),
    (
        "Как насчёт прогулки? Пригласи меня по-чешски и предложи, где встретимся 🌿",
        "Може, прогуляємося? Запроси мене чеською й запропонуй, де зустрінемося 🌿",
        "Fancy a walk? Invite me in Czech and suggest a meeting spot 🌿",
        "Mám dnes odpoledne volno. Co podnikneme?",
    ),
    (
        "На остановке незнакомец спрашивает дорогу. Поможем ему по-чешски?",
        "На зупинці незнайомець питає дорогу. Допоможемо йому чеською?",
        "Someone at the tram stop needs directions. Can you help them in Czech?",
        "Promiňte, jak se odsud dostanu na nádraží?",
    ),
    (
        "🎧 Что сейчас крутится у тебя в наушниках? Расскажи по-чешски, хватит и одной фразы.",
        "🎧 Що зараз звучить у твоїх навушниках? Розкажи чеською, вистачить і однієї фрази.",
        "🎧 What’s on your playlist lately? One sentence in Czech is enough.",
        "Co poslední dobou posloucháš?",
    ),
    (
        "Попрактикуемся? Представь, что собеседник говорит слишком быстро. Что скажешь?",
        "Потренуємо корисну фразу? Уяви, що співрозмовник говорить надто швидко. Що скажеш?",
        "Let’s practise a useful phrase. Someone is speaking too fast. What would you say?",
        "Jak někoho požádáš, aby mluvil pomaleji?",
    ),
)


def next_token(previous: str | None) -> str:
    # Preserve the 24-hex callback format. The final byte selects the prompt.
    variant = (int(previous[-2:], 16) + 1) % len(_PROMPTS) if previous else 0
    return token_hex(11) + f"{variant:02x}"


def reminder_text(language: str, token: str = "00") -> str:
    variant = int(token[-2:], 16) % len(_PROMPTS)
    return _PROMPTS[variant][{"uk": 1, "en": 2}.get(language, 0)]


def starter_text(language: str, token: str) -> str:
    variant = int(token[-2:], 16) % len(_PROMPTS)
    lead = {
        "ru": "Ответь по-чешски. Можно одной фразой.",
        "uk": "Напиши відповідь чеською. Можна однією фразою.",
        "en": "Reply in Czech. One sentence is enough.",
    }
    return f"{_PROMPTS[variant][3]}\n\n{lead.get(language, lead['ru'])}"
