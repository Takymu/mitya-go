import type { MouseEvent } from 'react'

import type { Translator } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import type { PluginStatus } from '../kernel/types'

export function PluginsPage({ statuses }: { statuses: PluginStatus[] }) {
  const t = useT()
  const titles = new Map(statuses.map((status) => [status.manifest.id, pluginTitle(t, status.manifest.id)]))
  if (statuses.length === 0) {
    return <p className="st-empty">{t('ui.settings.plugins.empty')}</p>
  }

  return (
    <ul className="st-plugins">
      {statuses.map((status) => (
        <PluginRow key={status.manifest.id} status={status} titles={titles} />
      ))}
    </ul>
  )
}

export function pluginTitle(t: Translator, id: string): string {
  return translatedOr(t, `${id}.title`, id)
}

export function translatedOr(t: Translator, key: string, fallback: string): string {
  const text = t(key)
  return text === key ? fallback : text
}

function PluginRow({ status, titles }: { status: PluginStatus; titles: Map<string, string> }) {
  const t = useT()
  const { manifest } = status
  const description = translatedOr(t, `${manifest.id}.description`, '')
  const links = Object.entries(status.providers)

  return (
    <li id={`pl-${manifest.id}`} tabIndex={-1} className={status.enabled ? 'st-plugin' : 'st-plugin is-off'}>
      <div className="st-plugin-head">
        <span className="st-plugin-title">{titles.get(manifest.id)}</span>
        <span className={status.enabled ? 'st-state on' : 'st-state'}>{t(status.enabled ? 'ui.settings.plugins.on' : 'ui.settings.plugins.off')}</span>
      </div>
      {description !== '' && <p className="st-plugin-text">{description}</p>}
      {status.reasons.length > 0 && (
        <ul className="st-reasons">
          {status.reasons.map((reason, index) => (
            <li key={index}>{t(reason)}</li>
          ))}
        </ul>
      )}
      {links.length > 0 && (
        <dl className="st-links">
          <dt>{t('ui.settings.plugins.requires')}</dt>
          {links.map(([capability, provider]) => (
            <dd key={capability}>
              {capability} →{' '}
              <a href={`#pl-${provider}`} onClick={(event) => showRow(event, provider)}>
                {titles.get(provider) ?? provider}
              </a>
            </dd>
          ))}
        </dl>
      )}
      <span className="st-version">{t('ui.settings.plugins.version', { version: manifest.version, contract: manifest.contract })}</span>
    </li>
  )
}

function showRow(event: MouseEvent, id: string) {
  event.preventDefault()
  const row = document.getElementById(`pl-${id}`)
  row?.scrollIntoView({ block: 'nearest' })
  row?.focus()
}
