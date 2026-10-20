import { useT } from '../i18n/I18nProvider'

export function RouteLoading({ completed, total }: { completed: number; total: number }) {
  const t = useT()
  if (!total || completed >= total) {
    return null
  }
  const label = t('ui.map.routes.loading', { completed, total })
  return (
    <div className="mp-route-loading" role="status">
      <span>{label}</span>
      <progress aria-label={label} max={total} value={completed} />
    </div>
  )
}
