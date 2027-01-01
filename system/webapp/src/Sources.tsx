import { useLayoutEffect, useRef, useState } from 'react'
import { type Proof, type Params, type Edge, type Meta, type View, sources, types, useData, url, pin, courseName } from './api'
import './question.css'

const time = (ms: number) =>
  new Date(ms).toISOString().slice(11, 19) + '.' + String(ms % 1000).padStart(3, '0')
export function Original({ row, p, open = false, highlight }: { row: Proof; p: Params; open?: boolean; highlight?:string }) {
  const media = (id: string) => url('/api/media/' + id, p)
  const start=highlight?row.quote.indexOf(highlight):-1
  return (
    <details className="original" open={open}>
      <summary>
        {sources[row.source]} ·{' '}
        {row.page_refs.length
          ? '第 ' + row.page_refs.join('、') + ' 页'
          : row.time_refs.map((t) => time(t.start_ms)).join('、')}
        {'　'}查看原文
      </summary>
      <small>
        {row.filename}
        {row.condition ? ' · 条件为' + row.condition : ''}
      </small>
      <blockquote>{start>=0&&highlight?<>{row.quote.slice(0,start)}<mark>{highlight}</mark>{row.quote.slice(start+highlight.length)}</>:row.quote}</blockquote>
      <details>
        <summary>上下文</summary>
        {row.context.map((t, i) => (
          <p key={i}>{t.original_text}</p>
        ))}
      </details>
      {row.page_refs.map((page) => (
        <div key={page}>
          {row.preview_ids[page] ? (
            <a href={media(row.preview_ids[page])} target="_blank" rel="noreferrer">
              <img src={media(row.preview_ids[page])} alt={'课件第 ' + page + ' 页'} />
            </a>
          ) : (
            <small>第 {page} 页暂未生成预览</small>
          )}
        </div>
      ))}
      {row.original_id && <a href={media(row.original_id)}>下载原课件</a>}
      {row.time_refs.length > 0 && !row.targets.length && <small>字幕时间 · 视频未关联或尚未校准</small>}
      {row.targets.map((t) => (
        <div key={t.entry_id}>
          <small>{t.lecture} · 提前 2 秒播放</small>
          <video controls preload="metadata" src={media(t.video_asset_id) + '#t=' + t.play_ms / 1000} />
        </div>
      ))}
    </details>
  )
}

export function EdgeInfo({
  edge,
  names,
  p,
  pick,
}: {
  edge: Edge
  names: Params
  p: Params
  pick: (id: string) => void
}) {
  const { data, error } = useData<{ items: Proof[]; review_verdict?: string; review_evidence?: Proof[] }>(url('/api/relations/' + edge.id + '/evidence', p))
  const [a, kind, b] = edge.key
  return (
    <section>
      <small>关系依据</small>
      <h2 className="pair">
        <button onClick={() => pick(a)}>{names[a]}</button> {types[kind]}{' '}
        <button onClick={() => pick(b)}>{names[b]}</button>
      </h2>
      {edge.state && (
        <b className={edge.state === 'subtitle_only_candidate' ? 'orange' : ''}>{sources[edge.state]}</b>
      )}
      {data?.review_verdict==='ppt_support_found' && <p>课件也有依据。原始检出结果保持不变。</p>}
      {data?.review_verdict==='insufficient_evidence' && <p>现有材料不足以确认这条联系是否也出现在课件中。</p>}
      {data?.review_verdict==='ppt_support_not_found' && <p>本次检索的课件文字中未找到支持。</p>}
      {data?.review_evidence?.map(row=><Original key={row.evidence_id} row={row} p={p}/>)}
      {edge.conflicts.length > 0 && <p className="warning">资料中的方向或关系类型存在分歧，请对照原文。</p>}
      {error || data?.items.map((row, i) => <Original key={i} row={row} p={p} open />)}
    </section>
  )
}

type Answer = {
  citations: Proof[]
  facts?: { text: string; evidence_ids: string[]; conditions?: string[]; source?: string; citation_highlights?:Record<string,string> }[]
  fallback_reason: string | null
  status: string
  answer_mode?: string
}
type QuestionPolicy = { available: boolean; limited?: boolean; questions?: string[]; max_cny?: string; replay_only?:boolean }

