import { useContext, useEffect, useRef, useState, type FormEvent } from 'react'

import { DataContext } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import { KernelError } from '../kernel/client'
import type { TreeProject } from './project-tree'
import './day-meta-dialog.css'

export type DayField = 'name' | 'date' | 'crew'

const CROWD = 120
const MAX_CREW = 200

interface DayMetaDialogProps {
  project: TreeProject
  initialFocus: DayField
  returnFocus: HTMLElement | null
  onClose: () => void
}

export function DayMetaDialog({ project, initialFocus, returnFocus, onClose }: DayMetaDialogProps) {
  const t = useT()
  const store = useContext(DataContext)
  const dialog = useRef<HTMLDialogElement>(null)
  const nameInput = useRef<HTMLInputElement>(null)
  const dateInput = useRef<HTMLInputElement>(null)
  const crewInput = useRef<HTMLInputElement>(null)
  const crew = initialFocus === 'crew'
  const submitting = useRef(false)
  const [title, setTitle] = useState(project.title)
  const [date, setDate] = useState(project.date)
  const [count, setCount] = useState(String(CROWD))
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    dialog.current?.showModal()
    const input = { name: nameInput, date: dateInput, crew: crewInput }[initialFocus]
    input.current?.focus()
    return () => returnFocus?.focus()
  }, [initialFocus, returnFocus])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (submitting.current) {
      return
    }
    const name = title.trim()
    if (crew ? !Number.isInteger(Number(count)) : !name || !date) {
      return
    }
    if (!crew && name === project.title && date === project.date) {
      onClose()
      return
    }
    submitting.current = true
    setPending(true)
    setError(null)
    try {
      await store.transport.command(crew
        ? { name: 'data-beeline.resize-crew', day_id: project.id, args: { count: Number(count) } }
        : {
            name: 'data-beeline.update-day',
            day_id: project.id,
            args: { ...(name !== project.title && { title: name }), ...(date !== project.date && { date }) },
          })
      store.invalidate()
      onClose()
    } catch (failure) {
      setError(failure instanceof KernelError && failure.reasons[0] ? t(failure.reasons[0]) : t('ui.tree.project.update-failed'))
      setPending(false)
    } finally {
      submitting.current = false
    }
  }

  return (
    <dialog ref={dialog} className="tr-dialog tr-day-meta-dialog" aria-labelledby="tr-day-meta-title" onCancel={(event) => { if (submitting.current) event.preventDefault(); else onClose() }} onClose={onClose}>
      <form className="tr-dialog-body" aria-busy={pending} onSubmit={(event) => { void submit(event) }}>
        <h2 id="tr-day-meta-title">{t(crew ? 'ui.tree.project.crew-title' : 'ui.tree.project.edit')}</h2>
        {crew ? (
          <label>
            {t('ui.tree.project.crew-count')}
            <input ref={crewInput} className="tr-search" name="crewCount" autoComplete="off" type="number" inputMode="numeric" min={1} max={MAX_CREW} step={1} required value={count} onFocus={(event) => event.currentTarget.select()} onChange={(event) => setCount(event.target.value)} />
          </label>
        ) : <>
        <label>
          {t('ui.tree.project.name')}
          <input ref={nameInput} className="tr-search" name="dayTitle" autoComplete="off" autoFocus={initialFocus === 'name'} required maxLength={120} value={title} onFocus={(event) => initialFocus === 'name' && event.currentTarget.select()} onChange={(event) => setTitle(event.target.value)} />
        </label>
        <label>
          {t('ui.tree.project.date')}
          <input ref={dateInput} className="tr-search" name="dayDate" autoComplete="off" type="date" autoFocus={initialFocus === 'date'} required value={date} onChange={(event) => setDate(event.target.value)} />
        </label>
        </>}
        {error && <p role="alert">{error}</p>}
        <div className="tr-action-buttons">
          <button type="button" disabled={pending} onClick={onClose}>{t('ui.common.cancel')}</button>
          <button type="submit" className="primary" disabled={pending || (crew ? count === '' : title.trim() === '' || date === '')}>{t('ui.common.save')}</button>
        </div>
      </form>
    </dialog>
  )
}
