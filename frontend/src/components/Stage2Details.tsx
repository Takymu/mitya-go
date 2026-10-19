import { useEffect, useState } from 'react'
import { api } from '../api'
import { hhmm, minutes } from '../time'
import type { Engineer, ObjectFactors, Order, Plan, PlanResponse, Stop } from '../types'
import './Stage2Details.css'

export type ChangePlan = (work: () => Promise<PlanResponse>, notice?: string) => Promise<void>

export function EngineerDetails({ engineer, plan, now, onChange }: { engineer: Engineer; plan: Plan; now: number | null; onChange?: ChangePlan }) {
  const [rating, setRating] = useState<any>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    api.rating(plan.id, engineer.id).then((data) => active && setRating(data)).catch((e) => active && setError(e.message))
    return () => { active = false }
  }, [plan.id, engineer.id])
  const score = rating?.score ?? engineer.rating_score ?? 4
  return <div className="stage2-details">
    <b>★ {score.toFixed(2)} · {rating?.count ?? engineer.rating_count ?? 0} оценок</b>
    <p className="muted">Средняя оценка {rating?.average?.toFixed(2) ?? '—'}; для распределения R = (сумма + 5 × 4) / (n + 5). Отличный ≥ 4,70; хороший ≥ 4,30.</p>
    <p className="muted">История: {rating?.synthetic_count ?? 0} синтетических, {rating?.feedback_count ?? 0} отзывов в демо. В текущем плане рейтинг зафиксирован на момент расчёта.</p>
    {rating?.reviews?.map((review: any) => <p key={review.completion_id}>★ {review.stars} · {review.order_id}{review.comment && ` — ${review.comment}`}</p>)}
    <label className="field"><span className="field-label">Начало смены</span>
      <select value={engineer.start_mode === 'home' ? 'home' : engineer.start_mode === 'office' ? 'office' : 'existing'} disabled={!onChange || now !== null || !!plan.event} onChange={(e) => {
        const mode = e.target.value
        void onChange?.(() => api.start(plan.id, engineer.id, mode, null)).catch((e) => setError(e.message))
      }}><option value="existing">Исходная точка / база</option><option value="office">Офис</option><option value="home">Дом</option></select>
    </label>
    <p className="muted">{engineer.start.address}. Домашний адрес синтетический, в своём районе; оборудование выдано заранее.</p>
    <p className="muted">Время в пути — оценка по профилю транспорта. Публичная дорожная линия автомобильная; для пешего и велосипедного движения она приближённая. Положение в симуляции не является GPS.</p>
    {error && <p role="alert">{error}</p>}
  </div>
}

