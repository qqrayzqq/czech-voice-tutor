import { everyday } from './learning-everyday.mjs';
import { career } from './learning-career.mjs';
import { speech } from './learning-speech.mjs';
import { focusWords } from './learning-focus.mjs';

import { beginnerWords } from './learning-a1.mjs';
import { extraWords } from './learning-extra.mjs';

const additions = [...everyday, ...career, ...speech];

// Levels describe individual senses. Catalogue IDs are stable references to the original lessons.
const sets = [
  {
    category: 'start',
    level: 'A1',
    art: 'talk',
    titles: ['Приветствия и вежливость', 'Вітання та ввічливість', 'Greetings and manners'],
    ids: 'starter.0.0 starter.0.1 starter.0.2 starter.0.3 starter.0.4 starter.0.5 starter.0.6 starter.0.7 starter.0.8 starter.0.9 starter.0.10 starter.0.11',
  },
  {
    category: 'life',
    level: 'A1',
    art: 'cafe',
    titles: ['Кафе и пекарня', 'Кав’ярня та пекарня', 'Café and bakery'],
    ids: 'A1.02.w A1.02.p A1.02.e A1.03.w A1.03.p A1.03.e A1.04.w A1.04.p A1.04.e',
  },
  {
    category: 'life',
    level: 'A1',
    art: 'groceries',
    titles: ['Продукты', 'Продукти', 'Groceries'],
    ids: 'starter.1.0 starter.1.1 starter.1.2 starter.1.3 starter.1.4 starter.1.5 starter.1.6 starter.1.7 starter.1.8 starter.1.9 starter.1.10 starter.1.11',
  },
  {
    category: 'start',
    level: 'A1',
    art: 'clock',
    titles: ['Дни и время', 'Дні й час', 'Days and times'],
    ids: 'starter.2.0 starter.2.1 starter.2.2 starter.2.3 starter.2.5 starter.2.6 starter.2.7 starter.2.8 starter.2.9 starter.2.10 starter.2.11',
  },
  {
    category: 'life',
    level: 'A1',
    art: 'house',
    titles: ['Моя квартира', 'Моя квартира', 'My flat'],
    ids: 'starter.3.0 starter.3.1 starter.3.2 starter.3.3 starter.3.4 starter.3.5 starter.3.6 starter.3.7 starter.3.8 starter.3.9 starter.3.10 starter.3.11',
  },
  {
    category: 'start',
    level: 'A1',
    art: 'heart',
    titles: ['Семья и близкие', 'Родина та близькі', 'Family and friends'],
    ids: 'starter.4.0 starter.4.1 starter.4.2 starter.4.3 starter.4.4 starter.4.5 starter.4.6 starter.4.7 starter.4.8 starter.4.9 starter.4.10 starter.4.11',
  },
  {
    category: 'talk',
    level: 'A1',
    art: 'talk',
    titles: ['Знакомство и встреча', 'Знайомство й зустріч', 'Meeting someone'],
    ids: 'A1.01.w A1.01.p A1.01.e A1.11.w A1.11.p A1.12.w A1.12.p A1.12.e A1.08.4',
  },
  {
    category: 'life',
    level: 'A1',
    art: 'tram',
    titles: ['Как пройти и когда открыто', 'Як пройти й коли відчинено', 'Directions and opening hours'],
    ids: 'A1.05.w A1.05.p A1.05.e A1.06.w A1.06.p A1.06.e A1.07.w A1.07.p A1.07.e A1.10.w A1.10.p A1.10.e',
  },
  {
    category: 'services',
    level: 'A1',
    art: 'care',
    titles: ['Поликлиника и аптека', 'Поліклініка й аптека', 'Clinic and pharmacy'],
    ids: 'A1.08.1 A1.08.2 A1.08.3 A1.08.p A1.08.e A2.01.1 A1.09.e',
  },
  {
    category: 'life',
    level: 'A1',
    art: 'groceries',
    titles: ['Выбрать одежду', 'Вибрати одяг', 'Choosing clothes'],
    ids: 'focus.0.0 focus.0.1 focus.0.2 focus.0.3 focus.0.4 focus.0.5 focus.0.6 focus.0.7 A2.07.w A2.07.e A2.07.p B1.06.w',
  },
  {
    category: 'life',
    level: 'A2',
    art: 'clock',
    titles: ['Распорядок дня', 'Розпорядок дня', 'Daily routine'],
    ids: 'extra.0.0 extra.0.1 extra.0.2 extra.0.3 extra.0.4 extra.0.5 extra.0.6 extra.0.7 starter.2.4',
  },
  {
    category: 'life',
    level: 'A2',
    art: 'groceries',
    titles: ['Готовим дома', 'Готуємо вдома', 'Cooking at home'],
    ids: 'extra.1.0 extra.1.1 extra.1.2 extra.1.3 extra.1.4 extra.1.5 extra.1.6 extra.1.7',
  },
  {
    category: 'work',
    level: 'A2',
    art: 'bank',
    titles: ['Работа и зарплата', 'Робота й зарплата', 'Work and pay'],
    ids: 'extra.2.0 extra.2.1 extra.2.2 extra.2.3 extra.7.0 extra.7.1 B2.04.w B2.09.w B1.04.w',
  },
  {
    category: 'services',
    level: 'A2',
    art: 'care',
    titles: ['Запись, больница и аптека', 'Запис, лікарня й аптека', 'Appointments, hospital and pharmacy'],
    ids: 'A2.01.2 A2.01.3 A2.01.4 A2.01.w A2.01.e A2.02.w A2.02.p A2.02.e A1.09.w A1.09.p',
  },
  {
    category: 'services',
    level: 'A2',
    art: 'mail',
    titles: ['Почта и доставка', 'Пошта й доставка', 'Post and delivery'],
    ids: 'extra.2.7 A2.03.w A2.03.p A2.03.e A2.04.w A2.04.p A2.04.e A2.08.w A2.08.p A2.08.e B1.08.w',
  },
  {
    category: 'talk',
    level: 'A2',
    art: 'heart',
    titles: ['В гости к друзьям', 'У гості до друзів', 'Visiting friends'],
    ids: 'A2.12.w focus.1.0 focus.1.1 focus.1.2 focus.1.3 focus.1.4 focus.1.5 focus.1.6 A2.12.p A2.12.e',
  },
  {
    category: 'work',
    level: 'A2',
    art: 'work',
    titles: ['Перенести встречу или смену', 'Перенести зустріч або зміну', 'Rescheduling a meeting or shift'],
    ids: 'B1.07.w B1.07.p B1.07.e A2.11.w A2.11.p A2.11.e',
  },
  {
    category: 'life',
    level: 'A2',
    art: 'tram',
    titles: ['Дорога по городу', 'Містом', 'Getting around town'],
    ids: 'A2.05.w A2.05.p A2.05.e B1.10.w B1.10.p B1.10.e',
  },
  {
    category: 'talk',
    level: 'B1',
    art: 'talk',
    titles: ['Как объяснить своё мнение', 'Як пояснити свою думку', 'Giving an opinion'],
    ids: 'extra.3.0 extra.3.1 extra.3.2 extra.3.3 extra.3.4 extra.3.5 extra.3.6 extra.3.7 C1.03.w B2.01.4',
  },
  {
    category: 'services',
    level: 'B1',
    art: 'mail',
    titles: ['Заявления и справки', 'Заяви й довідки', 'Forms and certificates'],
    ids: 'extra.4.0 extra.4.1 extra.4.2 extra.4.3 extra.4.4 extra.4.5 extra.4.6 extra.4.7 B1.03.w B1.03.p B1.03.e B2.01.3',
  },
  {
    category: 'life',
    level: 'B1',
    art: 'tram',
    titles: ['Если поезд отменили', 'Якщо потяг скасували', 'When a train is cancelled'],
    ids: 'extra.5.0 extra.5.1 extra.5.2 extra.5.3 extra.5.4 extra.5.5 extra.5.6 extra.5.7 B2.10.w B2.10.p B2.10.e',
  },
  {
    category: 'services',
    level: 'B1',
    art: 'care',
    titles: ['Выписка и направление', 'Виписка й направлення', 'Discharge and referrals'],
    ids: 'B1.01.1 B1.01.2 B1.01.3 B1.01.4 B1.01.w B1.01.e B1.02.w B1.02.p B1.02.e C1.06.e',
  },
  {
    category: 'life',
    level: 'B1',
    art: 'house',
    titles: ['Ремонт и соседи', 'Ремонт і сусіди', 'Repairs and neighbours'],
    ids: 'extra.2.5 A2.06.p B1.05.w B1.05.p B1.05.e B1.12.p B1.12.e B2.03.w B2.05.w',
  },
  {
    category: 'services',
    level: 'B1',
    art: 'bank',
    titles: ['Платежи и возврат покупки', 'Платежі й повернення покупки', 'Payments and returns'],
    ids: 'extra.2.4 extra.2.6 B1.04.p B1.04.e B1.06.p B1.06.e B1.08.e B2.09.p B2.09.e',
  },
  {
    category: 'work',
    level: 'B1',
    art: 'books',
    titles: ['Школа и курсы', 'Школа й курси', 'School and courses'],
    ids: 'B1.09.w B1.09.p B1.09.e B1.11.w B1.11.p B1.11.e B2.08.w C1.08.e',
  },
  {
    category: 'work',
    level: 'B1',
    art: 'work',
    titles: ['Договориться о работе', 'Домовитися про роботу', 'Work arrangements'],
    ids: 'B2.04.p B2.04.e B2.11.p B2.11.e B2.05.e C1.03.e',
  },
  {
    category: 'nuance',
    level: 'B2',
    art: 'pen',
    titles: ['Связать части аргумента', 'Поєднати частини аргументу', 'Linking arguments'],
    ids: 'extra.6.0 extra.6.1 extra.6.2 extra.6.3 extra.6.4 extra.6.5 extra.6.6 extra.6.7',
  },
  {
    category: 'work',
    level: 'B2',
    art: 'work',
    titles: ['Условия трудового договора', 'Умови трудового договору', 'Employment terms'],
    ids: 'extra.7.2 extra.7.3 extra.7.4 extra.7.5 extra.7.6 extra.7.7',
  },
  {
    category: 'nuance',
    level: 'B2',
    art: 'books',
    titles: ['Проверить доводы', 'Перевірити аргументи', 'Evaluating evidence'],
    ids: 'extra.8.0 extra.8.1 extra.8.2 extra.8.3 extra.8.4 extra.8.5 extra.8.6 extra.8.7 C1.04.w C1.10.p',
  },
  {
    category: 'services',
    level: 'B2',
    art: 'mail',
    titles: [
      'Письма, требования и возмещение',
      'Листи, вимоги й відшкодування',
      'Notices, requirements and reimbursement',
    ],
    ids: 'B2.01.1 B2.01.2 B2.01.e B1.08.p B2.02.w B2.02.p B2.02.e B2.03.p B2.03.e C1.07.p C1.07.e',
  },
  {
    category: 'work',
    level: 'B2',
    art: 'deal',
    titles: [
      'Проекты, учёба и договоры',
      'Проєкти, навчання й договори',
      'Projects, studies and contracts',
    ],
    ids: 'B2.05.p B2.06.w B2.06.p B2.06.e B2.08.p B2.08.e B2.11.w B2.12.w B2.12.p B2.12.e',
  },
  {
    category: 'talk',
    level: 'B2',
    art: 'talk',
    titles: ['Возразить и уступить', 'Заперечити й поступитися', 'Objections and compromises'],
    ids: 'B2.07.w B2.07.p B2.07.e C1.01.1 C1.01.2 C1.01.3 C1.01.w C1.01.p C1.01.e C1.05.w C1.12.w C1.12.p C1.12.e',
  },
  {
    category: 'talk',
    level: 'B2',
    art: 'heart',
    titles: ['Поддержка и недопонимание', 'Підтримка й непорозуміння', 'Support and misunderstandings'],
    ids: 'C2.01.1 C2.01.2 C2.01.e C2.06.w C2.06.p C2.06.e C2.07.e C2.10.e C2.12.e',
  },
  {
    category: 'nuance',
    level: 'B2',
    art: 'pen',
    titles: ['Намёк и контекст', 'Натяк і контекст', 'Hints and context'],
    ids: 'C2.02.w C2.02.p C2.02.e C2.04.p C2.04.e C2.05.p C2.05.e C2.08.e C2.11.p C2.11.e C2.12.w C2.12.p',
  },
  {
    category: 'services',
    level: 'C1',
    art: 'mail',
    titles: ['Официальная переписка', 'Офіційне листування', 'Formal correspondence'],
    ids: 'C1.02.w C1.02.p C1.02.e C1.05.p C1.05.e C1.07.w C1.08.w C1.08.p C1.09.w C1.09.p C1.09.e C1.11.w C1.11.p C1.11.e',
  },
  {
    category: 'nuance',
    level: 'C1',
    art: 'books',
    titles: ['Формулировки и трактовки', 'Формулювання й тлумачення', 'Wording and interpretation'],
    ids: 'C1.04.p C1.04.e C1.06.w C1.06.p C1.10.w C1.10.e C2.05.w C2.08.w C2.08.p',
  },
  {
    category: 'nuance',
    level: 'C1',
    art: 'deal',
    titles: ['Дипломатия и идиомы', 'Дипломатія й ідіоми', 'Tact and idioms'],
    ids: 'C1.01.4 C1.03.p C2.01.3 C2.01.4 C2.03.w C2.03.p C2.03.e C2.04.w C2.07.w C2.07.p C2.09.w C2.09.p C2.09.e C2.10.w C2.10.p C2.11.w',
  },
  {
    category: 'work', level: 'A2', art: 'books',
    titles: ['День в садике', 'День у садочку', 'A day at preschool'],
    ids: 'A2.09.w A2.09.p A2.09.e focus.2.0 focus.2.1 focus.2.2 focus.2.3 focus.2.4 focus.2.5',
  },
  {
    category: 'life', level: 'A2', art: 'house',
    titles: ['Что сломалось дома', 'Що зламалося вдома', 'Problems at home'],
    ids: 'A2.06.w A2.06.e B1.12.w focus.3.0 focus.3.1 focus.3.2 focus.3.3 focus.3.4 focus.3.5',
  },
  ...additions.map(({rows, key, ...group}) => ({
    ...group, ids: rows.map((_, i) => 'topic.' + key + '.' + i).join(' '),
  })),
];
export const normalize = (text) => text.normalize('NFC').trim().replace(/\s+/gu, ' ').toLowerCase();
const sense = (item) =>
  JSON.stringify([
    normalize(item.target_cs)
      .replace(/[.?!…]+$/u, '')
      .trim(),
    normalize(item.translation),
  ]);

