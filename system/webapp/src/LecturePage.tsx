import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Atlas } from './Atlas'
import { chapterName, courseName, pin, sources, url, useData, type Graph, type Meta, type View } from './api'
import { LectureCanvas } from './LectureCanvas'
import { ReadingPanel, SourceDialog } from './LectureReading'
import { originParams, recordSelection, replaceNavigation } from './navigation'
import type { LectureMapResult, LectureReading, ReadingItem, Selection } from './lecture-types'
import './lecture.css'

type State = { view: View; full: boolean; selection: Selection | null }
type Position = { scrollY: number; panelScroll: number; focus: HTMLElement | null }
type Previous = { state: State } & Position

export function LecturePage({ meta, all, initialMap }: { meta: Meta; all: Graph; initialMap: Extract<LectureMapResult,{available:true}> }) {
  const query = new URLSearchParams(location.search)
  const initialView = query.get('view')
  const initialId = query.get('concept_id')
  const initialEdge = query.get('relation_id')
  const initialSelection: Selection|null = initialId && all.nodes.some(n=>n.id===initialId) ?
    {kind:'concept',id:initialId,proofIndex:0} : initialEdge && all.edges.some(e=>e.id===initialEdge) ?
      {kind:'relation',id:initialEdge,proofIndex:0} : null
  const [state,setState] = useState<State>({view:(initialView==='ppt'||initialView==='sub') && meta.views[initialView] ? initialView : 'merged',
    full:query.get('graph_scope')==='full'||!!initialSelection && !(initialSelection.kind==='concept' ? initialMap.layout.nodes.some(n=>n.concept_id===initialSelection.id) :
      initialMap.layout.edges.some(e=>e.relation_id===initialSelection.id)),selection:initialSelection})
  const [directory, showDirectory] = useState(false)
  const [queryText, search] = useState('')
  const [source, setSource] = useState<{item:ReadingItem;params:ReturnType<typeof pin>;focus:HTMLElement|null}>()
  const stack = useRef<Previous[]>([])
  const originalScroll = useRef(0)
  const originalFocus = useRef<HTMLElement|null>(null)
  const scrollReading = useRef(!!initialSelection)
  const restorePosition = useRef<Position|null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const { view, full, selection } = state
  const params = pin(meta,view)
  const mapQuery = useData<LectureMapResult>(view==='merged'?null:url('/api/lecture-map',{...params,lesson_id:initialMap.layout.id}))
  const graphQuery = useData<Graph>(view==='merged'?null:url('/api/graph',params))
  const profile = view==='merged'?initialMap:mapQuery.data?.available?mapQuery.data:undefined
  const graph = view==='merged'?all:graphQuery.data
  const layout = profile?.layout
  const selectionVisible = Boolean(selection && graph && (selection.kind==='concept' ?
    graph.nodes.some(n=>n.id===selection.id) : graph.edges.some(e=>e.id===selection.id)))
  const reading = useData<LectureReading>(selectionVisible && layout && selection ? url('/api/lecture-reading',{
    ...params,lesson_id:layout.id,[selection.kind==='concept'?'concept_id':'relation_id']:selection.id,
  }):null)
  const error = mapQuery.error || graphQuery.error

  useEffect(()=>{
    replaceNavigation(url('/learn',recordSelection(new URLSearchParams(location.search),meta,view,full,selection)))
  },[meta,view,full,selection?.kind,selection?.id])

  function remember(next:State) {
    stack.current.push({state, scrollY:window.scrollY, panelScroll:panel.current?.scrollTop || 0, focus:document.activeElement as HTMLElement|null})
    setState(next)
  }

  const pick = (kind:Selection['kind'],id:string) => {
    if (!selection) {
      originalScroll.current=window.scrollY
      originalFocus.current=document.activeElement as HTMLElement|null
    }
    const wantsFull = full || Boolean(layout && !(kind==='concept' ? layout.nodes.some(n=>n.concept_id===id) : layout.edges.some(e=>e.relation_id===id)))
    scrollReading.current=true
    remember({...state,full:wantsFull,selection:{kind,id,proofIndex:0}})
    showDirectory(false)
  }

  const overview = () => {
    scrollReading.current=false
    restorePosition.current={scrollY:originalScroll.current,panelScroll:0,focus:originalFocus.current}
    setState({...state,full:false,selection:null})
    stack.current=[]
  }

  const back = () => {
    const previous = stack.current.pop()
    if (!previous) { overview(); return }
    scrollReading.current=false
    restorePosition.current=previous
    setState(previous.state)
  }

  const switchView = (next:View) => {
    if (next===view) return
    const keep = selection && (next==='merged' || (selection.kind==='concept' ?
      all.nodes.find(n=>n.id===selection.id)?.roles[next] : all.edges.find(e=>e.id===selection.id)?.sources.includes(next)))
    scrollReading.current=Boolean(keep)
    remember({...state,view:next,selection:keep?{...selection,proofIndex:0}:null})
    search('')
  }

  const setFull = (value:boolean) => {
    if (value===full) return
    remember({...state,full:value})
  }

  // Keep the overview geometry fixed; reveal the reading panel only when the user selects an item.
  useLayoutEffect(()=>{
    if (restorePosition.current && graph && layout) {
      const saved=restorePosition.current
      restorePosition.current=null
      if (panel.current) panel.current.scrollTop=saved.panelScroll
      if (saved.focus?.isConnected) saved.focus.focus({preventScroll:true})
      window.scrollTo(0,saved.scrollY)
      return
    }
    if (!scrollReading.current || !selectionVisible || !panel.current) return
    scrollReading.current=false
    panel.current.scrollTop=0
    if (window.innerWidth>780) {
      const top=panel.current.getBoundingClientRect().top
      const desired=Math.max(100,window.innerHeight-240)
      if (top>desired) window.scrollBy(0,top-desired)
    }
  },[state,graph,layout,selectionVisible])

  useEffect(()=>{
    const onKey=(event:KeyboardEvent)=>{
      if(event.key!=='Escape' || source) return
      if(directory) showDirectory(false)
      else if(selection) overview()
    }
    window.addEventListener('keydown',onKey)
    return ()=>window.removeEventListener('keydown',onKey)
  })

  const openSource = (item:ReadingItem) => setSource({item,params,focus:document.activeElement as HTMLElement|null})
  const closeSource = () => {
    const focus=source?.focus
    setSource(undefined)
    requestAnimationFrame(()=>{if(focus?.isConnected) focus.focus({preventScroll:true})})
  }
  const related = graph && selection?.kind==='concept' ? graph.edges.filter(e=>e.key[0]===selection.id||e.key[2]===selection.id)
    .sort((a,b)=> Number(!!meta.trial_notes[a.id])-Number(!!meta.trial_notes[b.id]) ||
      Number(!layout?.edges.some(e=>e.relation_id===a.id))-Number(!layout?.edges.some(e=>e.relation_id===b.id))) : []
  const listed = graph?.nodes.filter(n=>n.names.some(name=>name.toLowerCase().includes(queryText.trim().toLowerCase()))) || []
  const shownCount = layout?.nodes.length || 0
  const selectedInMap = selection?.kind==='concept' ? layout?.nodes.some(n=>n.concept_id===selection.id) :
    selection?.kind==='relation' ? layout?.edges.some(e=>e.relation_id===selection.id) : true
  const trialFlags=graph?.edges.filter(edge=>meta.trial_notes[edge.id]).length || 0
  const scopeUnit=initialMap.layout.scope_level==='chapter'?'章':'讲'
  const fullScope=meta.purpose==='trial'?'完整试跑范围':meta.purpose==='learning'?'完整学习范围':'完整实验范围'
  return <main className={'lecture-page ' + (selection?'has-selection':'')}>
    <div className="lecture-heading">
      <div>
        <div className="lecture-breadcrumb">{courseName(meta)} <span>/</span> {chapterName(initialMap.layout.chapter_id)} <span>/</span> {meta.purpose==='trial'?(scopeUnit==='章'?'全章试跑':'首讲试跑'):'阅读'}</div>
        <h1>{initialMap.layout.title}</h1>
      </div>
      <div className="lecture-switches">
        <div className="lecture-switch" aria-label="图谱来源">
          {(['merged','ppt','sub'] as View[]).map(v=><button key={v} aria-pressed={view===v} disabled={!meta.views[v]} onClick={()=>switchView(v)}>{sources[v]}</button>)}
        </div>
        <div className="lecture-switch" aria-label="图谱显示范围">
          <button aria-pressed={!full} onClick={()=>setFull(false)}>整{scopeUnit}重点</button><button aria-pressed={full} onClick={()=>setFull(true)}>完整图谱</button>
        </div>
        <button className="lecture-directory-toggle" aria-expanded={directory} onClick={()=>showDirectory(!directory)}>知识点 {graph?.nodes.length || ''} {directory?'▴':'▾'}</button>
      </div>
    </div>
    <section className="lecture-card">
      <div className="lecture-map-header">
        <div><h2>{full?'完整图谱':`整${scopeUnit}重点图`}</h2><small>{full?fullScope:'多个学习主题'} · {full?graph?.nodes.length:shownCount} 个知识点 · {full?graph?.edges.length:layout?.edges.length} 条联系</small></div>
        {selection ? <button className="lesson-action" onClick={overview}>← 返回整{scopeUnit}</button> :
          <small className="lecture-guide">● 点知识点看讲解 <span>⟶</span> 点连线看依据</small>}
      </div>
      {directory && <section className="lecture-directory" aria-label={`本${scopeUnit}知识点目录`}>
        <div><input type="search" placeholder="搜索名称或别名" aria-label={`搜索本${scopeUnit}知识点`} value={queryText} onChange={e=>search(e.target.value)}/><button onClick={()=>showDirectory(false)}>关闭</button></div>
        <small>{listed.length} 个匹配</small>
        <div className="lecture-directory-items">{listed.map(n=><button key={n.id} onClick={()=>pick('concept',n.id)}>{n.name}<small>{n.explained?'讲解':'引用'}</small></button>)}</div>
      </section>}
      {error ? <p role="alert" className="lecture-load">{error}　<button onClick={()=>switchView('merged')}>返回融合图</button></p> :
        !graph || !layout ? <p className="lecture-load">正在读取当前来源图谱…</p> : full ?
          <div className="lecture-full-plot"><Atlas graph={graph} center="" network pick={id=>pick('concept',id)}
            inspect={edge=>pick('relation',edge.id)} notes={meta.trial_notes}
            focusNode={selection?.kind==='concept'?selection.id:undefined} focusEdge={selection?.kind==='relation'?selection.id:undefined}/></div> :
          <LectureCanvas layout={layout} graph={graph} selected={selection} select={pick}/>}
      <div className="lecture-map-footer">
        {layout && !selection && !full && layout.nodes.some(n=>n.concept_id===layout.start_id) ? <div className="lecture-start">
          <button onClick={()=>pick('concept',layout.start_id)}>从{layout.nodes.find(n=>n.concept_id===layout.start_id)?.display}开始 →</button><span>{layout.question}</span>
        </div> : <small>{selection && !full && !selectedInMap ? '当前选中项在完整图谱中。' : full?'滚轮缩放 · 拖动节点 · 点线查看依据':'沿连线继续阅读'}</small>}
        <small>已发布 {graph?.nodes.length ?? all.nodes.length} 个知识点 · {graph?.edges.length ?? all.edges.length} 条关系{trialFlags>0?' · '+trialFlags+' 条待复核':''}{meta.coverage.ppt!=='complete'||meta.coverage.sub!=='complete'?' · 资料部分覆盖':''}</small>
      </div>
      {selectionVisible && selection && layout && graph && <div ref={panel} className="lecture-reading-anchor">
        <ReadingPanel key={selection.kind+selection.id+view} reading={reading.data} error={reading.error} selection={selection}
          graph={graph} layout={layout} meta={meta} view={view} related={related}
          pick={pick} setProof={index=>setState({...state,selection:{...selection,proofIndex:index}})} back={back} overview={overview} openSource={openSource}/>
      </div>}
    </section>
    <footer className="lecture-other"><a href={url('/learn',{...params,...originParams(query),layout:'classic',concept_id:selection?.kind==='concept'?selection.id:''})}>学习记录与原探索页 ↗</a></footer>
    {source && <SourceDialog key={source.item.evidence_id} item={source.item} params={source.params} close={closeSource}/>}
  </main>
}
