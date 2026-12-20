import { useState, type FormEvent } from 'react'
import { FileSpreadsheet, Zap, MapPin, X, Upload } from 'lucide-react'
import { type Worker, type Shift, type Send, api } from './data'

type Props = {
  s: Shift
  mode: string
  worker?: Worker
  close: () => void
  send: Send
  busy: boolean
  load: (form: FormData) => Promise<boolean>
}

function Input({
  title,
  id,
  defaultValue = '',
  type = 'text',
  list,
  required = true,
}: {
  title: string
  id: string
  defaultValue?: string | number
  type?: string
  list?: string
  required?: boolean
}) {
  return (
    <label className="field">
      {title}
      <input
        name={id}
        type={type}
        step={type === 'number' ? 'any' : undefined}
        list={list}
        defaultValue={defaultValue}
        required={required}
      />
    </label>
  )
}

function Import({ s }: { s: Shift }) {
  return (
    <>
      <p className="intro">
        Загрузите Excel или CSV за один день. Чтобы оставить текущий состав, приложите только заявки.
      </p>
      {['masters', 'orders'].map((key, i) => (
        <div className="file" key={key}>
          <div className="spread">
            <FileSpreadsheet />
            <b>{i ? 'Заявки' : 'Мастера'}</b>
            <span className="right muted">Образец</span>
            <a download href={api + '/sample/' + key + '.xlsx'}>
              Excel
            </a>
            <a download href={api + '/sample/' + key + '.csv'}>
              CSV
            </a>
          </div>
          <input
            type="file"
            aria-label={i ? 'Заявки' : 'Мастера'}
            accept=".csv,.xlsx"
            required={!!i}
            name={key}
          />
        </div>
      ))}
      <Input title="Дата смены" id="day" type="date" defaultValue={s.day} />
      <label className="check">
        <input name="simulation" type="checkbox" defaultChecked />
        Тестовый день с 09:00 · без отправки в Telegram
      </label>
      <p className="muted">Откроется новая смена. Предыдущая останется в локальной базе.</p>
    </>
  )
}