const localWords = [
  ...additions.map(({key, rows}) => ['topic.' + key, rows]),
  ...focusWords.map((rows, i) => ['focus.' + i, rows]),
  ...beginnerWords.map((rows, i) => ['starter.' + i, rows]),
  ...extraWords.map((rows, i) => ['extra.' + i, rows]),
];
const languages = { ru: 0, uk: 1, en: 2 };
export function localTranslation(text, lang, reverse) {
  const index = languages[lang] + 1;
  const query = normalize(text);
  const matches = new Set(
    localWords.flatMap(([, rows]) =>
      rows
        .filter((row) => normalize(row[reverse ? index : 0]) === query)
        .map((row) => row[reverse ? 0 : index])
    )
  );
  return matches.size === 1 ? [...matches][0] : null;
}
export function collectSets(topics, lang) {
  const entries = new Map(topics.flatMap((t) => t.entries.map((e) => [e.id, e])));
  const index = languages[lang] ?? 0;
  for (const [prefix, rows] of localWords)
    rows.forEach((row, i) => {
      const id = prefix + '.' + i;
      entries.set(id, {
        id,
        target_cs: row[0],
        translation: row[index + 1],
        translations: row.slice(1, 4),
        language: lang,
        example_cs: row[4],
      });
    });
  return sets
    .map(({ category, level, art, titles, ids }) => {
      const items = ids
        .split(' ')
        .map((id) => entries.get(id))
        .filter(Boolean);
      return {
        category,
        level,
        art,
        title: titles[index],
        description: items
          .slice(0, 2)
          .map((e) => e.target_cs)
          .join(' · '),
        entries: items,
      };
    })
    .filter((set) => set.entries.length);
}
export function lookup(cards) {
  const ids = new Map(),
    meanings = new Map();
  for (const card of cards) {
    if (card.entry_id) ids.set(card.entry_id, card);
    meanings.set(sense(card), card);
  }
  return (entry) =>
    ids.get(entry.id) ||
    meanings.get(sense(entry)) ||
    entry.translations?.map((translation) => meanings.get(sense({ ...entry, translation }))).find(Boolean);
}
export function batches(entries) {
  const groups = [];
  for (let i = 0; i < entries.length; i += 20) groups.push(entries.slice(i, i + 20).map((e) => e.id));
  return groups;
}
export function searchText(value) {
  return normalize(value).normalize('NFD').replace(/\p{M}/gu, '');
}

