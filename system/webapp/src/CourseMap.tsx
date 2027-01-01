import { useLayoutEffect, useRef, useState } from 'react'
import { pin, sources, types, url, useData, type Meta, type Proof, type View } from './api'
import { replaceNavigation } from './navigation'
import './course-map.css'

export type CourseMapCatalog = { courses: {id:string; name:string; chapters:number; published:number}[] }
type Status = 'learning' | 'diagnostic' | 'pending'
type Node = { id:string; key:string; name:string; names:string[]; chapter:string; release_id:string; status:Status; explained:boolean }
type Chapter = {
  id:string; title:string; status:Status; ppt_pages:number; subtitle_entries:number; topics:Node[];
  publication:Meta|null; node_count:number; relation_count:number; pending_relations:number;
  links:{id:string; head:string; tail:string; type:string; label:string}[]
}
type Bridge = {
  id:string; relation_id:string; release_id:string; status:'confirmed'|'diagnostic'|'pending';
  type:string; label:string; head:Node; tail:Node; proofs:(Proof & {highlight:string})[];
  facts?:{fact_id:string;text:string;source:string;condition:string;citations:{evidence_id:string;highlight:string}[]}[]
}
type MapData = { course:string; name:string; view:View; version:string; chapters:Chapter[]; directory:Node[];
  bridges:Bridge[]; published_chapters:number; confirmed_bridges:number }
const statuses:Record<Status,string> = {learning:'学习版已发布',diagnostic:'局部诊断已核验',pending:'待构建'}
const bridgeStatus = {confirmed:'正式跨章联系',diagnostic:'局部核验 · 待正式发布',pending:'待跨章复核'}
const sourceName = {merged:'融合图',ppt:'课件图',sub:'字幕图'}
const time = (ms:number) => {
  const sec = Math.floor(ms/1000)
  return [Math.floor(sec/3600),Math.floor(sec/60)%60,sec%60].map(n=>String(n).padStart(2,'0')).join(':')
}
function Highlight({quote,highlight}:{quote:string;highlight:string}) {
  const start=quote.indexOf(highlight)
  if(!highlight||start<0) return <>{quote}</>
  return <>{quote.slice(0,start)}<mark>{highlight}</mark>{quote.slice(start+highlight.length)}</>
}

export function CourseMap({catalog,course}:{catalog:CourseMapCatalog;course:string}) {
  const subject=catalog.courses.find(c=>c.id===course) || (!course && catalog.courses[0])
  if(!subject) return <main className="reader"><h1>课程地图暂不可用</h1><a href="/">返回我的课程</a></main>
  return <MapPage key={subject.id} catalog={catalog} course={subject.id} />
}

