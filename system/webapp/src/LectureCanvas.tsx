import { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { types, type Graph } from './api'
import { connect, type Point, type Size } from './lecture-geometry'
import type { LessonLayout, LayoutNode, Selection, Tone } from './lecture-types'

const tones: Tone[] = ['green', 'blue', 'ochre', 'violet', 'rose']
const stylePoint = ([x, y]: number[]) => ({ left: `${x}%`, top: `${y}%` })

export function LectureCanvas({ layout, graph, selected, select }: {
  layout: LessonLayout; graph: Graph; selected: Selection | null; select: (kind: Selection['kind'], id: string) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [metrics, measured] = useState<{ width: number; height: number; pills: Record<string, Size> }>({ width: 0, height: 0, pills: {} })
  const compact = (metrics.width || window.innerWidth) < 680
  const variant = compact ? 'compact' : 'desktop'
  useLayoutEffect(() => {
    const el = ref.current!
    const measure = () => {
      const pills: Record<string, Size> = {}
      el.querySelectorAll<HTMLElement>('[data-lesson-node]').forEach(button => {
        pills[button.dataset.lessonNode!] = { width: button.offsetWidth, height: button.offsetHeight }
      })
      const next = { width: el.clientWidth, height: el.clientHeight, pills }
      measured(previous => JSON.stringify(previous) === JSON.stringify(next) ? previous : next)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    el.querySelectorAll('[data-lesson-node]').forEach(node => observer.observe(node))
    measure()
    return () => observer.disconnect()
  }, [layout, compact])

  const nodes = new Map(layout.nodes.map(node => [node.concept_id, node]))
  const actualNodes = new Map(graph.nodes.map(node => [node.id, node]))
  const actualEdges = new Map(graph.edges.map(edge => [edge.id, edge]))
  const groups = new Map(layout.groups.map(theme => [theme.id, theme]))
  const chosenEdge = selected?.kind === 'relation' ? actualEdges.get(selected.id) : undefined
  const visibleSelection = selected?.kind === 'concept' ? nodes.has(selected.id) :
    Boolean(chosenEdge && layout.edges.some(edge => edge.relation_id === chosenEdge.id))
  const active = new Set<string>()
  const near = new Set<string>()
  if (selected?.kind === 'concept') near.add(selected.id)
  for (const row of layout.edges) {
    const edge = actualEdges.get(row.relation_id)!
    const live = !visibleSelection || (selected?.kind === 'relation' ? selected.id === edge.id :
      selected?.kind === 'concept' && [edge.key[0],edge.key[2]].includes(selected.id))
    if (live) {
      active.add(edge.id)
      near.add(edge.key[0]); near.add(edge.key[2])
    }
  }
  const point = (xy: number[]): Point => ({ x: xy[0]*metrics.width/100, y: xy[1]*metrics.height/100 })
  const color = (node: LayoutNode) => groups.get(node.group)!.tone
  const accessibleName = (id: string) => nodes.get(id)?.display || actualNodes.get(id)?.name || id
  const paths = layout.edges.flatMap(row => {
    const edge = actualEdges.get(row.relation_id)
    if (!edge || !metrics.width || !metrics.height) return []
    const [a, kind, b] = edge.key, from = nodes.get(a), to = nodes.get(b)
    if (!from || !to) return []
    const fromSize = metrics.pills[a], toSize = metrics.pills[b]
    if (!fromSize || !toSize) return []
    const shape = connect(point(from[variant]), point(to[variant]), point(row[variant]), fromSize, toSize,
      metrics.width, compact ? row.compact_route : 'curve')
    return [{ row, edge, kind, tone: color(from), shape }]
  })

  return <div ref={ref} className={'lesson-plot ' + (layout.scope_level==='chapter'?'chapter ':'') + (compact ? 'compact' : '')}
    style={{ '--compact-height': `${layout.compact_height}px` } as CSSProperties} aria-label={`本${layout.scope_level==='chapter'?'章':'讲'}重点知识图谱`}>
    {layout.groups.map(theme => {
      const [x,y,w,h] = theme[variant]
      const count = layout.nodes.filter(node => node.group === theme.id).length
      return <section key={theme.id} className={`lesson-zone tone-${theme.tone}`}
        style={{left:`${x}%`,top:`${y}%`,width:`${w}%`,height:`${h}%`}} aria-label={theme.title}>
        <h3>{theme.title}</h3>
        {!count && <small>当前来源暂无重点知识点</small>}
      </section>
    })}
    <svg className="lesson-lines" viewBox={`0 0 ${Math.max(1,metrics.width)} ${Math.max(1,metrics.height)}`} aria-hidden="true">
      <defs>{tones.map(tone => <marker key={tone} id={`lesson-arrow-${tone}`} markerWidth="9" markerHeight="9"
        refX="8" refY="4.5" orient="auto-start-reverse" markerUnits="userSpaceOnUse">
        <path d="M0 0 L8 4.5 L0 9 Z" className={`tone-${tone} lesson-arrow`} />
      </marker>)}</defs>
      {paths.map(({edge, kind, tone, shape}) => {
        const live = active.has(edge.id)
        return <g className={`tone-${tone} ${live ? 'live' : 'dim'}`} key={edge.id}>
          <path d={shape.d} className={'lesson-line ' + (visibleSelection && live ? 'emphasized' : '')}
            markerStart={kind === 'contrasts' ? `url(#lesson-arrow-${tone})` : undefined}
            markerEnd={`url(#lesson-arrow-${tone})`} />
          <path d={shape.d} className="lesson-line-hit" onClick={() => select('relation', edge.id)} />
        </g>
      })}
    </svg>
    {layout.nodes.map(node => {
      const id = node.concept_id, actual = actualNodes.get(id)
      if (!actual) return null
      return <button type="button" key={id} data-lesson-node={id}
        className={`lesson-node ${node.style} tone-${color(node)} ${visibleSelection && !near.has(id) ? 'faded' : ''}`}
        style={stylePoint(node[variant])} aria-pressed={selected?.kind==='concept' && selected.id===id}
        aria-label={`${node.display}，${actual.explained ? '查看讲解' : '查看引用'}`} title={actual.name}
        onClick={() => select('concept', id)}>{node.display}</button>
    })}
    {layout.edges.map(row => {
      const edge = actualEdges.get(row.relation_id)
      if (!edge || !active.has(edge.id)) return null
      const [a, kind, b] = edge.key, node=nodes.get(a)!
      const label = row.label || types[kind] || kind
      return <button type="button" key={edge.id} data-lesson-edge={edge.id}
        className={`lesson-edge-label tone-${color(node)} ${compact ? `route-${row.compact_route}` : ''}`}
        style={stylePoint(row[variant])} aria-pressed={selected?.kind==='relation' && selected.id===edge.id}
        aria-label={`${accessibleName(a)}，${label}，${accessibleName(b)}，查看依据`}
        onClick={() => select('relation', edge.id)}>{label}</button>
    })}
  </div>
}
