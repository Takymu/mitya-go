import { useEffect, useMemo, useRef, useState, type RefObject } from 'react'

import { useEngineerFocus, type EngineerFocus } from '../../colors'
import { useAnalysisT as useT } from '../i18n'
import type { Translator } from '../../i18n/i18n'
import type { Engineer } from '../../types'
import { ROW_GAP, ROW_MIN, UNPLACED, layoutFlow, unitFor, visibleFlow, type FlowModel, type Ribbon } from './flow'

const NODE_WIDTH = 8
const HEAD_HEIGHT = 32
const FALLBACK_WIDTH = 720
const FALLBACK_HEIGHT = 480
const LABEL_MIN = 132
const LABEL_MAX = 210

export interface FlowPair {
  from: string | null
  to: string | null
}

interface FlowAlluvialProps {
  model: FlowModel
  engineers: Engineer[]
  pair: FlowPair
  focusOrder: string | null
  beforeLabel: string
  afterLabel: string
  onPair: (pair: FlowPair) => void
}

function useSize(ref: RefObject<HTMLDivElement>) {
  const [size, setSize] = useState({ width: 0, height: 0 })
  useEffect(() => {
    const element = ref.current
    if (!element) {
      return
    }
    const update = () => {
      const style = getComputedStyle(element)
      const padX = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
      const padY = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom)
      setSize({ width: Math.max(0, element.clientWidth - padX), height: Math.max(0, element.clientHeight - padY) })
    }
    update()
    if (typeof ResizeObserver === 'undefined') {
      return
    }
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [ref])
  return size
}

function ribbonPath(ribbon: Ribbon, x0: number, x1: number): string {
  const middle = (x0 + x1) / 2
  const { y0, y1, width } = ribbon
  return `M${x0},${y0} C${middle},${y0} ${middle},${y1} ${x1},${y1} L${x1},${y1 + width} C${middle},${y1 + width} ${middle},${y0 + width} ${x0},${y0 + width} Z`
}

function ribbonKind(ribbon: Ribbon): string {
  if (ribbon.band.from === ribbon.band.to) {
    return 'kept'
  }
  if (ribbon.band.to === UNPLACED) {
    return 'lost'
  }
  return ribbon.band.from === UNPLACED ? 'won' : 'moved'
}

function ribbonState(ribbon: Ribbon, pair: FlowPair, focusOrder: string | null, focus: EngineerFocus): string {
  if (focus.active) {
    return focus.selected.has(ribbon.band.from) || focus.selected.has(ribbon.band.to) ? 'on' : 'neutral'
  }
  if (focusOrder) {
    return ribbon.band.orders.includes(focusOrder) ? 'on' : 'dim'
  }
  if (pair.from !== null && pair.to !== null) {
    return ribbon.band.from === pair.from && ribbon.band.to === pair.to ? 'on' : ''
  }
  if (pair.from !== null || pair.to !== null) {
    return ribbon.band.from === pair.from || ribbon.band.to === pair.to ? 'on' : ''
  }
  return ''
}

const rowLabel = (t: Translator, id: string, names: Map<string, string>) => (id === UNPLACED ? t('ui.compare.flow.unplaced') : names.get(id) ?? id)

function ribbonIdentity(focus: EngineerFocus, ribbon: Ribbon): string | null {
  if (!focus.active) {
    return null
  }
  const id = focus.selected.has(ribbon.band.from) ? ribbon.band.from : focus.selected.has(ribbon.band.to) ? ribbon.band.to : null
  return id === null ? null : focus.colorOf(id)
}

