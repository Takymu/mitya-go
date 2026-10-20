import { useEffect, useRef, useState, type ReactNode } from 'react'

import { useCommand } from '../commands/registry'
import { LANGS, setLang } from '../i18n/i18n'
import { useLang, useT } from '../i18n/I18nProvider'
import type { KernelState } from '../kernel/useKernel'
import { useEditor } from '../shell/editor-context'
import { CORNERS, THEMES, useCorners, useTheme } from '../theme/theme'
import { PluginsPage } from './PluginsPage'
import './settings.css'

export type SettingsSection = 'general' | 'plugins'

export function settingsSections(kernel: KernelState): SettingsSection[] {
  return kernel === 'on' ? ['general', 'plugins'] : ['general']
}

export function SettingsDialog() {
  const { dialogs, kernel } = useEditor()
  const t = useT()
  const lang = useLang()
  const [theme, setTheme] = useTheme()
  const corners = useCorners()
  const open = dialogs.open?.name === 'settings'

  useCommand({ id: 'settings.open', title: t('ui.settings.command.settings'), run: () => dialogs.openDialog('settings') })
  useCommand({
    id: 'settings.plugins',
    title: t('ui.settings.command.plugins'),
    enabled: kernel.state === 'on',
    run: () => dialogs.openDialog('settings', 'plugins'),
  })
  useCommand({ id: 'settings.lang', title: t('ui.settings.command.lang'), run: () => setLang(lang === 'ru' ? 'en' : 'ru') })
  useCommand({ id: 'settings.theme', title: t('ui.settings.command.theme'), run: () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark') })
  if (!open) {
    return null
  }

  return (
    <Modal title={t('ui.settings.title')} onClose={dialogs.close} className="st-settings">
      <SettingsBody first={dialogs.open?.arg === 'plugins' ? 'plugins' : 'general'} theme={[theme, setTheme]} corners={corners} />
    </Modal>
  )
}

interface SettingsBodyProps {
  first: SettingsSection
  theme: ReturnType<typeof useTheme>
  corners: ReturnType<typeof useCorners>
}

function SettingsBody({ first, theme, corners }: SettingsBodyProps) {
  const { kernel } = useEditor()
  const t = useT()
  const lang = useLang()
  const sections = settingsSections(kernel.state)
  const [picked, setPicked] = useState(first)
  const section = sections.includes(picked) ? picked : 'general'

  return (
    <div className="st-layout">
      <nav className="st-nav" aria-label={t('ui.settings.sections')}>
        {sections.map((name) => (
          <button key={name} type="button" aria-current={name === section ? 'page' : undefined} onClick={() => setPicked(name)}>
            {t(`ui.settings.section.${name}`)}
          </button>
        ))}
      </nav>
      <div className="st-page">
        {section === 'general' && (
          <>
            <Choices name="lang" options={LANGS} value={lang} onPick={setLang} />
            <Choices name="theme" options={THEMES} value={theme[0]} onPick={theme[1]} />
            <Choices name="corners" options={CORNERS} value={corners[0]} onPick={corners[1]} />
          </>
        )}
        {section === 'plugins' && <PluginsPage statuses={kernel.plugins} />}
      </div>
    </div>
  )
}

interface ChoicesProps<T extends string> {
  name: string
  options: readonly T[]
  value: T
  onPick: (value: T) => void
}

function Choices<T extends string>({ name, options, value, onPick }: ChoicesProps<T>) {
  const t = useT()

  return (
    <fieldset className="st-choices">
      <legend>{t(`ui.settings.${name}`)}</legend>
      <div className="st-segments">
        {options.map((option) => (
          <label key={option}>
            <input type="radio" name={`st-${name}`} checked={option === value} onChange={() => onPick(option)} />
            <span>{t(`ui.settings.${name}.${option}`)}</span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

interface ModalProps {
  title: string
  className: string
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
}

export function Modal({ title, className, onClose, children, footer }: ModalProps) {
  const t = useT()
  const box = useRef<HTMLDialogElement>(null)
  const [opener] = useState(openerOf)

  useEffect(() => {
    const dialog = box.current
    dialog?.showModal()
    return () => {
      dialog?.close()
      opener?.focus()
    }
  }, [opener])

  return (
    <dialog
      ref={box}
      className={`st-dialog ${className}`}
      aria-label={title}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.stopPropagation()
        }
      }}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      <header className="st-head">
        <h2>{title}</h2>
        <button type="button" className="icon" aria-label={t('ui.common.close')} onClick={onClose}>
          ×
        </button>
      </header>
      <div className="st-body">{children}</div>
      {footer && <footer className="st-foot">{footer}</footer>}
    </dialog>
  )
}

function openerOf(): HTMLElement | null {
  const active = document.activeElement
  if (!(active instanceof HTMLElement)) {
    return null
  }
  if (active.closest('[role="menu"]') === null) {
    return active
  }

  return document.querySelector<HTMLElement>('[aria-haspopup="menu"][aria-expanded="true"]') ?? active
}
