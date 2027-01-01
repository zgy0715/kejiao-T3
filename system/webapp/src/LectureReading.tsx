import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { pin, sources, types, url, type Edge, type Graph, type Meta, type Params, type View } from './api'
import { highlightContext, highlightText, proofLocation, subtitleTime, type TextPart } from './lecture-reading'
import type { LectureReading, LessonLayout, ReadingItem, Selection } from './lecture-types'
import { originParams } from './navigation'

const roleNames = {
  explanation: '知识点原文要点', relation: '关系原文依据', reference: '本讲引用原文',
  endpoint: '相邻知识点原文', pending: '待复核原文',
}

function Marked({ parts }: { parts: TextPart[] }) {
  return <>{parts.map((part, i) => part.hit ? <mark key={i}>{part.text}</mark> : <span key={i}>{part.text}</span>)}</>
}

function Quote({ item }: { item: ReadingItem }) {
  return <Marked parts={highlightText(item.quote, item.highlight)} />
}

export function SourceDialog({ item, params, close }: { item: ReadingItem; params: Params; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [nearby, setNearby] = useState(false)
  const pages = [...new Set([...item.page_refs, ...Object.keys(item.asset_pages).map(Number)])].sort((a,b) => a-b)
  const [page, setPage] = useState(item.page_refs[0])
  const [failed, setFailed] = useState<number>()
  const image = item.asset_pages[page] || item.preview_ids[page]
  const media = (id: string) => url('/api/media/' + id, params)
  const matching = item.page_refs.includes(page)
  const rows = highlightContext(item, nearby ? 'nearby' : 'hits')
  const targets = item.targets.filter(target => !item.highlight_spans || item.highlight_spans.some(span=>span.entry_id===target.entry_id))
  const index = pages.indexOf(page)
  useEffect(() => {
    const el = dialog.current!
    el.showModal()
    el.querySelector('button')?.focus()
    return () => { if (el.open) el.close() }
  }, [])
  return createPortal(<dialog className="lesson-source-dialog" ref={dialog} onCancel={e => { e.preventDefault(); close() }}
    aria-labelledby="lesson-original-title">
    <header className="lesson-source-head">
      <div><small>{sources[item.source]} · {proofLocation(item)}</small><h2 id="lesson-original-title">{item.source === 'ppt' ? '课件原页' : '课堂原句'}</h2></div>
      <button onClick={close} className="lesson-action" aria-label="关闭原文，返回图谱">返回图谱 ×</button>
    </header>
    <div className="lesson-source-body">
      <p className="lesson-file">{item.filename}</p>
      {item.source === 'ppt' ? <>
        <div className="lesson-page-tools">
          <button onClick={() => setPage(pages[index-1])} disabled={index<=0}>← 上一页</button>
          <label>第 <select aria-label="跳转课件原页" value={page} onChange={event => setPage(Number(event.target.value))}>
            {pages.map(number => <option key={number}>{number}</option>)}
          </select> 页</label>
          <button onClick={() => setPage(pages[index+1])} disabled={index>=pages.length-1}>下一页 →</button>
          {!matching && <button onClick={() => setPage(item.page_refs[0])}>返回命中页</button>}
          <span className={matching?'lesson-match':'lesson-muted'}>{matching ? '命中原页' : '相邻原页'}</span>
        </div>
        {image && failed!==page ? <a href={media(image)} target="_blank" rel="noreferrer" title="查看原尺寸图片">
          <img className="lesson-original-slide" src={media(image)} key={page} onError={() => setFailed(page)} alt={`课件原页 第 ${page} 页`} />
        </a> : <p className="lesson-muted">该页暂无可用原图预览。</p>}
        <section className="lesson-source-excerpt">
          <h3>原文命中 · {proofLocation(item)}</h3>
          <p><Quote item={item}/></p>
          {item.original_id && <a href={media(item.original_id)}>下载原课件</a>}
        </section>
      </> : <>
        <div className="lesson-subtitle-tools">
          <span className="lesson-match">{proofLocation(item)} · 命中高亮</span>
          <button aria-pressed={nearby} onClick={() => setNearby(!nearby)}>{nearby?'收起前后文':'展开前后文'}</button>
        </div>
        {rows.length ? <div className="lesson-utterances">
          {rows.map(({entry,parts},i) => <article className={'lesson-utterance ' + (parts.some(p=>p.hit)?'has-hit':'')} key={`${entry.entry_id}-${entry.start}-${i}`}>
            <small>第 {entry.entry_id} 条 · {subtitleTime(entry.start_ms || 0,true)}–{subtitleTime(entry.end_ms || 0,true)}</small>
            <p><Marked parts={parts}/></p>
          </article>)}
        </div> : <section className="lesson-source-excerpt"><p><Quote item={item}/></p></section>}
        {!targets.length && <p className="lesson-muted">时间来自字幕原件，当前暂无已校准视频。</p>}
        {targets.map(target => <video key={target.entry_id} controls preload="metadata" src={media(target.video_asset_id)+'#t='+target.play_ms/1000}/>) }
      </>}
    </div>
  </dialog>, document.body)
}

export function ReadingPanel({ reading, error, selection, layout, graph, meta, view, related, pick, setProof, back, overview, openSource }: {
  reading?: LectureReading; error?: string; selection: Selection; layout: LessonLayout; graph: Graph; meta: Meta; view: View
  related: Edge[]; pick: (kind: Selection['kind'], id: string) => void; setProof: (index: number) => void
  back: () => void; overview: () => void; openSource: (item: ReadingItem) => void
}) {
  const [allLinks, expand] = useState(false)
  const context=originParams(new URLSearchParams(location.search))
  const names = new Map(graph.nodes.map(n => [n.id,n.name]))
  for (const n of layout.nodes) names.set(n.concept_id,n.display)
  const labels = new Map(layout.edges.map(e => [e.relation_id,e.label]))
  const named = (id: string) => names.get(id) || id
  const edge = selection.kind==='relation' ? graph.edges.find(e=>e.id===selection.id) : undefined
  const node = selection.kind==='concept' ? graph.nodes.find(n=>n.id===selection.id) : undefined
  const items = reading?.items || []
  const facts = reading?.teaching?.facts || []
  const sections = {summary:'一句话理解',definition:'基本含义',relation:'具体联系',condition:'适用条件',method:'怎样执行',step:'操作步骤',property:'关键性质',example:'课程原例'}
  const index = Math.min(selection.proofIndex, Math.max(0,items.length-1))
  const item = items[index]
  const lead = items.find(i => i.reading_role === (edge ? 'relation' : 'explanation')) || items[0]
  const endpoint = edge ? items.find(i=>i.reading_role==='endpoint') : undefined
  const title = edge ? `${named(edge.key[0])} ${edge.key[1]==='contrasts'?'↔':'→'} ${named(edge.key[2])}` : named(selection.id)
  const focusGroup = layout.nodes.find(n=>n.concept_id===selection.id || n.concept_id===edge?.key[0])?.group
  const tone = layout.groups.find(g=>g.id===focusGroup)?.tone || 'green'
  const scopeUnit=layout.scope_level==='chapter'?'章':'讲'
  const caption = edge ? '连线说明' : (node?.explained ? '知识点讲解' : `本${scopeUnit}引用`)
  return <section className={`lesson-reading tone-${tone}`} aria-label="当前图谱阅读详情" aria-live="polite">
    <div className="lesson-reading-main">
      <div className="lesson-reading-top"><span>{caption}</span><div>
        {item && <button className="lesson-mobile-original" onClick={()=>openSource(item)}>看原文 ↗</button>}
        <button onClick={back}>← 上一步</button><button onClick={overview}>返回整{scopeUnit}</button></div></div>
      <h2>{title}</h2>
      {edge && <span className="lesson-relation-kind">{labels.get(edge.id) || types[edge.key[1]]} · {types[edge.key[1]]}</span>}
      {node && node.names.filter(name=>name!==named(node.id)).length>0 && <small className="lesson-muted">也称 {node.names.filter(name=>name!==named(node.id)).join('、')}</small>}
      {reading?.warning && <p className="lesson-warning">待复核 · {reading.warning}</p>}
      {!!reading?.teaching?.review_count && <p className="lesson-note">{reading.teaching.review_count} 条自动讲解待复核，可查阅原文。</p>}
      {error ? <p role="alert">{error}</p> : !reading ? <p>正在读取已核验的原文…</p> : !lead ?
        <p>{node?.explained ? '当前选择的来源暂无可用讲解原文。' : `本${scopeUnit}仅有名称提及，当前未找到可用的独立讲解或关系原文。`}</p> : <>
        {node && !reading.explained && <p className="lesson-note">该知识点在本{scopeUnit}作为关系端点引用，以下为实际关系原句。</p>}
        {facts.length > 0 ? <div className="lesson-teaching"><small className="lesson-verified">教学讲解 · 独立事实已核验</small>
          {facts.map(fact=><article key={fact.fact_id} className="lesson-fact">
            <div className="lesson-fact-title"><strong>{sections[fact.section]}</strong><small>{sources[fact.source]}</small></div>
            <p>{fact.text}</p>
            {fact.conditions.length > 0 && fact.section !== 'condition' && <small className="lesson-fact-condition">条件 · {fact.conditions.join('；')}</small>}
            <div className="lesson-fact-citations">{fact.citations.map((citation,i)=><button key={citation.evidence_id} className="lesson-fact-citation"
               aria-pressed={index===citation.proof_index} onClick={()=>{setProof(citation.proof_index); if(window.innerWidth<=780 && items[citation.proof_index])openSource(items[citation.proof_index])}}>
              原文 {i+1} ↗</button>)}</div>
          </article>)}
        </div> : <div className="lesson-explanation">
          <small>{roleNames[lead.reading_role]} · {sources[lead.source]}</small>
          <p>{lead.highlight || lead.quote}</p>
          {lead.condition && <p className="lesson-condition">适用条件 · {lead.condition}</p>}
        </div>}
        {!facts.length && endpoint && <div className="lesson-explanation supplemental"><small>端点讲解 · {named(endpoint.owner_id)}</small><p>{endpoint.highlight || endpoint.quote}</p></div>}
      </>}
      {edge ? <div className="lesson-next-links"><small>继续学习</small>{edge.key.filter((_,i)=>i!==1).map(id=><button key={id} onClick={()=>pick('concept',id)}>{named(id)} ↗</button>)}</div> : <>
        {related.length>0 && <div className="lesson-related"><small>沿联系继续学习</small>
          {(allLinks?related:related.slice(0,3)).map(e=>{const other=e.key[0]===node?.id?e.key[2]:e.key[0]; return <div key={e.id}>
            <button onClick={()=>pick('concept',other)}>{named(other)} ↗</button>
            <button className="lesson-text-button" onClick={()=>pick('relation',e.id)}>{meta.trial_notes[e.id]?'待复核':(labels.get(e.id)||types[e.key[1]])} · 看联系</button>
          </div>})}
          {related.length>3 && <button className="lesson-text-button" onClick={()=>expand(!allLinks)}>{allLinks?'收起其他联系':`展开全部 ${related.length} 条联系`}</button>}
        </div>}
        {node && <><a className="lesson-detail-link" href={url('/ask',{...pin(meta,view),...context,concept_id:node.id})}>知识点问答 ↗</a><a className="lesson-detail-link" href={url('/learn',{...pin(meta,view),...context,layout:'classic',concept_id:node.id})}>查看学习卡与笔记 ↗</a></>}
      </>}
    </div>
    <div className="lesson-proof">
      <div className="lesson-proof-head"><strong>原文出处</strong>{item && <span>{sources[item.source]} · {proofLocation(item)}</span>}</div>
      {item ? <>
        <small>{roleNames[item.reading_role]}{item.reading_role==='endpoint'?' · '+named(item.owner_id):''}</small>
        <p className="lesson-quote"><Quote item={item}/></p>
        <div className="lesson-proof-tools">
          <button className="lesson-action" onClick={()=>openSource(item)}>{item.source==='ppt'?'查看课件原页':'定位课堂原句'} ↗</button>
          {items.length>1 && <div className="lesson-proof-pager">
            <button onClick={()=>setProof(index-1)} disabled={index===0} aria-label="上一条依据">←</button>
            <small>{index+1} / {items.length}</small>
            <button onClick={()=>setProof(index+1)} disabled={index===items.length-1} aria-label="下一条依据">→</button>
          </div>}
        </div>
      </> : <p className="lesson-muted">{reading?'当前没有可回查的原文依据。':'正在定位…'}</p>}
    </div>
  </section>
}