export function FlowAlluvial({ model, engineers, pair, focusOrder, beforeLabel, afterLabel, onPair }: FlowAlluvialProps) {
  const t = useT()
  const focus = useEngineerFocus()
  const names = useMemo(() => new Map(engineers.map((engineer) => [engineer.id, engineer.name])), [engineers])
  const ref = useRef<HTMLDivElement>(null)
  const size = useSize(ref)
  const width = Math.max(360, size.width || FALLBACK_WIDTH)
  const height = size.height || FALLBACK_HEIGHT
  const compact = size.height > 0 && size.height < 420
  const rowMin = ROW_MIN
  const rowGap = compact ? 1 : ROW_GAP
  const target = Math.max(160, height - HEAD_HEIGHT)
  const shown = useMemo(() => visibleFlow(model, pair), [model, pair.from, pair.to])
  const layout = useMemo(() => layoutFlow(shown, unitFor(shown, target, rowGap, rowMin), rowMin, rowGap), [shown, target, rowGap, rowMin])
  const label = Math.min(LABEL_MAX, Math.max(LABEL_MIN, width * 0.32))
  const x0 = label + NODE_WIDTH
  const x1 = Math.max(x0 + 40, width - label - NODE_WIDTH)
  const text = (id: string) => rowLabel(t, id, names)

  const selectBand = (ribbon: Ribbon) => {
    onPair({ from: ribbon.band.from, to: ribbon.band.to })
  }

  const pickEngineer = (side: 'source' | 'target', id: string) => {
    onPair(side === 'source' ? { from: id, to: pair.to } : { from: pair.from, to: id })
  }

  return (
    <div className={`cf-flow-scroll${compact ? ' compact' : ''}`} ref={ref}>
      <div className="cf-flow-head">
        <span>{beforeLabel}</span>
        <span>{afterLabel}</span>
      </div>
      <div className="cf-flow-body" style={{ height: layout.height }}>
        <svg width={width} height={layout.height} role="group" aria-label={t('ui.compare.flow.label')}>
          {layout.ribbons.map((ribbon) => {
            const state = ribbonState(ribbon, pair, focusOrder, focus)
            const count = ribbon.band.orders.length
            const identity = ribbonIdentity(focus, ribbon)
            return (
              <path
                key={`${ribbon.band.from}>${ribbon.band.to}`}
                d={ribbonPath(ribbon, x0, x1)}
                className={`cf-ribbon ${ribbonKind(ribbon)} ${state}${identity === null ? '' : ' ident'}`}
                style={identity === null ? undefined : { ['--rc' as string]: identity }}
                role="button"
                tabIndex={0}
                aria-label={t('ui.compare.flow.band', { from: text(ribbon.band.from), to: text(ribbon.band.to), count })}
                onClick={() => selectBand(ribbon)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault()
                    selectBand(ribbon)
                  }
                }}
              />
            )
          })}
          {layout.nodes.map((node) => {
            const color = node.id === UNPLACED ? undefined : focus.colorOf(node.id)
            return (
              <g key={node.id} className={`cf-node${node.id === pair.from || node.id === pair.to ? ' on' : ''}${node.id === UNPLACED ? ' unplaced' : ''}${focus.dimmed(node.id) ? ' focus-dim' : ''}`}>
                <rect x={x0 - NODE_WIDTH} y={node.top} width={NODE_WIDTH} height={Math.max(2, node.before * layout.unit)} style={color ? { fill: color } : undefined} />
                <rect x={x1} y={node.top} width={NODE_WIDTH} height={Math.max(2, node.after * layout.unit)} style={color ? { fill: color } : undefined} />
              </g>
            )
          })}
        </svg>
        {layout.nodes.map((node) => (
          <div key={node.id} className="cf-flow-labels" style={{ top: node.top }}>
            {(pair.from === null && pair.to === null || node.before > 0 || pair.from === node.id) && <NodeLabel
              side="source"
              id={node.id}
              label={label}
              name={text(node.id)}
              count={node.before}
              selected={pair.from === node.id}
              dimmed={focus.dimmed(node.id)}
              color={node.id === UNPLACED ? 'var(--bad)' : focus.colorOf(node.id)}
              title={t('ui.compare.flow.node', { name: text(node.id), before: node.before, after: node.after })}
              onSelect={() => pickEngineer('source', node.id)}
            />}
            {(pair.from === null && pair.to === null || node.after > 0 || pair.to === node.id) && <NodeLabel
              side="target"
              id={node.id}
              label={label}
              name={text(node.id)}
              count={node.after}
              selected={pair.to === node.id}
              dimmed={focus.dimmed(node.id)}
              color={node.id === UNPLACED ? 'var(--bad)' : focus.colorOf(node.id)}
              title={t('ui.compare.flow.node', { name: text(node.id), before: node.before, after: node.after })}
              onSelect={() => pickEngineer('target', node.id)}
            />}
          </div>
        ))}
      </div>
    </div>
  )
}

interface NodeLabelProps {
  side: 'source' | 'target'
  id: string
  label: number
  name: string
  count: number
  selected: boolean
  dimmed: boolean
  color: string
  title: string
  onSelect: () => void
}

function NodeLabel({ side, id, label, name, count, selected, dimmed, color, title, onSelect }: NodeLabelProps) {
  return (
    <button
      type="button"
      className={`cf-label ${side}${selected ? ' on' : ''}${id === UNPLACED ? ' unplaced' : ''}${dimmed ? ' focus-dim' : ''}`}
      style={{ width: label - 8 }}
      aria-pressed={selected}
      title={title}
      data-engineer={id}
      data-side={side}
      onClick={onSelect}
    >
      {side === 'source' && <span className="cf-label-n">{count}</span>}
      <span className="cf-label-name">{name}</span>
      <i className="cf-label-dot" style={{ background: color }} aria-hidden />
      {side === 'target' && <span className="cf-label-n">{count}</span>}
    </button>
  )
}
