import { useEffect, useRef, useState } from 'react'
import { init, use } from 'echarts/core'
import { GraphChart } from 'echarts/charts'
import { SVGRenderer } from 'echarts/renderers'
import { ReactFlow, Background } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { chapterName, types, type Graph, type Edge } from './api'

use([GraphChart, SVGRenderer])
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
  graph: Graph
  center: string
  pick: (id: string) => void
  inspect: (e: Edge) => void
  selected?: string
}
export function Atlas({ graph, center, pick, inspect, selected }: AtlasProps) {
  const ref = useRef<HTMLDivElement>(null)
  const actions = useRef({ pick, inspect })
  actions.current = { pick, inspect }
  const [reset, redraw] = useState(0)
  const chart = useRef<ReturnType<typeof init>>()
  useEffect(() => {
    const instance = init(ref.current!, undefined, { renderer: 'svg' })
    chart.current = instance
    const nodes = graph.nodes
    const links = graph.edges
    const draw = () => {
      const w = instance.getWidth(),
        h = instance.getHeight()
      const small = w < 380
      const radius = Math.min(1, w / 460, h / 370)
      const size = Math.max(42, Math.round(66 * radius))
      const data = nodes.map((n) => {
        const main = n.id === center
        const { x, y } = n
        const color = sourceColor(Object.keys(n.roles))
        const wide = n.name.length > 3
        const labelSize=small?12:main?16:14
        const width=Math.min(small?84:140,n.name.length*labelSize+26)
        return {
          id: n.id,
          name: n.name,
          x,
          y,
          symbol:wide?'roundRect':'circle',
          symbolSize: wide?[width, n.name.length*labelSize>width-12 ? 60 : 44]:main ? size + 14 : size,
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
            overflow: 'breakAll',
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
              scaleLimit: { min: 0.4, max: 3 },
              left: small ? 54 : 78,
              right: small ? 54 : 78,
              top: 68,
              bottom: 80,
              // Invisible bounds keep the plot transform stable for a single point or collinear neighbours.
              data: [
                ...data,
                ...[-1, 1].map((sign) => ({
                  x: sign * 300,
                  y: sign * 240,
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
                const color = edgeColor(e)
                return {
                  source: a,
                  target: b,
                  id: e.id,
                  symbol: ['none', k === 'contrasts' ? 'none' : 'arrow'],
                  symbolSize: [0, 9],
                  lineStyle: {
                    color,
                    opacity: 1,
                    width: e.id === selected ? 4 : 1.8,
                    type: k === 'contrasts' ? 'dashed' : 'solid',
                    curveness: pair.length > 1 ? 0.26 : 0.04,
                  },
                  label: {
                    show: true,
                    formatter: types[k],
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
  }, [graph, center, reset, selected])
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
