import { useEffect, useRef, useState } from 'react'
import { init, use } from 'echarts/core'
import { GraphChart } from 'echarts/charts'
import { LabelLayout } from 'echarts/features'
import { SVGRenderer } from 'echarts/renderers'
import { ReactFlow, Background } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { chapterName, types, type Graph, type Edge } from './api'
import { layoutNetwork } from './network-layout'

use([GraphChart, SVGRenderer, LabelLayout])
const colors = { ppt: '#4865c5', sub: '#138574', both: '#6152ab', candidate: '#cb632a' }
const sourceColor = (keys: string[]) =>
  keys.length > 1 ? colors.both : keys[0] === 'ppt' ? colors.ppt : colors.sub
const edgeColor = (e: Edge) =>
  e.state === 'subtitle_only_candidate' ? colors.candidate : sourceColor(e.sources)

export function Chapters({ chapters, choose }: { chapters: string[]; choose: (chapter: string) => void }) {
  const nodes = chapters.map((id, i) => ({
    id,
    position: { x: 0, y: i * 85 },
    data: { label: chapterName(id) },
  }))
  const edges = chapters.slice(1).map((id, i) => ({ id, source: chapters[i], target: id }))
  return (
    <div className="chapters">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        fitView
        maxZoom={1.1}
        nodesConnectable={false}
        nodesDraggable={false}
        onNodeClick={(_, n) => choose(n.id)}
      >
        <Background />
      </ReactFlow>
    </div>
  )
}

type AtlasProps = {
  graph: {
    nodes: Pick<Graph['nodes'][number], 'id' | 'name' | 'x' | 'y' | 'roles'>[]
    edges: Edge[]
  }
  center: string
  pick: (id: string) => void
  inspect: (e: Edge) => void
  selected?: string
  focusNode?: string
  focusEdge?: string
  notes?: Record<string, string>
  branches?: boolean
  network?: boolean
}
export function Atlas(props: AtlasProps) {
  const { graph, center, branches, network } = props
  if (!network && graph.nodes.length && (branches || center || (graph.nodes.length <= 12 && graph.edges.length < graph.nodes.length / 2))) {
    return <Branches {...props}/>
  }
  return <Network {...props}/>
}

function Branches({graph, center, pick, inspect, notes, selected, branches}:AtlasProps) {
  const nodes = new Map(graph.nodes.map(n => [n.id,n]))
  const remaining = new Set(graph.edges)
  const connected = new Set(graph.edges.flatMap(e=>[e.key[0],e.key[2]]))
  const free = graph.nodes.filter(n=>!connected.has(n.id))
  const groups: {root: string; leaves: Map<string, Edge[]>}[] = []
  while (remaining.size) {
    const counts = new Map<string,number>()
    for (const {key:[a,,b]} of remaining) {
      counts.set(a, (counts.get(a) || 0)+1)
      counts.set(b, (counts.get(b) || 0)+1)
    }
    const root = center && counts.has(center) ? center : [...counts].sort((a,b)=>b[1]-a[1])[0][0]
    const edges = [...remaining].filter(e=>e.key[0]===root || e.key[2]===root)
    const leaves = new Map<string, Edge[]>()
    for (const edge of edges) {
      remaining.delete(edge)
      const neighbour = edge.key[0] === root ? edge.key[2] : edge.key[0]
      const relations = leaves.get(neighbour) || []
      relations.push(edge)
      leaves.set(neighbour, relations)
    }
    groups.push({root,leaves})
  }
  const chip = (id:string) => {
    const node = nodes.get(id)!
    return <button key={id} className="conceptChip" aria-current={id===center || undefined}
      onClick={()=>pick(id)} disabled={id===center}>
      <i style={{background:sourceColor(Object.keys(node.roles))}}/>{node.name}
    </button>
  }
  return <div className="relationFlow" key={center}>
    {branches && !center && <small>关系分支 · {graph.edges.length} 条　点击关系查看依据</small>}
    {!branches && !!groups.length && <small>{center ? '直接相连' : '知识联系'}　·　{graph.edges.length} 条</small>}
    {groups.map(({root,leaves})=><div key={root} className="treeRow">
      {chip(root)}
      <div className="treeLeaves">{[...leaves].map(([neighbour, edges])=><div key={neighbour} className="treeLeaf">
        <div className="relationLabels">{edges.map(e=>{
          const [a,k,b] = e.key
          const arrow = k==='contrasts' ? '↔' : a===root ? '→' : '←'
          return <button key={e.id} className="relationLabel" aria-pressed={selected===e.id}
            aria-label={nodes.get(a)!.name+' · '+types[k]+' · '+nodes.get(b)!.name+'，查看依据'}
            style={{color:notes?.[e.id] ? colors.candidate : edgeColor(e)}} onClick={()=>inspect(e)}>
            {notes?.[e.id] ? '待复核' : types[k]} {arrow}
          </button>
        })}</div>
        {chip(neighbour)}
      </div>)}</div>
    </div>)}
    {!!free.length && <><small>{center ? '当前范围没有直接联系' : '当前视图中未连线的知识点'}　·　{free.length}</small>
      <div className="freeNodes">{free.map(n=>chip(n.id))}</div></>}
  </div>
}