export function Ask({ id, name, p, aliases = [], meta, availableViews, context = {} }: {
  id: string; name: string; p: Params; aliases?:string[]; meta?:Meta; availableViews: View[]; context?:Params
}) {
  const [question, setQuestion] = useState('')
  const [messages, set] = useState<{ q: string; a: Answer }[]>([])
  const [busy, wait] = useState(false)
  const [error, setError] = useState('')
  const [selected, choose] = useState<{row:number;id:string}>()
  const [showSource, setShowSource] = useState(false)
  const grid=useRef<HTMLDivElement>(null)
  const chat=useRef<HTMLDivElement>(null)
  const source=useRef<HTMLDivElement>(null)
  const sourceBack=useRef<HTMLButtonElement>(null)
  const returnFocus=useRef<HTMLElement|null>(null)
  const followLatest=useRef(false)
  const policy = useData<QuestionPolicy>(url('/api/question/policy',{ ...p, concept_id:id })).data
  const canAI = !!policy?.available && (!policy.limited || !!policy.questions?.includes(question.trim()))
  const selectedAnswer = selected ? messages[selected.row]?.a : messages.at(-1)?.a
  const proof = selectedAnswer?.citations.find(c=>c.evidence_id===selected?.id) || selectedAnswer?.citations[0]
  const highlight=proof?selectedAnswer?.facts?.find(f=>f.citation_highlights?.[proof.evidence_id])?.citation_highlights?.[proof.evidence_id]:undefined
  const lastMode=messages.at(-1)?.a.answer_mode
  useLayoutEffect(()=>{
    const measure=()=>{
      if(!grid.current)return
      const top=grid.current.getBoundingClientRect().top+window.scrollY
      const height=Math.max(340,Math.min(860,Math.floor(window.innerHeight-top-12)))
      grid.current.style.setProperty('--qa-workspace-height',height+'px')
    }
    const observer=new ResizeObserver(measure)
    const heading=document.querySelector('.qaHeading')
    const header=document.querySelector('.top')
    if(heading)observer.observe(heading)
    if(header)observer.observe(header)
    window.addEventListener('resize',measure)
    measure()
    return ()=>{observer.disconnect();window.removeEventListener('resize',measure)}
  },[])

  useLayoutEffect(()=>{
    if(!followLatest.current||!chat.current||!messages.length)return
    followLatest.current=false
    const last=chat.current.querySelector('.qaMessage:last-of-type')
    if(last)chat.current.scrollTop+=last.getBoundingClientRect().top-chat.current.getBoundingClientRect().top-8
  },[messages.length])

  useLayoutEffect(()=>{
    if(source.current)source.current.scrollTop=0
  },[selected?.row,proof?.evidence_id])

  const openEvidence=()=>{
    if(window.innerWidth<=850){
      returnFocus.current=document.activeElement as HTMLElement|null
      setShowSource(true)
      requestAnimationFrame(()=>sourceBack.current?.focus({preventScroll:true}))
    }
  }
  const closeEvidence=()=>{
    setShowSource(false)
    requestAnimationFrame(()=>returnFocus.current?.focus({preventScroll:true}))
  }
  const selectProof = (row:number,eid:string)=>{
    if(busy)followLatest.current=false
    choose({row,id:eid});openEvidence()
  }
  const submit = async(online:boolean)=>{
    if(!question.trim()||busy||(online&&!canAI))return
    followLatest.current=true
    wait(true);setError('')
    try{
      const q=question.trim();const r=await fetch('/api/question',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...p,concept_id:id,question:q,online,history:online&&policy?.limited?[]:messages.slice(-3).map(x=>x.q)})})
      if(!r.ok)throw Error()
      const a=await r.json() as Answer
      set([...messages,{q,a}])
      if(followLatest.current)choose(a.citations[0]?{row:messages.length,id:a.citations[0].evidence_id}:undefined)
      setQuestion('')
    }catch{followLatest.current=false;setError('查询失败，请检查课程版本或重新提交。')}finally{wait(false)}
  }
  const chapter=meta?.chapters[0]?.split(':').at(-1)
  const chapterTitle=({ch04:'树',ch05:'查找',ch06:'排序'} as Record<string,string>)[chapter||'']||chapter||''
  const otherNames=aliases.filter(a=>a!==name)
  return (
    <main className="qaPage">
      <a className="qaBack" href={url('/learn',{...p,...context,concept_id:id})}>← 返回当前知识点图谱</a>
      <div className="qaHeading">
        <div>
          <h1>{name} · 知识点问答</h1>
          <small>{meta?courseName(meta):''} {chapterTitle&&`· ${chapterTitle}`} {otherNames.length>0&&`· 也称 ${otherNames.slice(0,2).join('、')}`}</small>
          {otherNames.length>2&&<details className="qaAliases"><summary>更多别名（{otherNames.length-2}）</summary><small>{otherNames.slice(2).join('、')}</small></details>}
        </div>
        {meta&&<select aria-label="问答来源" value={p.view} onChange={e=>location.assign(url('/ask',{...pin(meta,e.target.value as View),...context,concept_id:id}))}>{availableViews.map(v=><option key={v} value={v}>来源：{v==='merged'?'综合':sources[v]}</option>)}</select>}
      </div>
      <div className={`qaGrid${showSource?' qaViewingSource':''}`} ref={grid}>
        <section className="qaCard qaConversation">
          <div className="qaCardHead">
            <h2>课程问答</h2>
            <span className="qaTag">{lastMode==='online_verified'?'AI 回答已核验':lastMode==='local_verified'?'本地已核验讲解':'课程证据问答'}</span>
            {!!selectedAnswer?.citations.length&&<button className="qaOpenSource" onClick={openEvidence}>引用与原文</button>}
          </div>
        <div className="qaChat" ref={chat} aria-live="polite" tabIndex={0} onScroll={()=>{
          const el=chat.current
          if(busy&&el&&el.clientHeight)followLatest.current=el.scrollHeight-el.clientHeight-el.scrollTop<=24
        }}>
          {messages.length===0&&<div className="qaWelcome"><h3>你想了解「{name}」的什么内容？</h3><p>可以从定义、适用条件、方法步骤或课程原例开始。</p></div>}
          {messages.map(({q,a},i)=><article key={i} className="qaMessage"><div className="qaUser">{q}</div><div className="qaAnswer"><small>{a.answer_mode==='local_verified'?(a.status==='partial'?'部分可答 · 基本方法':'已核验教学事实'):a.answer_mode==='online_verified'?(a.status==='partial'?'AI 部分可答 · 已核验':'AI 回答 · 已核验'):'课程原文检索'}</small>{a.fallback_reason&&<p className="qaFallback">{a.fallback_reason}</p>}
            {a.facts?.map((f,j)=><div key={j} className="qaFact"><p>{f.text}</p>{!!f.conditions?.length&&<small>条件：{f.conditions.join('、')}</small>}<div className="qaRefs">{a.citations.filter(c=>f.evidence_ids.includes(c.evidence_id)).map(c=><button key={c.evidence_id} onClick={()=>selectProof(i,c.evidence_id)}>[{a.citations.indexOf(c)+1}] {sources[c.source]} {c.page_refs.length?'第 '+c.page_refs.join('、')+' 页':time(c.time_refs[0]?.start_ms||0)} ↗</button>)}</div></div>)}
            {!a.facts&&a.citations.map((c,j)=><button className="qaQuoteLink" key={c.evidence_id} onClick={()=>selectProof(i,c.evidence_id)}>[{j+1}] {sources[c.source]} · {c.quote.slice(0,80)}{c.quote.length>80?'…':''} ↗</button>)}</div></article>)}
          <div className="qaSuggestions">{[`${name}是什么？`,`${name}需要什么条件？`,`${name}怎么做？`,`请给出${name}的课程原例`].map(q=><button key={q} onClick={()=>setQuestion(q)}>{q}</button>)}</div>
          {!!policy?.questions?.length&&<div className="qaApproved"><small>已获准的联网验证题</small>{policy.questions.map(q=><button key={q} onClick={()=>setQuestion(q)}>{q}</button>)}</div>}
        </div>
        <form className="qaComposer" onSubmit={e=>{e.preventDefault();void submit(false)}}>
          <textarea aria-label="问题" maxLength={1000} value={question} onChange={e=>setQuestion(e.target.value)} placeholder="继续问当前知识点，例如：为什么每次缩小一半？" rows={2}/>
          <div className="qaSend">
            <small>本地问答 0 元 {policy?.replay_only?' · 已登记 AI 题可免费回放':policy?.available?' · AI 已核验后才展示':policy?' · AI 暂未启用':''}</small>
            <div><button type="button" disabled={!canAI||busy} onClick={()=>void submit(true)} title={policy?.limited?'当前仅支持已批准的验证题':'生成及独立核验'}>{policy?.replay_only?'AI 问答回放':'AI 问答'}</button>
              <button type="submit" className="primary" disabled={busy||!question.trim()}>{busy?'正在处理…':'提问 →'}</button></div>
          </div>
          <p role="status">{error}</p>
        </form>
        </section>
        <section id="qa-source" className="qaCard qaEvidence">
          <div className="qaCardHead">
            <button className="qaMobileBack" ref={sourceBack} onClick={closeEvidence}>← 返回问答</button>
            <h2>引用与原文</h2><small>{selectedAnswer?.citations.length||0} 处依据</small>
          </div>
          <div className="qaSource" ref={source}>{proof?<><Original key={proof.evidence_id} row={proof} p={p} open highlight={highlight}/>
            <div className="qaRefs">{selectedAnswer?.citations.map((c,j)=><button key={c.evidence_id} aria-pressed={c===proof} onClick={()=>{if(busy)followLatest.current=false;choose({row:selected?.row??messages.length-1,id:c.evidence_id})}}>[{j+1}] {sources[c.source]}</button>)}</div>
            </>:<p>选择回答中的引用，查看课件页或课堂字幕原文。</p>}</div>
        </section>
      </div>
      <p className="qaFoot">当前会话绑定课程发布与知识点。更换版本、知识点或来源后开启新会话。</p>
    </main>
  )
}
