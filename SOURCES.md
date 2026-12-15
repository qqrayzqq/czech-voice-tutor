# Просмотренные и применённые источники

14.12.2026 · [Исправления интерфейса и повторное ревью](docs/reports/ui-2026-12-14/REPORT.md).
За основу взяты локальный профиль, меню времени и три отчёта аудита от 14 декабря.
Применены режимы fix, polish и audit локальной web-vibecoding-library. Сравнение собрано в режиме feature по локальному снимку до правок. Приоритет верхнего блока уточнён владельцем.
Измерения получены в Chromium и WebKit на тестовых данных. Новых зависимостей интерфейса нет.

Дополнение03.12.2026: для добровольных напоминаний просмотрены и применены
[Vercel Schedules limits](https://vercel.com/docs/schedules/limits),
[configuration](https://vercel.com/docs/schedules/configuration),
[path target authentication](https://vercel.com/docs/schedules/handle-runs).
В `vercel.json` подготовлен один path schedule каждые15минут+jitter15,
защищённый CRON_SECRET. Миграция и гонки проверены на disposable PostgreSQL;
регистрация расписания и настоящая доставка в Production не проверялись.
Frontend сохраняет существующее оформление и нативные HTML-формы/details;
новые внешние UI-компоненты и зависимости не переносились. [Результат](docs/reports/pilot-engagement-2026-12-03.md).

03.12.2026. Проход по существующему Mini App; исходники внешних компонентов не переносились.

| Источник | Статус и применение |
|---|---|
| [ImageGen](/Users/rayzqq/.codex/skills/.system/imagegen/SKILL.md) | Применён встроенный инструмент. Созданы три эскиза концепции č в реплике. Владелец выбрал залитый№2; добавлены поля под круг. [Исходные промпты](docs/design/avatar-2026-12-03/prompts.json), [промпт доработки](docs/design/avatar-2026-12-03/avatar-filled-final-prompt.json) и PNG сохранены в проекте; круг и32/48px просмотрены на светлом и тёмном фоне. |
| [WAI APG: Tabs](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/) | Просмотрен. Сверены роли вкладок, стрелки и Home/End; существующее управление сохранено. Проверено клавиатурой и Node. |
| [WAI APG: Modal Dialog](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/) | Просмотрен. Модальность отклонена: перевод должен позволять выбрать другое слово. Сохранены Escape и возврат фокуса; при открытии всего ответа с клавиатуры фокус переходит на ручку. |
| [Lucide: Accessibility](https://lucide.dev/how-to/accessibility) | Применён. Существующий info добавлен к короткой подсказке; декоративный SVG скрыт от скринридера. Возврат в чат получил aria-label, повтор сохранения увеличен до 44 px. |
| [Frontend Design](/Users/rayzqq/web-vibecoding-library/skills/frontend-design/SKILL.md) | Применён. Сохранены Inter, текущая зелёная палитра и композиция. Подсказка стала короче, управление панелью получило видимые подписи. Решения в DESIGN.md. |
| [UI/UX Pro Max](/Users/rayzqq/web-vibecoding-library/skills/ui-ux-pro-max/SKILL.md) | Применён. Поиск `dragging movements`, домен ux: сохранена кнопочная альтернатива перетягиванию. Проверены контраст и размеры нажатия. |
| [Web Design Guidelines](/Users/rayzqq/web-vibecoding-library/skills/web-design-guidelines/references/command.md) | Применён сохранённый снимок правил. Проверены подписи, фокус, состояния, переносы, темы. Исправлено перекрытие выбранного слова панелью. |
| [Webapp Testing](/Users/rayzqq/web-vibecoding-library/skills/webapp-testing/SKILL.md) | Применён порядок «сначала работающий интерфейс, затем действия и проверки». UI управлялся через доступный CUA; стенд с фейковым API сохранён в tests/api. Итог: 12 сочетаний ширины/локали/темы и проверки жестов. |
| [MDN: details](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/details) | Применён. В «Практике» фраза и копирование перенесены в нативный раскрываемый блок; проверены закрытое/открытое состояние и управление клавишей пробела. |
| [Telegram: локализованные описания](https://core.telegram.org/bots/api#setmydescription) | Применено при подготовке RU/UK текста и команды владельца: language_code=ru/uk, общий вариант с пустым кодом. Автоматический выбор подтверждён официальной документацией. Метаданные Telegram не записывались. |
| [Telegram Bot Features](https://core.telegram.org/bots/features#about-text-description-and-profile-media), [Bot API](https://core.telegram.org/bots/api#setmydescription), [Main Mini App previews](https://core.telegram.org/api/bots/webapps#main-mini-app-previews) | Просмотрены для второго этапа. Подтверждённые поверхности и ограничения, пробелы документации и варианты оформления записаны в брифе. Изображения не создавались, Telegram не изменялся. |

Первые баннеры Description Picture созданы встроенным ImageGen: [первый промпт](docs/design/description-2026-12-03/banner-prompt.json), [доработка](docs/design/description-2026-12-03/banner-v2-prompt.json). После замечания о качестве подготовлен отдельный [векторный баннер](docs/design/description-2026-12-03/description-banner-vector.svg) с PNG640×360: нативные фигуры и Avenir Next в кривых, [CoreText-рендер](docs/design/description-2026-12-03/render-vector-banner.swift). Размер фото640×360 подтверждён присланной формой BotFather. Растровые оригиналы сохранены.

[Результаты и ограничения проверок](docs/reports/mini-app-readiness-2026-12-03.md).

03.12.2026, итоги и элементы практики. Применены Frontend Design, UI/UX Pro Max,
Web Design Guidelines и Webapp Testing из `/Users/rayzqq/web-vibecoding-library`:
сохранение стиля, видимый фокус, переносы, касания, проверки поведения в браузере.
[WAI APG: select-only combobox](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/examples/combobox-select-only/)
и [radio group](https://www.w3.org/WAI/ARIA/apg/patterns/radio/) прочитаны для
стрелок, Enter/Space/Tab, Escape, aria-activedescendant и управления фокусом.
Исходный код внешних компонентов не переносился. [Проверки](docs/reports/practice-recap-polish-2026-12-03.md).

03.12.2026, контекст голосового и форма: повторно применены библиотечные
Frontend Design, Web Design Guidelines(references/command.md), Webapp Testing.
Сохранены токены/Inter/старые карточки; добавлены семантические del/ins,
textContent, независимые draft/UUID и aria-live подтверждение. Браузером
проверены две темы/RU/UK/узкие экраны/200%текст формы/поздние ответыAPI.
[Проверки](docs/reports/feedback-context-2026-12-03.md).

04.12.2026, огонь серии — `/Users/rayzqq/web-vibecoding-library`:
- Прочитаны AGENTS.md/SKILL.md, индекс SITES.md и выбор SKILLS.md. Применён
  [Design Motion Principles](/Users/rayzqq/web-vibecoding-library/skills/design-motion-principles/SKILL.md),
  workflow/create, accessibility/creation-gotchas/Jakub и разделы Emil/Motion Cookbook:
  короткое подтверждение нового дня, частота раз в день, transform/opacity, reduced motion.
- [Lucide Flame](https://lucide.dev/icons/flame),
  [официальный SVG](https://github.com/lucide-icons/lucide/blob/main/icons/flame.svg):
  исходник загружен из raw.githubusercontent.com и прочитан. Перенесён внешний path,
  адаптирован под заливку; золотая сердцевина и подложка собственные.
  Лицензия ISC уже включена в `src/czech_tutor/api/static/assets/lucide-LICENSE.txt`.
- [Motion animate](https://motion.dev/docs/animate),
  [easing](https://motion.dev/docs/easing-functions): прочитаны как справочник;
  пакет/код не перенесён, эффект реализован через native Web Animations API.
- [Uiverse fire](https://uiverse.io/elements?search=fire) и
  [camping loader](https://uiverse.io/zanina-yassine/tame-wolverine-39): просмотрены
  каталог/метаданные. Постоянная сцена избыточна для серии; исходник не копировался,
  интерактивное демо не проверялось. Выбран компактный Lucide.

[Результат и реальные локальные проверки](docs/reports/streak-flame-2026-12-04.md).

04.12.2026, уточнение серии: те же Frontend Design и Design Motion Principles.
Внешние галочки заменены внутренними точками. Движение 1400 мс, слабый ореол,
постепенный набор цвета и малое покачивание; без новых источников/зависимостей.
Снимки и запись обновлены в [отчёте](docs/reports/streak-flame-2026-12-04.md).


04.12.2026, звёзды общего отзыва:
- [Lucide Star](https://lucide.dev/icons/star),
  [официальный SVG](https://github.com/lucide-icons/lucide/blob/main/icons/star.svg):
  просмотрен и применён. SVG получен из raw.githubusercontent.com, внешний path
  перенесён в локальный `assets/icons.svg#star`; заливка/цвет адаптированы под темы.
  ISC сохранена в `assets/lucide-LICENSE.txt`, новых зависимостей нет.
- [WAI APG Rating Radio Group](https://www.w3.org/WAI/ARIA/apg/patterns/radio/examples/radio-rating/):
  просмотрен и применён как образец поведения пятизвёздочной оценки: доступные
  имена, фокус, кумулятивное заполнение, стрелки и Space. Пример JS/ARIA не копировался;
  реализация использует нативные HTML radio + fieldset/legend.
- Frontend Design и UI/UX Pro Max: применены из библиотеки/установленных навыков;
  локальный поиск `radio group keyboard labels` дал правила подписей. Клавиатурное
  поведение проверено по первичному WAI APG, касания/переносы/темы — Chromium.

[Результат и проверки](docs/reports/feedback-stars-2026-12-04.md).


04.12.2026, раннее зажигание:
[Telegram Mini Apps](https://core.telegram.org/bots/webapps#events-available-for-mini-apps)
— просмотрен и применён. Проверены isActive, activated/deactivated,
viewportChanged.isStateStable, viewportHeight/viewportStableHeight и смысл ready().
В `practice-activity.mjs` добавлены сигналы готовности и пауза800мс;
проверено Chromium с моделированием нативных событий, без настоящего Telegram.
[Отчёт](docs/reports/streak-visible-start-2026-12-04.md).