function Network({ graph, center, pick, inspect, selected, notes, focusNode, focusEdge }: AtlasProps) {
  const ref = useRef<HTMLDivElement>(null)
  const actions = useRef({ pick, inspect })
  actions.current = { pick, inspect }
  const [reset, redraw] = useState(0)
  const chart = useRef<ReturnType<typeof init>>()
  const focus = useRef({node:focusNode,edge:focusEdge})
  focus.current = {node:focusNode,edge:focusEdge}
  const highlight = () => {
    const instance = chart.current
    if (!instance || instance.isDisposed()) return
    instance.dispatchAction({type:'downplay',seriesIndex:0})
    const node = graph.nodes.findIndex(n=>n.id===focus.current.node)
    const edge = graph.edges.findIndex(e=>e.id===focus.current.edge)
    if (node>=0) instance.dispatchAction({type:'highlight',seriesIndex:0,dataType:'node',dataIndex:node})
    if (edge>=0) instance.dispatchAction({type:'highlight',seriesIndex:0,dataType:'edge',dataIndex:edge})
  }
  useEffect(()=>{ if(focusNode || focusEdge) highlight(); else if(chart.current && !chart.current.isDisposed()) chart.current.dispatchAction({type:'downplay',seriesIndex:0}) },[focusNode,focusEdge,graph])
  useEffect(() => {
    const instance = init(ref.current!, undefined, { renderer: 'svg' })
    chart.current = instance
    const nodes = graph.nodes
    const links = graph.edges
    const draw = () => {
      const w = instance.getWidth(),
        h = instance.getHeight()
      const small = w < 500
      const dense = nodes.length > 12
      const crowded = nodes.length > 100
      const horizontal = dense ? 36 : small ? 54 : 78
      const vertical = dense ? 32 : 60
      const halfWidth = Math.max(1, w / 2 - horizontal)
      const halfHeight = Math.max(1, h / 2 - vertical)
      const layout = dense && !center ? layoutNetwork(nodes, links, halfWidth / halfHeight) : null
      const points = nodes.map(n => layout?.positions.get(n.id) || n)
      const xSpan = Math.max(1, ...points.map(p => Math.abs(p.x)))
      const ySpan = Math.max(1, ...points.map(p => Math.abs(p.y)))
      const scale = Math.min(halfWidth / xSpan, halfHeight / ySpan)
      const labelCount = Math.min(crowded ? 12 : 22, Math.max(4, Math.floor(w * h / 24000)))
      const labelled = new Set(layout?.labelOrder.slice(0, labelCount) || nodes.slice(0, labelCount).map(n => n.id))
      const radius = Math.min(1, w / 460, h / 370)
      const size = Math.max(42, Math.round(66 * radius))
      const data = nodes.map((n, i) => {
        const main = n.id === center
        const point = points[i]
        const x = point.x * (layout ? scale : halfWidth / xSpan)
        const y = point.y * (layout ? scale : halfHeight / ySpan)
        const color = sourceColor(Object.keys(n.roles))
        if (dense) {
          const prominent = main || labelled.has(n.id)
          const size = main ? 25 : prominent ? 16 : crowded ? 7 : 10
          return {
            id: n.id, name: n.name, x, y, symbolSize: size,
            itemStyle: { color, borderColor: '#fff', borderWidth: 1.5 },
            label: {
              show: prominent, position: 'bottom', distance: 3, color: '#172e49',
              fontWeight: 600, fontSize: 12, backgroundColor: '#fffffff0', borderRadius: 3,
              padding: [2, 3], formatter: () => n.name, width: Math.min(112,n.name.length*12+3), overflow: 'truncate',
            },
            emphasis: { label: { show: true, overflow: 'none', backgroundColor: '#fff' } },
          }
        }
        const wide = n.name.length > 3
        const labelSize=small?12:main?16:14
        const textWidth = Array.from(n.name).reduce((sum, ch) => sum + (ch.charCodeAt(0) < 128 ? 0.58 : 1), 0) * labelSize
        const width = Math.min(small ? 88 : 140, Math.ceil(textWidth) + 24)
        return {
          id: n.id,
          name: n.name,
          x,
          y,
          symbol:wide?'roundRect':'circle',
          symbolSize: wide ? [width, textWidth > width - 12 ? 52 : small ? 36 : 44] : main ? size + 14 : size,
          itemStyle: {
            color: main ? color : '#fff',
            borderColor: color,
            borderWidth: main ? 4 : 2,
            shadowColor: color + '27',
            shadowBlur: 14,
            shadowOffsetY: 5,
          },
          label: {
            show: true,
            position: 'inside',
            distance: 8,
            formatter: () => n.name,
            color: main ? '#fff' : '#192942',
            fontSize: labelSize,
            fontWeight: 600,
            width: wide ? width-10 : size,
            overflow: 'break',
            backgroundColor: 'transparent',
            padding: 2,
          },
        }
      })
      instance.setOption(
        {
          animation: false,
          series: [
            {
              type: 'graph',
              layout: 'none',
              roam: true,
              draggable: true,
              scaleLimit: { min: 0.4, max: dense ? 9 : 3 },
              ...(dense ? { labelLayout: { hideOverlap: true } } : {}),
              left: horizontal,
              right: horizontal,
              top: vertical,
              bottom: vertical,
              // Invisible bounds keep the plot transform stable for a single point or collinear neighbours.
              data: [
                ...data,
                ...[-1, 1].map((sign) => ({
                  x: sign * halfWidth,
                  y: sign * halfHeight,
                  silent: true,
                  symbol: 'none',
                  label: { show: false },
                  tooltip: { show: false },
                })),
              ],
              links: links.map((e) => {
                const [a, k, b] = e.key
                const pair = links.filter(
                  (x) => (x.key[0] === a && x.key[2] === b) || (x.key[0] === b && x.key[2] === a),
                )
                const flagged = !!notes?.[e.id]
                const color = flagged ? '#ad4a18' : edgeColor(e)
                return {
                  source: a,
                  target: b,
                  id: e.id,
                  symbol: ['none', k === 'contrasts' ? 'none' : 'arrow'],
                  symbolSize: [0, dense ? 5 : 9],
                  lineStyle: {
                    color,
                    opacity: dense && e.id !== selected ? 0.45 : 1,
                    width: e.id === selected ? 4 : dense ? 1.2 : 1.8,
                    type: flagged || k === 'contrasts' ? 'dashed' : 'solid',
                    curveness: pair.length > 1 ?
                      (a < b ? 1 : -1) * (pair.indexOf(e) - (pair.length-1)/2) * 0.33 : 0.04,
                  },
                  label: {
                    show: !dense,
                    formatter: flagged ? '待复核' : types[k],
                    fontSize: 12,
                    color,
                    backgroundColor: '#fff',
                    borderRadius: 5,
                    padding: [4, 6],
                    position: 'middle',
                  },
                }
              }),
              emphasis: { focus: 'adjacency' },
            },
          ],
        },
        true,
      )
      if (focus.current.node || focus.current.edge) highlight()
    }
    instance.on('click', (p) => {
      if (p.dataType === 'edge') actions.current.inspect(links[p.dataIndex])
      else if (p.dataType === 'node' && nodes[p.dataIndex]) actions.current.pick(nodes[p.dataIndex].id)
    })
    draw()
    const observer = new ResizeObserver(() => {
      instance.resize()
      draw()
    })
    observer.observe(ref.current!)
    return () => {
      observer.disconnect()
      instance.dispose()
    }
  }, [graph, center, reset, selected, notes])
  const zoom = (factor: number) =>
    chart.current?.dispatchAction({
      type: 'graphRoam',
      seriesIndex: 0,
      zoom: factor,
      originX: chart.current.getWidth() / 2,
      originY: chart.current.getHeight() / 2,
    })
  return (
    <div className="atlas">
      <div className="drawing" ref={ref} role="img" aria-label="知识关系图，亦可通过目录和关系列表浏览" />
      {!graph.nodes.length && <div className="empty">当前筛选没有结果</div>}
      <div className="zoom">
        <button aria-label="放大" onClick={() => zoom(1.2)}>
          ＋
        </button>
        <button aria-label="缩小" onClick={() => zoom(1 / 1.2)}>
          −
        </button>
        <button onClick={() => redraw(reset + 1)}>复位</button>
      </div>
    </div>
  )
}
