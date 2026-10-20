import { useMemo, useState } from 'react'

import { useT } from '../../i18n/I18nProvider'
import type { Engineer } from '../../types'
import { diffLinks, UNPLACED, type EngineerSelection, type FlowModel } from './flow'

const PAGE_SIZE = 25

interface EngineerDiffProps {
  model: FlowModel
  engineers: Engineer[]
  pair: EngineerSelection
  showAll: boolean
  beforeLabel: string
  afterLabel: string
  onPair: (pair: EngineerSelection) => void
}

export function EngineerDiff({ model, engineers, pair, showAll, beforeLabel, afterLabel, onPair }: EngineerDiffProps) {
  const t = useT()
  const [page, setPage] = useState(0)
  const links = useMemo(() => diffLinks(model, showAll, pair), [model, showAll, pair])
  const names = useMemo(() => new Map(engineers.map((engineer) => [engineer.id, engineer.name])), [engineers])
  const nodes = useMemo(() => new Map(model.nodes.map((node) => [node.id, node])), [model])
  const pages = Math.max(1, Math.ceil(links.length / PAGE_SIZE))
  const shownPage = Math.min(page, pages - 1)
  const visible = links.slice(shownPage * PAGE_SIZE, (shownPage + 1) * PAGE_SIZE)
  const name = (id: string) => id === UNPLACED ? t('ui.compare.flow.unplaced') : names.get(id) ?? id
  const pick = (next: EngineerSelection) => {
    setPage(0)
    onPair(next)
  }
  const engineer = (id: string, side: 'source' | 'target') => {
    const before = side === 'source'
    const node = nodes.get(id)
    const selected = (before ? pair.from : pair.to) === id
    const count = (before ? node?.before : node?.after) ?? 0
    const work = (before ? node?.beforeWork : node?.afterWork) ?? 0
    return (
      <button
        type="button"
        className={`cf-diff-engineer ${side}${selected ? ' on' : ''}`}
        data-side={side}
        data-engineer={id}
        title={name(id)}
        aria-pressed={selected}
        onClick={() => pick(before ? { from: selected ? null : id, to: pair.to } : { from: pair.from, to: selected ? null : id })}
      >
        <span className="cf-diff-name">{name(id)}</span>
        <span className="cf-diff-facts">{t('ui.compare.diff.engineerFacts', { count, minutes: work })}</span>
      </button>
    )
  }

  return (
    <section className="cf-diff" aria-label={t('ui.compare.flow.label')}>
      <div className="cf-diff-head">
        <h3>{t('ui.compare.diff.before', { title: beforeLabel })}</h3>
        <span>{t('ui.compare.flow.subtitle')}</span>
        <h3>{t('ui.compare.diff.after', { title: afterLabel })}</h3>
      </div>
      {visible.length === 0 ? <p className="cf-empty">{t('ui.compare.diff.empty')}</p> : (
        <ul className="cf-diff-rows">
          {visible.map((link) => {
            const moved = link.from !== link.to
            return (
              <li key={`${link.from}>${link.to}`} className={`cf-diff-row ${moved ? 'moved' : link.changed ? 'shifted' : 'kept'}`}>
                <div className="cf-diff-side">
                  <span className="cf-diff-sign" aria-hidden>{moved ? '-' : link.changed ? '~' : '='}</span>
                  {engineer(link.from, 'source')}
                </div>
                <button type="button" className="cf-diff-link" aria-pressed={pair.from === link.from && pair.to === link.to} onClick={() => pick({ from: link.from, to: link.to })}>
                  <span className="sr-only">{t('ui.compare.flow.band', { from: name(link.from), to: name(link.to), count: link.orders.length })}</span>
                  <span aria-hidden>{t('ui.compare.diff.orders', { count: link.orders.length })}</span>
                  <span>{t('ui.compare.diff.minutes', { before: link.beforeMin, after: link.afterMin })}</span>
                  <span className="sr-only">{t(moved ? 'ui.compare.diff.moved' : link.changed ? 'ui.compare.diff.changed' : 'ui.compare.diff.kept')}</span>
                </button>
                <div className="cf-diff-side">
                  <span className="cf-diff-sign" aria-hidden>{moved ? '+' : link.changed ? '~' : '='}</span>
                  {engineer(link.to, 'target')}
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {pages > 1 && (
        <nav className="cf-diff-pages" aria-label={t('ui.compare.diff.pages')}>
          <button type="button" disabled={shownPage === 0} onClick={() => setPage(shownPage - 1)}>{t('ui.compare.diff.previous')}</button>
          <span role="status">{t('ui.compare.diff.page', { current: shownPage + 1, total: pages, count: links.length })}</span>
          <button type="button" disabled={shownPage + 1 === pages} onClick={() => setPage(shownPage + 1)}>{t('ui.compare.diff.next')}</button>
        </nav>
      )}
    </section>
  )
}