function NewJob({ s }: { s: Shift }) {
  const [addr, setAddress] = useState('')
  const [lat, a] = useState('')
  const [lon, b] = useState('')
  const [quick, setQuick] = useState(false)
  const book = [...s.jobs, ...s.workers, { address: 'ул. Сибирская, 40', lat: 55.03584, lon: 82.908392 }]
  function lookup(value: string) {
    setAddress(value)
    const p = book.find((p) => p.address === value)
    a(p ? String(p.lat) : '')
    b(p ? String(p.lon) : '')
  }
  const id = String(Math.max(1000, ...s.jobs.map((j) => Number(j.id) || 0)) + 1)
  return (
    <>
      {s.demo && (
        <button
          type="button"
          className="hint"
          onClick={() => {
            setQuick(true)
            lookup('ул. Сибирская, 40')
          }}
        >
          <Zap />
          Заполнить пример срочного вызова
        </button>
      )}
      <div key={String(quick)} className="grid">
        <Input title="Номер" id="id" defaultValue={id} />
        <Input title="Что случилось" id="title" defaultValue={quick ? 'Прорвало трубу' : ''} />
        <label className="field wide">
          Адрес в Новосибирске
          <input
            name="address"
            list="addresses"
            value={addr}
            onChange={(e) => lookup(e.target.value)}
            required
            placeholder="Выберите адрес из списка или укажите координаты"
          />
        </label>
        <datalist id="addresses">
          {book.map((p, i) => (
            <option key={i} value={p.address} />
          ))}
        </datalist>
        <label className="field">
          Широта
          <input
            name="lat"
            value={lat}
            required
            type="number"
            step="any"
            onChange={(e) => a(e.target.value)}
          />
        </label>
        <label className="field">
          Долгота
          <input
            name="lon"
            value={lon}
            required
            type="number"
            step="any"
            onChange={(e) => b(e.target.value)}
          />
        </label>
        <Input title="Навык" id="skill" list="skills" defaultValue={quick ? 'Сантехника' : ''} />
        <Input
          title="Допуск, если нужен"
          id="permit"
          list="permits"
          required={false}
          defaultValue={quick ? 'Вода' : ''}
        />
        <datalist id="skills">
          {[...new Set(s.workers.flatMap((w) => w.skills))].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </datalist>
        <datalist id="permits">
          {[...new Set(s.workers.flatMap((w) => Object.keys(w.permits)))].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </datalist>
        <Input title="С" id="start" type="time" defaultValue="09:00" />
        <Input title="Закончить до" id="end" type="time" defaultValue={quick ? '10:15' : '18:00'} />
        <Input title="Длительность, мин" id="duration" type="number" defaultValue={quick ? 30 : 45} />
        <label className="check">
          <input name="urgent" type="checkbox" defaultChecked={quick} />
          Срочная заявка
        </label>
        <Input
          title="Заметка для мастера"
          id="note"
          required={false}
          defaultValue={quick ? 'Перекрыть воду в подвале.' : s.jobs.find((j) => j.address === addr)?.note}
        />
      </div>
    </>
  )
}

function Edit({ worker: w, s }: { worker?: Worker; s: Shift }) {
  const stages = w?.permits ?? {}
  return (
    <div className="grid">
      <input type="hidden" name="id" value={w?.id || 'user-' + (s.workers.length + 1)} />
      <Input title="Имя и фамилия" id="name" defaultValue={w?.name} />
      <Input title="Район" id="district" defaultValue={w?.district} />
      <label className="field wide">
        Способ передвижения
        <select name="mode" defaultValue={w?.mode ?? 'car'}>
          <option value="car">На автомобиле</option>
          <option value="foot">Пешком</option>
          <option value="bike">На велосипеде</option>
        </select>
      </label>
      <Input title="Навыки через запятую" id="skills" defaultValue={w?.skills.join(', ')} />
      <Input title="Лимит заявок" id="limit" type="number" defaultValue={w?.limit || 6} />
      <label className="field wide">
        Допуски и сроки через запятую
        <input
          name="permits"
          placeholder="Вода=2028-12-31, Тепло=2029-01-01"
          defaultValue={Object.entries(stages)
            .map(([k, v]) => k + '=' + v)
            .join(', ')}
        />
      </label>
      <Input title="Начало смены" id="start" type="time" defaultValue={w?.start || '09:00'} />
      <Input title="Конец смены" id="end" type="time" defaultValue={w?.end || '18:00'} />
      <label className="field wide">
        Домашний адрес
        <input name="address" defaultValue={w?.address} required />
      </label>
      <Input title="Широта" id="lat" type="number" defaultValue={w?.lat} />
      <Input title="Долгота" id="lon" type="number" defaultValue={w?.lon} />
    </div>
  )
}

export function Forms({ s, mode, worker, send, close, load, busy }: Props) {
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    if (mode === 'import') {
      f.set('simulation', String(f.has('simulation')))
      if (!(f.get('masters') as File)?.size) f.delete('masters')
      if (await load(f)) close()
      return
    }
    const data: Record<string, unknown> = Object.fromEntries(f.entries())
    if (mode === 'worker') {
      data.skills = String(data.skills)
        .split(',')
        .map((p) => p.trim())
      data.permits = Object.fromEntries(
        String(data.permits)
          .split(',')
          .filter(Boolean)
          .map((pair) =>
            pair
              .trim()
              .split('=')
              .map((p) => p.trim()),
          ),
      )
      data.absent = worker?.absent ?? false
    } else data.urgent = f.has('urgent')
    if (
      await send(mode, { data }, mode === 'worker' ? 'Профиль сохранён' : 'Заявка добавлена · план обновлён')
    )
      close()
  }
  return (
    <div
      className="shade"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <form className="dialog" role="dialog" onSubmit={submit}>
        <div className="spread">
          <h2>
            {mode === 'import' ? 'Импорт смены' : mode === 'worker' ? 'Профиль мастера' : 'Новая заявка'}
          </h2>
          <button type="button" className="right icon" onClick={close} aria-label="Закрыть">
            <X />
          </button>
        </div>
        {mode === 'import' ? (
          <Import s={s} />
        ) : mode === 'worker' ? (
          <Edit worker={worker} s={s} />
        ) : (
          <NewJob s={s} />
        )}
        <button disabled={busy} className="primary full">
          {mode === 'import' ? (
            <>
              <Upload />
              Загрузить смену
            </>
          ) : mode === 'worker' ? (
            'Сохранить'
          ) : (
            <>
              <MapPin />
              Добавить и подобрать мастера
            </>
          )}
        </button>
      </form>
    </div>
  )
}