export function OrderDetails({ order, plan, stop, now, busy, onChange }: { order: Order; plan: Plan; stop?: Stop; now: number | null; busy: boolean; onChange?: ChangePlan }) {
  const [factors, setFactors] = useState<ObjectFactors>(order.object_factors ?? { floor: 1, elevator: true, entrances: 1, apartments: 40, wiring: 'normal', gigabit: false })
  const [result, setResult] = useState<any>(null)
  const [stars, setStars] = useState(5)
  const [comment, setComment] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [nearest, setNearest] = useState<any>(null)
  const [agreed, setAgreed] = useState(false)
  useEffect(() => {
    let active = true
    api.completion(plan.id, order.id).then((data) => {
      if (!active) return
      setResult(data)
      if (data.feedback) { setStars(data.feedback.stars); setComment(data.feedback.comment) }
    }).catch((e) => active && setError(e.message))
    return () => { active = false }
  }, [plan.id, order.id])
  const locked = !!result?.completion || !!stop?.locked || (now !== null && !!stop && now >= minutes(stop.start))
  const canComplete = !!stop && now !== null && now >= minutes(stop.finish)
  useEffect(() => {
    let active = true
    if (!stop) api.nearest(plan.id, order.id).then((data) => active && setNearest(data)).catch(() => {})
    return () => { active = false }
  }, [plan.id, order.id, stop])
  const saveFeedback = async () => {
    setPending(true); setError('')
    try {
      const done = result?.completion ? result : await api.complete(plan.id, order.id, hhmm(now!))
      setResult(done)
      const feedback = await api.feedback(done.completion.id, stars, comment)
      setResult({ ...done, feedback })
      setNotice(`Оценка сохранена: ${done.completion.engineer_name}. Рейтинг изменится в следующем расчёте.`)
      await onChange?.(() => api.getPlan(plan.id), 'Отзыв сохранён. Фактический исполнитель закреплён.')
    } catch (e) { setError((e as Error).message) } finally { setPending(false) }
  }
  return <div className="stage2-details">
    {!stop && !order.attributes.cancelled_at && <details open><summary>Восстановить заявку в плане</summary>
      <p>{nearest?.text ?? 'Подбираем свободное окно…'}</p>
      {order.attributes.postponed_until ? <p>Очередь следующего дня: {String(order.attributes.postponed_until)}. Время и специалист ещё не назначены.</p> : <>
        <label className="check"><input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />Изменение согласовано с клиентом</label>
        {nearest?.available && <button type="button" disabled={!agreed || busy} onClick={() => void onChange?.(() => api.recovery(plan.id, order.id, 'today', now === null ? null : hhmm(now))).catch((e) => setError(e.message))}>Назначить на {nearest.window_start}–{nearest.window_end}</button>}
        <button type="button" disabled={!agreed || busy} onClick={() => void onChange?.(() => api.recovery(plan.id, order.id, 'tomorrow', now === null ? null : hhmm(now))).catch((e) => setError(e.message))}>Передать в очередь следующего дня</button>
      </>}
    </details>}
    <details>
      <summary>Сложность ×{(order.complexity_factor ?? 1).toFixed(2)} · {order.base_duration_min ?? order.duration_min} → {order.duration_min} мин</summary>
      {(order.duration_explanation ?? []).map((line) => <p className="muted" key={line}>{line}</p>)}
      <p className="muted">Источник факторов: {order.object_factors?.source === 'synthetic' ? 'синтетические данные' : order.object_factors?.source === 'manual' ? 'введено диспетчером' : 'исходные данные'}. Документы и дорога не умножаются на коэффициент.</p>
      <form onSubmit={(e) => { e.preventDefault(); setError(''); void onChange?.(() => api.factors(plan.id, order.id, factors, now === null ? null : hhmm(now))).catch((err) => setError(err.message)) }}>
        <fieldset disabled={locked || busy || !onChange || !order.base_tech_min}>
          <div className="stage2-grid">
            <label>Этаж<input aria-label="Этаж" type="number" min={1} max={120} value={factors.floor ?? ''} onChange={(e) => setFactors({ ...factors, floor: Number(e.target.value) })} /></label>
            <label>Подъездов<input aria-label="Подъездов" type="number" min={1} max={100} value={factors.entrances ?? ''} onChange={(e) => setFactors({ ...factors, entrances: Number(e.target.value) })} /></label>
            <label>Квартир в доме<input aria-label="Квартир в доме" type="number" min={1} max={10000} value={factors.apartments ?? ''} onChange={(e) => setFactors({ ...factors, apartments: Number(e.target.value) })} /></label>
            <label>Проводка<select value={factors.wiring} onChange={(e) => setFactors({ ...factors, wiring: e.target.value as ObjectFactors['wiring'] })}><option value="ready">Подготовлена</option><option value="normal">Обычная</option><option value="complex">Сложная</option></select></label>
          </div>
          <label className="check"><input type="checkbox" checked={factors.elevator ?? false} onChange={(e) => setFactors({ ...factors, elevator: e.target.checked })} />Есть лифт</label>
          <label className="check"><input type="checkbox" checked={factors.gigabit ?? false} onChange={(e) => setFactors({ ...factors, gigabit: e.target.checked })} />Гигабит</label>
          <button type="submit">{plan.params.variable_duration ? 'Применить и пересчитать' : 'Включить сложность и пересчитать'}</button>
        </fieldset>
      </form>
    </details>
    <details><summary>Отзыв клиента после выполнения</summary>
      {result?.completion ? <p>Выполнил {result.completion.engineer_name}, окончание {result.completion.finished_at}. Оценка относится к этому специалисту.</p> : <p className="muted">Отзыв станет доступен после окончания работы в симуляции{stop ? ` (${stop.finish})` : ''}.</p>}
      <div className="rating-stars" role="group" aria-label="Оценка клиента">{[1, 2, 3, 4, 5].map((value) => <button key={value} type="button" aria-label={`${value} из 5`} aria-pressed={stars === value} disabled={pending || (!canComplete && !result?.completion)} onClick={() => setStars(value)}>{value <= stars ? '★' : '☆'}</button>)}</div>
      <textarea aria-label="Комментарий клиента" placeholder="Комментарий клиента" value={comment} maxLength={1000} onChange={(e) => setComment(e.target.value)} />
      <button type="button" disabled={busy || pending || (!canComplete && !result?.completion)} onClick={() => void saveFeedback()}>{result?.feedback ? 'Обновить отзыв' : 'Подтвердить выполнение и сохранить отзыв'}</button>
      <p className="muted">Демонстрация формы клиентского отзыва. Один отзыв на выполненную работу; повторное сохранение заменяет оценку.</p>
    </details>
    {notice && <p role="status">{notice}</p>}{error && <p role="alert">{error}</p>}
  </div>
}
