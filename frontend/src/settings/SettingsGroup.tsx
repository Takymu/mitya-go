import { useState, type ReactNode } from 'react'

interface SettingsGroupProps {
  id: string
  title: string
  query: string
  children: ReactNode
  hidden?: boolean
  initiallyClosed?: boolean
}

export function SettingsGroup({ id, title, query, children, hidden = false, initiallyClosed = false }: SettingsGroupProps) {
  const [closed, setClosed] = useState(initiallyClosed)
  const [searched, setSearched] = useState({ query: '', closed: false })
  const collapsed = query === '' ? closed : searched.query === query && searched.closed

  return (
    <section className="st-group st-accordion" aria-labelledby={id} hidden={hidden}>
      <h3>
        <button
          type="button"
          id={id}
          className="st-group-trigger"
          aria-expanded={!collapsed}
          aria-controls={`${id}-panel`}
          onClick={() => query === '' ? setClosed(!collapsed) : setSearched({ query, closed: !collapsed })}
        >
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d={collapsed ? 'm6 4 4 4-4 4' : 'm4 6 4 4 4-4'} /></svg>
          {title}
        </button>
      </h3>
      <div id={`${id}-panel`} className="st-group-content" hidden={collapsed}>{children}</div>
    </section>
  )
}
