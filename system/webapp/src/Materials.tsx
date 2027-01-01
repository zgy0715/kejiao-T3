import { useEffect, useState } from 'react'
import { chapterName, courseName, useData, url, type Params } from './api'
import { materialMatches, replaceNavigation } from './navigation'
import './materials.css'

type Entry = { entry_id: string; start_ms: number; end_ms: number; text: string }
type Segment = { date: string | null; ranges: [number, number][]; entries: Entry[] }
type Book = {
  available: true
  version: string
  course_id: string
  chapter_id: string
  lectures: number
  pages: { number: number; text: string; preview: boolean }[]
  segments: Segment[]
}

function time(ms: number) {
  return [Math.floor(ms / 3600000), Math.floor(ms / 60000) % 60, Math.floor(ms / 1000) % 60]
    .map((part) => String(part).padStart(2, '0')).join(':')
}
const label = (s: Segment) => s.ranges.map(([a,b]) => a === b ? a : a + '–' + b).join('、') + ' 页'
const covers = (s: Segment, n: number) => s.ranges.some(([a,b]) => a <= n && n <= b)

function Reader({ book, back }: { book: Book; back: Params }) {
  const { pages, segments } = book
  const [number, setNumber] = useState(segments[0]?.ranges[0][0] ?? 1)
  const [part, setPart] = useState(0)
  const [query, setQuery] = useState('')
  const [failed, setFailed] = useState<number>()
  const term = query.toLowerCase().trim()
  const page = pages[number - 1]
  const selected = segments[part]
  const hits = pages.filter((p) => p.text.toLowerCase().includes(term))
  const entries = segments.map((s) => s.entries.filter((e) => e.text.toLowerCase().includes(term)))
  const total = entries.reduce((a,b) => a + b.length, 0)
  const src = '/api/materials/' + book.version + '/pages/' + number
  const move = (n: number) => {
    setNumber(n)
    const match = segments.findIndex((s) => covers(s, n))
    if (match >= 0 && !covers(selected, n)) setPart(match)
  }
  const choose = (i: number) => {
    setPart(i)
    if (!covers(segments[i], number)) setNumber(segments[i].ranges[0][0])
  }
  const title = (p: Book['pages'][number]) => p.number + ' · ' + (p.text.trim().split('\n')[0].slice(0, 24) || '图示')
  return (
    <main className="materials">
      <div className="bookHead">
        <div>
          <a className="bookBack" href={url('/learn',back)}>← 返回当前章节学习</a>
          <small>{courseName(book)}　/　{chapterName(book.chapter_id)}</small>
          <h1>{book.chapter_id === 'chapter:ds:ch05' ? '查找' : '章节资料'} <span>本地原件</span></h1>
          <small>{pages.length} 页课件　·　{book.lectures} 讲字幕　·　教学范围待核，不计入实验统计</small>
        </div>
        <div className="bookSearch">
          <input type="search" aria-label="搜索课件和字幕" placeholder="搜索本章课件和字幕" value={query}
            onChange={(e) => setQuery(e.target.value)} />
          {term && <small role="status">全章匹配 {hits.length} 页课件、{total} 条字幕</small>}
        </div>
      </div>
      <div className="bookGrid">
        <section className="slidesPanel">
          <div className="slideTools">
            <button onClick={() => move(number-1)} disabled={number === 1}>上一页</button>
            <select value={number} aria-label="跳转课件页" onChange={(e) => move(Number(e.target.value))}>
              {pages.map((p) => <option key={p.number} value={p.number}>{title(p)}</option>)}
            </select>
            <button onClick={() => move(number+1)} disabled={number === pages.length}>下一页</button>
          </div>
          {term && <div className="pageHits">{hits.length ? hits.map((p) =>
            <button key={p.number} title={title(p)} className={number === p.number ? 'active' : ''}
              onClick={() => move(p.number)}>第 {p.number} 页</button>) : '课件文字无匹配'}</div>}
          {page.preview && failed !== number ?
            <a href={src} target="_blank" rel="noreferrer" title="打开原尺寸图片">
              <img key={number} src={src} onError={() => setFailed(number)} alt={'课件原页 ' + number} />
            </a> :
            <div className="plainSlide"><small>原页不可用，显示提取文字</small><p>{page.text || '暂无文字'}</p></div>}
          <div className="slideNote"><b>{number} / {pages.length}</b>
            <small>{selected && covers(selected, number) ? '当前页在所选讲段候选范围内，未逐句对齐' : '当前页暂无对应讲段'}</small>
          </div>
        </section>
        <section className="subtitlePanel">
          <div className="parts">
            <h2>课堂字幕</h2>
            <small>时间来自字幕原件，尚未校准视频</small>
            <div>{segments.map((s,i) =>
              <button key={i} aria-pressed={part === i} onClick={() => choose(i)}>
                {s.date || '讲段 ' + (i+1)}<br /><small>{label(s)}{term && ' · ' + entries[i].length + ' 条'}</small>
              </button>)}</div>
          </div>
          {selected && <div className="entryList" key={part + ':' + term}>
            {!entries[part].length && <p>该讲段无匹配，可切换讲段或清空搜索。</p>}
            {entries[part].map((e) => <div className="utterance" key={e.entry_id}>
              <small>{time(e.start_ms)} – {time(e.end_ms)}　·　第 {e.entry_id} 条</small>
              <p>{e.text}</p>
              {term && <details><summary>查看上下文</summary>
                {selected.entries.slice(Math.max(0, selected.entries.indexOf(e)-2), selected.entries.indexOf(e)+3)
                  .map((x) => <p key={x.entry_id}><small>{time(x.start_ms)}　</small>{x.text}</p>)}
              </details>}
            </div>)}
          </div>}
          {!selected && <p>本章尚无配页字幕。</p>}
        </section>
      </div>
    </main>
  )
}

export function Materials({scope,back}:{scope:Params;back:Params}) {
  const { data, error } = useData<Book | { available: false }>('/api/materials')
  const query=new URLSearchParams(scope)
  const matches=!!data?.available&&materialMatches(data,query)
  useEffect(()=>{
    if(data?.available&&matches&&!scope.chapter&&!scope.release_id)
      replaceNavigation(url('/materials',{...scope,course:data.course_id,chapter:data.chapter_id}))
  },[data,matches,scope])
  if(error) return <main className="reader"><h1>课程资料暂时无法读取</h1><p role="alert">{error}</p>
    <button onClick={()=>location.reload()}>重试课程资料</button></main>
  if(!data) return <main className="reader" role="status">正在读取资料…</main>
  if(!data.available||!matches) return <main className="reader">
    <h1>当前课程或章节暂无已登记的资料阅读</h1>
    <p>{scope.course?courseName({course_id:scope.course}):'本机课程'} {scope.chapter?chapterName(scope.chapter):''} 的独立课件与字幕阅读入口尚未登记。</p>
    <p>已发布知识点的原文仍可从相应学习图谱查阅。</p>
    <a href={url('/learn',back)}>← 返回当前课程或章节</a>
    {data.available&&<p><a href={url('/materials',{course:data.course_id,chapter:data.chapter_id})}>查看已登记的{courseName(data)} · {chapterName(data.chapter_id)}资料 →</a></p>}
  </main>
  return <Reader book={data} back={back}/>
}
