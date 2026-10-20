import './Toasts.css'

interface ToastsProps {
  error: string | null
  notice: string | null
  canRetry: boolean
  onRetry: () => void
  onCloseError: () => void
  onCloseNotice: () => void
}

export function Toasts({ error, notice, canRetry, onRetry, onCloseError, onCloseNotice }: ToastsProps) {
  return (
    <>
      {error && (
        <div className="toast error" role="alert">
          <span>{error}</span>
          {canRetry && (
            <button type="button" className="ghost small" onClick={onRetry}>
              Повторить
            </button>
          )}
          <button type="button" className="icon" onClick={onCloseError} aria-label="Скрыть">
            ×
          </button>
        </div>
      )}
      {notice && !error && (
        <div className="toast" role="status">
          <span>{notice}</span>
          <button type="button" className="icon" onClick={onCloseNotice} aria-label="Скрыть">×</button>
        </div>
      )}
    </>
  )
}
