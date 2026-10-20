import { useMemo } from 'react'

import { useLang, useT } from '../i18n/I18nProvider'
import { createTranslator, type Dictionaries, type Translator } from '../i18n/i18n'

const dictionary: Dictionaries = {
  ru: {
    'ui.analysis.badge.a': 'А',
    'ui.analysis.badge.b': 'Б',
    'ui.analysis.role.before': 'было',
    'ui.analysis.role.after': 'стало',
    'ui.analysis.view.label': 'Вид',
    'ui.analysis.view.flow': 'Потоки заявок',
    'ui.analysis.filter.label': 'Фильтр',
    'ui.analysis.metric.better': 'Лучше',
    'ui.analysis.metric.worse': 'Хуже',
    'ui.compare.flow.subtitle': 'Из А в Б',
    'ui.compare.diff.before': 'А - было: {title}',
    'ui.compare.diff.after': 'Б - стало: {title}',
    'ui.analysis.schedule.title': 'По инженерам: из А в Б',
    'ui.analysis.changes.all': 'Все инженеры',
    'ui.analysis.changes.close': 'Закрыть изменения по инженерам',
    'ui.analysis.changes.empty': 'Изменений по инженерам нет',
    'ui.analysis.changes.unplaced': 'Без исполнителя',
    'ui.analysis.changes.added': 'Новая заявка',
    'ui.analysis.changes.removed': 'Удалена из плана',
    'ui.analysis.changes.minutes': '{value} мин',
    'ui.analysis.changes.km': '{value} км',
    'ui.analysis.changes.position': 'позиция {before} → {after}',
    'ui.analysis.changes.order.lost': 'передана: {name}',
    'ui.analysis.changes.order.unplaced': 'снята с маршрута, без исполнителя',
    'ui.analysis.changes.order.removed': 'удалена из плана',
    'ui.analysis.changes.order.gained': 'получена от: {name}',
    'ui.analysis.changes.order.from-unplaced': 'была без исполнителя',
    'ui.analysis.changes.order.new': 'новая заявка',
    'ui.analysis.changes.order.shifted': 'сдвинута {before} → {after}',
    'ui.analysis.changes.sum.lost': 'передал {count}: {name}',
    'ui.analysis.changes.sum.unplaced': 'снято {count}',
    'ui.analysis.changes.sum.removed': 'удалено {count}',
    'ui.analysis.changes.sum.gained': 'получил {count} от: {name}',
    'ui.analysis.changes.sum.from-unplaced': 'из неназначенных {count}',
    'ui.analysis.changes.sum.new': 'новых {count}',
    'ui.analysis.changes.sum.shifted': 'сдвинуто {count}',
  },
  en: {
    'ui.analysis.badge.a': 'A',
    'ui.analysis.badge.b': 'B',
    'ui.analysis.role.before': 'before',
    'ui.analysis.role.after': 'after',
    'ui.analysis.view.label': 'View',
    'ui.analysis.view.flow': 'Order flows',
    'ui.analysis.filter.label': 'Filter',
    'ui.analysis.metric.better': 'Better',
    'ui.analysis.metric.worse': 'Worse',
    'ui.compare.flow.subtitle': 'From A to B',
    'ui.compare.diff.before': 'A - before: {title}',
    'ui.compare.diff.after': 'B - after: {title}',
    'ui.analysis.schedule.title': 'By engineer: from A to B',
    'ui.analysis.changes.all': 'All engineers',
    'ui.analysis.changes.close': 'Close engineer changes',
    'ui.analysis.changes.empty': 'No engineer changes',
    'ui.analysis.changes.unplaced': 'Unassigned',
    'ui.analysis.changes.added': 'New order',
    'ui.analysis.changes.removed': 'Removed from plan',
    'ui.analysis.changes.minutes': '{value} min',
    'ui.analysis.changes.km': '{value} km',
    'ui.analysis.changes.position': 'position {before} → {after}',
    'ui.analysis.changes.order.lost': 'handed to: {name}',
    'ui.analysis.changes.order.unplaced': 'taken off the route, unassigned',
    'ui.analysis.changes.order.removed': 'removed from plan',
    'ui.analysis.changes.order.gained': 'received from: {name}',
    'ui.analysis.changes.order.from-unplaced': 'was unassigned',
    'ui.analysis.changes.order.new': 'new order',
    'ui.analysis.changes.order.shifted': 'moved {before} → {after}',
    'ui.analysis.changes.sum.lost': 'handed {count} to: {name}',
    'ui.analysis.changes.sum.unplaced': 'taken off {count}',
    'ui.analysis.changes.sum.removed': 'removed {count}',
    'ui.analysis.changes.sum.gained': 'received {count} from: {name}',
    'ui.analysis.changes.sum.from-unplaced': 'from unassigned {count}',
    'ui.analysis.changes.sum.new': 'new {count}',
    'ui.analysis.changes.sum.shifted': 'moved {count}',
  },
}

export function useAnalysisT(): Translator {
  const base = useT()
  const lang = useLang()
  return useMemo(() => {
    const local = createTranslator(lang, dictionary)
    return (message, params) => {
      const key = typeof message === 'string' ? message : message.key
      return Object.hasOwn(dictionary[lang], key) ? local(message, params) : base(message, params)
    }
  }, [base, lang])
}