export const levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

export function suggestedSets(groups, cards, level, limit = 3) {
  const find = lookup(cards);
  const interest = new Map();
  const candidates = [];
  for (const group of groups) {
    const saved = group.entries.filter(find).length;
    if (saved) interest.set(group.category, (interest.get(group.category) || 0) + saved);
    if (saved === group.entries.length) continue;
    const distance = Math.abs(levels.indexOf(group.level) - levels.indexOf(level));
    if (distance > 1) continue;
    candidates.push({group, saved, distance});
  }
  // Prefer unfinished sets, then familiar subjects. Vary subjects for a fresh start.
  const result = [];
  const seen = new Set();
  const score = ({group, saved, distance}) =>
    (saved ? 100 : 0) - 200 * distance + Math.min(20, interest.get(group.category) || 0)
    + saved / group.entries.length - (seen.has(group.category) ? 25 : 0);
  while (result.length < limit && candidates.length) {
    candidates.sort((a, b) => score(b) - score(a));
    const {group, saved} = candidates.shift();
    result.push({group, reason: saved ? 'continue' : interest.has(group.category) ? 'related' : 'level'});
    seen.add(group.category);
  }
  return result;
}

export function matchesSet(group, query) {
  const term = searchText(query);
  return !term || searchText(group.title).includes(term) ||
    group.entries.some(e => searchText(e.target_cs).includes(term) || searchText(e.translation).includes(term));
}