function MapPage({catalog,course}:{catalog:CourseMapCatalog;course:string}) {
  const query=new URLSearchParams(location.search)
  const initial=query.get('view')
  const [view,setView]=useState<View>(initial==='ppt'||initial==='sub'?initial:'merged')
  const [selected,setSelected]=useState(query.get('bridge')||'')
  const [focus,setFocus]=useState<Node>()
  const [citation,setCitation]=useState<{bridge:string;index:number;highlight:string}>()
  const [search,setSearch]=useState('')
  const {data,error}=useData<MapData>(url('/api/course-map/'+course,{view}))
  const panel=useRef<HTMLElement>(null)
  const diagram=useRef<HTMLDivElement>(null)
  const [paths,setPaths]=useState<{id:string;d:string;x:number;y:number}[]>([])
  const title=(id:string)=>data?.chapters.find(c=>c.id===id)?.title||id
  const active=data?.bridges.find(b=>b.id===selected)
  const visiblePaths=paths.filter(p=>data?.bridges.some(b=>b.id===p.id))
  const update=(next:View,bridge:string)=>replaceNavigation(url('/course-map',{course,view:next,bridge}))
  const choose=(bridge:Bridge,scroll=true)=>{
    setSelected(bridge.id);setFocus(undefined);setCitation(undefined);setSearch('');update(view,bridge.id)
    if(scroll) requestAnimationFrame(()=>panel.current?.scrollIntoView({block:'start',behavior:'smooth'}))
  }
  const change=(next:View)=>{
    setView(next);setFocus(undefined);setCitation(undefined);setSearch('');update(next,selected)
  }
  const learning=(chapter:Chapter,node?:Node,relation?:string)=>url('/learn',{
    ...pin(chapter.publication!,view),concept_id:node?.id||'',relation_id:relation||'',
    map_course:course,map_bridge:active?.id||'',map_view:view,
  })
  const open=(node:Node)=>{
    const chapter=data?.chapters.find(c=>c.id===node.chapter)
    if(chapter?.publication && node.status==='learning' && chapter.publication.release_id===node.release_id){
      location.assign(learning(chapter,node))
      return
    }
    const related=data?.bridges.find(b=>[b.head.key,b.tail.key].includes(node.key))
    if(related){choose(related);return}
    setFocus(node);setSelected('');setSearch('');update(view,'')
    requestAnimationFrame(()=>panel.current?.scrollIntoView({block:'nearest',behavior:'smooth'}))
  }
  useLayoutEffect(()=>{
    const container=diagram.current
    if(!container||!data)return
    const measure=()=>{
      const bounds=container.getBoundingClientRect()
      const elements=new Map([...container.querySelectorAll<HTMLElement>('[data-map-node]')].map(n=>[n.dataset.mapNode,n]))
      const result=data.bridges.flatMap(b=>{
        const h=elements.get(b.head.key)?.getBoundingClientRect(),t=elements.get(b.tail.key)?.getBoundingClientRect()
        if(!h||!t)return []
        const from=elements.get(b.head.key)!.closest('.course-map-chapter')!.getBoundingClientRect()
        const to=elements.get(b.tail.key)!.closest('.course-map-chapter')!.getBoundingClientRect()
        const x1=h.x+h.width/2-bounds.x,x2=t.x+t.width/2-bounds.x
        const sameRow=Math.abs(from.y-to.y)<20
        if(sameRow){
          const y1=h.y-bounds.y,y2=t.y-bounds.y,y=Math.min(y1,y2)-9
          const x=(Math.min(from.right,to.right)+Math.max(from.left,to.left))/2-bounds.x
          return [{id:b.id,d:'M '+x1+' '+y1+' V '+y+' H '+x2+' V '+y2,x,y}]
        }
        const down=from.y<to.y
        const y1=(down?h.bottom:h.top)-bounds.y,y2=(down?t.top:t.bottom)-bounds.y
        const y=(down?from.bottom+to.top:to.bottom+from.top)/2-bounds.y
        const x=(x1+x2)/2
        return [{id:b.id,d:'M '+x1+' '+y1+' C '+x1+' '+y+', '+x2+' '+y+', '+x2+' '+y2,x,y}]
      })
      setPaths(result)
    }
    measure()
    const observer=new ResizeObserver(measure)
    observer.observe(container)
    container.querySelectorAll('.course-map-chapter').forEach(el=>observer.observe(el))
    return ()=>observer.disconnect()
  },[data])
  const matches=search.trim()&&data?data.directory.filter(n=>n.names.some(s=>s.toLowerCase().includes(search.trim().toLowerCase()))).slice(0,10):[]
  return <main className="course-map">
    <div className="course-map-controls">
      <a href="/">‹ 我的课程</a>
      <select aria-label="选择课程" value={course} onChange={e=>location.assign(url('/course-map',{course:e.target.value}))}>
        {catalog.courses.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}
      </select>
      <div className="course-map-tabs" aria-label="来源">
        {(Object.keys(sourceName) as View[]).map(v=><button key={v} aria-pressed={v===view} onClick={()=>change(v)}>{sourceName[v]}</button>)}
      </div>
      <div className="course-map-search">
        <input type="search" aria-label="搜索课程知识点" placeholder="搜索知识点或别名" value={search} onChange={e=>setSearch(e.target.value)}/>
        {search.trim()&&<div className="course-map-results">{matches.length?matches.map(n=><button key={n.key} onClick={()=>open(n)}>
          <strong>{n.name}</strong><span>{title(n.chapter)} · {statuses[n.status]}</span>
        </button>):<p>当前已发布及诊断范围内无匹配</p>}</div>}
      </div>
    </div>
    {error?<div className="course-map-error" role="alert">{error} <a href={url('/course-map',{course,view,bridge:selected})}>重新读取</a></div>:!data?<p role="status">正在读取课程地图…</p>:<>
      <header className="course-map-heading"><div><h1>{data.name} · 全课程知识地图</h1>
        <p>从章节重点进入学习，沿跨章联系理解知识怎样衔接。</p></div>
        <div className="course-map-count"><strong>{data.published_chapters} / {data.chapters.length}</strong> 章节单元已发布 <span>{data.confirmed_bridges} 条正式跨章联系</span></div>
      </header>
      <div className="course-map-legend"><span><i className="cm-formal"/>学习版已发布</span><span><i className="cm-preview"/>局部诊断</span><span><i className="cm-dash"/>待正式发布的跨章联系</span></div>
      <div className="course-map-diagram" ref={diagram}>
        {data.chapters.filter(c=>c.status!=='pending').map(c=><section className={'course-map-chapter cm-'+c.status} data-chapter={c.id} key={c.id}>
          <div className="course-map-chapter-header"><div><h2>{c.title}</h2><span className="course-map-status">{statuses[c.status]}</span></div>
            {c.status==='learning'&&<a href={learning(c)}>查看整章 ›</a>}
          </div>
          <p className="course-map-subtitle">{c.status==='diagnostic'?'局部检出':'当前来源'} {c.node_count} 个知识点 · {c.relation_count} 条关系
            {c.status==='learning'&&c.pending_relations>0&&<> · {c.pending_relations} 条待复核</>}</p>
          <div className="course-map-chips">
            {c.topics.map(n=><button key={n.key} data-map-node={n.key} className={'cm-node '+(n.status==='learning'?'cm-node-learning':'')}
              aria-pressed={focus?.key===n.key||!!active&&[active.head.key,active.tail.key].includes(n.key)} onClick={()=>open(n)}>{n.name}</button>)}
          </div>
          {!!c.links.some(l=>l.label&&l.label!==types[l.type])&&<div className="course-map-local-links">{c.links.filter(l=>l.label&&l.label!==types[l.type]).map(l=><a key={l.id} href={learning(c,undefined,l.id)}>
            {c.topics.find(n=>n.key===l.head)?.name} <span>{l.label} →</span> {c.topics.find(n=>n.key===l.tail)?.name}
          </a>)}</div>}
          {c.status==='diagnostic'&&<small>预览仅覆盖已核验选段，整章待发布。</small>}
          {c.publication&&c.status==='learning'&&<small>课件{sources[c.publication.coverage.ppt]||'待核对'} · 字幕{sources[c.publication.coverage.sub]||'待核对'}</small>}
        </section>)}
        <svg className="course-map-lines" aria-hidden="true"><defs><marker id="cm-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0L7 3.5L0 7Z" fill="#7657a9"/></marker></defs>
          {visiblePaths.map(p=><path key={p.id} d={p.d} fill="none" markerEnd="url(#cm-arrow)" className={(selected===p.id?'cm-line-active ':'')+(data.bridges.find(b=>b.id===p.id)?.status==='confirmed'?'':'cm-line-dashed')}/>)}
        </svg>
        {visiblePaths.map(p=>{const b=data.bridges.find(b=>b.id===p.id)!;return <button key={p.id} className="course-map-bridge-label" aria-pressed={selected===p.id}
          style={{left:p.x,top:p.y}} onClick={()=>choose(b)}>{b.label}</button>})}
      </div>
      {!!data.bridges.length&&<div className="course-map-bridge-list" aria-label="跨章联系">
        {data.bridges.map(b=><button key={b.id} aria-pressed={selected===b.id} onClick={()=>choose(b)}>
          <span>{b.head.name} → {b.tail.name}</span><strong>{b.label}</strong><small>{bridgeStatus[b.status]}</small>
        </button>)}
      </div>}
      <section ref={panel} className="course-map-detail" aria-label="跨章联系说明">
        {active?<><div className="course-map-detail-heading"><div><span className="cm-proof-status">{bridgeStatus[active.status]}</span>
          <h2>{active.head.name} → {active.tail.name}</h2><p>{active.label}</p></div>
          <button onClick={()=>{setSelected('');update(view,'')}}>收起说明 ×</button></div>
          <div className="course-map-endpoints">{[active.head,active.tail].map(n=><div key={n.key}><small>{title(n.chapter)}</small>
            {n.status==='learning'?<button onClick={()=>open(n)}>学习 {n.name} ›</button>:<strong>{n.name} · 局部诊断</strong>}</div>)}</div>
          {!!active.facts?.length&&<><h3>已核验教学讲解</h3>{active.facts.map(f=><article className="course-map-proof" key={f.fact_id}>
            <div><strong>{sources[f.source]}</strong></div><p>{f.text}</p>
            {f.citations.map(c=>{const index=active.proofs.findIndex(p=>p.evidence_id===c.evidence_id&&p.source===f.source&&(p.condition||'')===f.condition)
              return index<0?null:<button key={c.evidence_id} onClick={()=>{
                setCitation({bridge:active.id,index,highlight:c.highlight})
                requestAnimationFrame(()=>document.getElementById('cm-proof-'+index)?.scrollIntoView({block:'center',behavior:'smooth'}))
              }}>查看原文 ↗</button>})}
          </article>)}</>}
          <h3>原文依据</h3>
          {active.proofs.map((p,i)=><article className="course-map-proof" id={'cm-proof-'+i} key={p.evidence_id+'-'+i}>
            <div><strong>{sources[p.source]}</strong> <span>{p.filename}</span>
              {!!p.page_refs?.length&&<b>第 {p.page_refs.join('、')} 页</b>}
              {!!p.time_refs?.length&&<b>{time(p.time_refs[0].start_ms)} – {time(p.time_refs.at(-1)!.end_ms)}</b>}
            </div>
            {p.condition&&<p>适用条件　{p.condition}</p>}
            <blockquote><Highlight quote={p.quote} highlight={citation?.bridge===active.id&&citation.index===i?citation.highlight:p.highlight}/></blockquote>
            {p.original_id&&<a href={url('/api/media/'+p.original_id,{release_id:active.release_id,course,view:p.source})} target="_blank" rel="noreferrer">打开原课件 ↗</a>}
            {Object.entries(p.preview_ids||{}).map(([page,id])=><a key={id} href={url('/api/media/'+id,{release_id:active.release_id,course,view:p.source})} target="_blank" rel="noreferrer">第 {page} 页预览 ↗</a>)}
          </article>)}
        </>:focus?<><h2>{focus.name}</h2><p>{title(focus.chapter)} · 局部诊断知识点，尚无正式教学讲解。</p>
          <button onClick={()=>setFocus(undefined)}>返回地图</button></>:<><h2>跨章联系</h2><p>{data.bridges.length?'点选紫色连线或下方联系，查看具体用法、限定条件和对应原文。':'当前来源暂无已核验跨章联系。'}</p></>}
      </section>
      {data.chapters.some(c=>c.status==='pending')&&<section className="course-map-pending"><h2>其他章节 · 资料已登记，图谱待构建</h2>
        <div>{data.chapters.filter(c=>c.status==='pending').map(c=><article key={c.id}><strong>{c.title}</strong><small>{c.ppt_pages} 页课件 · {c.subtitle_entries?c.subtitle_entries+' 条字幕':'暂无对应字幕'}</small><span>待构建</span></article>)}</div>
      </section>}
      <footer className="course-map-footer"><a href={url('/archive',{course})}>历史 MVP 图谱 ↗</a><a href={url('/materials',{course,view})}>课程资料 →</a></footer>
    </>}
  </main>
}
