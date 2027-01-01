import { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { types, type Graph } from './api'
import { layoutConnections, type Point, type Rect, type Size } from './lecture-geometry'
import type { LessonLayout, LayoutNode, Selection, Tone } from './lecture-types'

const tones: Tone[] = ['green', 'blue', 'ochre', 'violet', 'rose']
const stylePoint = ([x, y]: number[]) => ({ left: `${x}%`, top: `${y}%` })

export function LectureCanvas({ layout, graph, selected, select }: {
  layout: LessonLayout; graph: Graph; selected: Selection | null; select: (kind: Selection['kind'], id: string) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [metrics, measured] = useState<{width:number;height:number;pills:Record<string,Size>;headers:Rect[]}>({
    width:0,height:0,pills:{},headers:[],
  })
  const chapter = layout.scope_level==='chapter'
  const compact = (metrics.width || window.innerWidth) < (chapter?920:680)
  const variant = compact ? 'compact' : 'desktop'
  useLayoutEffect(() => {
    const el = ref.current!
    const measure = () => {
      const pills: Record<string, Size> = {}
      el.querySelectorAll<HTMLElement>('[data-lesson-node]').forEach(button => {
        pills[button.dataset.lessonNode!] = { width: button.offsetWidth, height: button.offsetHeight }
      })
      const bounds=el.getBoundingClientRect()
      const headers=[...el.querySelectorAll<HTMLElement>('.lesson-zone h3')].map(title=>{
        const r=title.getBoundingClientRect()
        return {left:r.left-bounds.left-4,right:r.right-bounds.left+4,top:r.top-bounds.top-4,bottom:r.bottom-bounds.top+4}
      })
      const next = { width: el.clientWidth, height: el.clientHeight, pills, headers }
      measured(previous => JSON.stringify(previous) === JSON.stringify(next) ? previous : next)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    el.querySelectorAll('[data-lesson-node],.lesson-zone h3').forEach(node => observer.observe(node))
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
    const edge = actualEdges.get(row.relation_id)
    if (!edge) continue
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
  const columnFraction=compact?0.4512:0.1512
  const nodeLimit=chapter?Math.max(60,Math.floor((metrics.width||window.innerWidth)*columnFraction-14)):undefined
  const plotted=layout.nodes.flatMap(node=>{
    const size=metrics.pills[node.concept_id]
    return size&&actualNodes.has(node.concept_id)?[{id:node.concept_id,center:point(node[variant]),size,group:chapter?node.group:undefined}]:[]
  })
  // Scale the vertical space to the actual wrapped node heights, especially for
  // dense themes on mobile and longer names in the narrow desktop columns.
  let minHeight=0
  if (chapter && metrics.height) {
    for (let i=0;i<plotted.length;i++) {
      const a=plotted[i]
      for (const other of plotted.slice(i+1)) {
        const dx=Math.abs(a.center.x-other.center.x), dy=Math.abs(a.center.y-other.center.y)
        if (dy>0 && dx<(a.size.width+other.size.width)/2+10)
          minHeight=Math.max(minHeight,metrics.height*((a.size.height+other.size.height)/2+12)/dy)
      }
      const node=nodes.get(a.id)!
      const groupIndex=layout.groups.findIndex(theme=>theme.id===node.group)
      const group=layout.groups[groupIndex], header=metrics.headers[groupIndex]
      if (group && header && a.center.x-a.size.width/2<header.right && a.center.x+a.size.width/2>header.left) {
        const distance=(node[variant][1]-group[variant][1])/100
        const titleHeight=header.bottom-point(group[variant]).y
        if (distance>0) minHeight=Math.max(minHeight,(titleHeight+a.size.height/2+8)/distance)
      }
    }
  }
  const visibleEdges = layout.edges.flatMap(row => {
    const edge = actualEdges.get(row.relation_id)
    if (!edge || !metrics.width || !metrics.height) return []
    const [a, kind, b] = edge.key, from = nodes.get(a), to = nodes.get(b)
    if (!from || !to) return []
    const fromSize = metrics.pills[a], toSize = metrics.pills[b]
    if (!fromSize || !toSize) return []
    const label=types[kind] || kind
    const labelSize={width:label.length>2?56:44,height:26}
    return [{row,edge,kind,tone:color(from),labelSize,crossTheme:chapter&&from.group!==to.group}]
  })
  const zones=chapter?layout.groups.map(group=>{
    const [x,y,w,h]=group[variant]
    const a=point([x,y]),b=point([x+w,y+h])
    return {id:group.id,left:a.x,right:b.x,top:a.y,bottom:b.y}
  }):[]
  const routes=layoutConnections(plotted,visibleEdges.map(({row,edge,labelSize,crossTheme})=>({
    id:edge.id,from:edge.key[0],to:edge.key[2],anchor:point(row[variant]),
    route:compact?row.compact_route:'curve',
    labelSize:active.has(edge.id)&&(!crossTheme||visibleSelection)?labelSize:undefined,
  })),metrics,metrics.headers,zones)
  const drawn=new Map(routes.map(route=>[route.id,route]))
  const paths=visibleEdges.flatMap(item=>{
    const route=drawn.get(item.edge.id)
    return route?[{...item,...route}]:[]
  })

  return <div ref={ref} className={'lesson-plot ' + (chapter?'chapter ':'') + (compact ? 'compact' : '')}
    style={{ '--compact-height': `${layout.compact_height}px`,minHeight:Math.ceil(minHeight/4)*4||undefined } as CSSProperties} aria-label={`本${chapter?'章':'讲'}重点知识图谱`}>
    {layout.groups.map(theme => {
      const [x,y,w,h] = theme[variant]
      const count = layout.nodes.filter(node => node.group === theme.id).length
      return <section key={theme.id} className={`lesson-zone tone-${theme.tone}`}
        style={{left:`${x}%`,top:`${y}%`,width:`${w}%`,height:`${h}%`}} aria-label={theme.title}>
        <h3>{theme.title}</h3>
        {!count && <small>当前来源暂无重点知识点</small>}
      </section>
    })}
    <svg className="lesson-lines" viewBox={`0 0 ${Math.max(1,metrics.width)} ${Math.max(1,metrics.height)}`} role="group" aria-label="知识联系">
      <defs>{tones.map(tone => <marker key={tone} id={`lesson-arrow-${tone}`} markerWidth="9" markerHeight="9"
        refX="8" refY="4.5" orient="auto-start-reverse" markerUnits="userSpaceOnUse">
        <path d="M0 0 L8 4.5 L0 9 Z" className={`tone-${tone} lesson-arrow`} />
      </marker>)}</defs>
      {[...paths].sort((a,b)=>{
        const order=(p:typeof a)=>!active.has(p.edge.id)?0:p.crossTheme&&!visibleSelection?1:2
        return order(a)-order(b)
      }).map(({row,edge,kind,tone,shape,label,crossTheme}) => {
        const live = active.has(edge.id)
        const secondary=live&&crossTheme&&!visibleSelection
        const name=`${accessibleName(edge.key[0])}，${row.label || types[kind] || kind}，${accessibleName(edge.key[2])}，查看依据`
        return <g className={`tone-${tone} ${live ? secondary?'secondary':'live' : 'dim'}`} key={edge.id}>
          <path d={shape.d} className={'lesson-line ' + (visibleSelection && live ? 'emphasized' : '')}
            markerStart={kind === 'contrasts' ? `url(#lesson-arrow-${tone})` : undefined}
            markerEnd={`url(#lesson-arrow-${tone})`} />
          <path d={shape.d} className="lesson-line-hit" data-lesson-line={edge.id}
            role="button" tabIndex={label?-1:0} aria-label={name}
            onKeyDown={event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();select('relation',edge.id)}}}
            onClick={() => select('relation', edge.id)}><title>{name}</title></path>
        </g>
      })}
    </svg>
    {layout.nodes.map(node => {
      const id = node.concept_id, actual = actualNodes.get(id)
      if (!actual) return null
      return <button type="button" key={id} data-lesson-node={id}
        className={`lesson-node ${node.style} tone-${color(node)} ${visibleSelection && !near.has(id) ? 'faded' : ''}`}
        style={{...stylePoint(node[variant]),maxWidth:nodeLimit}} aria-pressed={selected?.kind==='concept' && selected.id===id}
        aria-label={`${node.display}，${actual.explained ? '查看讲解' : '查看引用'}`} title={actual.name}
        onClick={() => select('concept', id)}>{node.display}</button>
    })}
    {paths.map(({row,edge,kind,tone,label:position,labelSize}) => {
      if (!position || !active.has(edge.id)) return null
      const [a,,b] = edge.key
      const label = types[kind] || kind
      const detail=row.label || label
      return <button type="button" key={edge.id} data-lesson-edge={edge.id}
        className={`lesson-edge-label tone-${tone}`}
        style={{left:position.x,top:position.y,width:labelSize.width,height:labelSize.height}}
        aria-pressed={selected?.kind==='relation' && selected.id===edge.id}
        aria-label={`${accessibleName(a)}，${detail}，${accessibleName(b)}，查看依据`} title={detail}
        onClick={() => select('relation', edge.id)}>{label}</button>
    })}
  </div>
}
