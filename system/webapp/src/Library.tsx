import { useState } from 'react'
import { Atlas } from './Atlas'
import { PilotLink } from './Pilots'
import { courseName, pin, sources, types, url, useData, type Edge, type Meta } from './api'
import './library.css'

type Subject = {
  id: string; name: string; chapters: Record<string, string>; nodes: number; edges: number
  coverage: Record<string, string[]>
}
export type Catalog = { version: string; courses: Subject[] }
type Note = { source: string; chapter: string; text: string }
type Item = { name: string; names: string[]; degree: number }
type Point = Item & { id: string; x: number; y: number; roles: Record<string,string>; notes: Note[] }
type Diagram = { nodes: Point[]; edges: (Edge & {notes: Note[]})[]; directory: Item[]; neighbours: number }

const archivePath = (v: string, c: string) => '/api/archive/' + v + '/' + c

function Preview({ subject, version }: { subject: Subject; version: string }) {
  const { data } = useData<Diagram>(archivePath(version, subject.id))
  if (!data) return null
  const points = new Map(data.nodes.map(n => [n.id,n]))
  return <svg viewBox="-360 -330 720 660" aria-hidden="true">
    {data.edges.map(e => {
      const a = points.get(e.key[0])!, b = points.get(e.key[2])!
      return <line key={e.id} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="currentColor" strokeOpacity=".38" strokeWidth="3" />
    })}
    {data.nodes.map(n => <circle key={n.id} cx={n.x} cy={n.y} r={Math.min(23, 5+n.degree*1.3)}
       fill="currentColor" stroke="#fff" strokeWidth="2" />)}
  </svg>
}

export function Library({ catalog, materials, releases, flagged }: {
  catalog: Catalog; materials: boolean; releases: Meta[]; flagged: Meta[]
}) {
  const book = useData<{course_id: string; chapter_id: string; lectures: number; pages: unknown[]}>(materials ? '/api/materials' : null).data
  return <main className="library">
    <div className="shelfHeading"><h1>我的课程</h1><a href="/health">环境检查 ↗</a></div>
    {catalog.courses.length > 0 && <>
      <p>浏览 MVP 历史图谱。节点和联系按旧版展示文件统计，不计入本次实验。</p>
      <div className="shelves">{catalog.courses.map(s => {
        const link = (chapter = '') => url('/archive', {course:s.id, chapter})
        const missing = Object.keys(s.chapters).length - s.coverage.sub.length
        return <article key={s.id} className="subject">
          <div className="subjectTop">
            <div className="subjectTitle">
              <span>MVP 历史图谱</span>
              <h2><a href={link()}>{s.name}</a></h2>
              <div className="subjectNumbers">
                <div><b>{s.nodes}</b> 知识点</div><div><b>{s.edges}</b> 关系</div>
              </div>
            </div>
            <Preview subject={s} version={catalog.version}/>
          </div>
          <div className="chapterLinks">{Object.entries(s.chapters).map(([id,title]) =>
            <a key={id} href={link(id)}>{title}</a>)}</div>
          <footer>
            <small>{missing ? missing + ' 个单元暂无字幕图' : '各单元均有课件图和字幕图'}</small>
            <a href={link()} className="openMap">进入总览 →</a>
          </footer>
        </article>
      })}</div>
    </>}
    <h2 className="shelfLabel">课程资料与学习版本</h2>
    <PilotLink />
    {book && book.pages && <a href="/materials" className="libraryRow">
      <span>原件</span><strong>{courseName(book)}　{book.chapter_id === 'chapter:ds:ch05' ? '第 5 章 · 查找' : book.chapter_id}</strong>
      <small>{book.pages.length} 页课件 · {book.lectures} 讲字幕</small><b>查阅资料 →</b>
    </a>}
    {releases.map(r => <a className="libraryRow" key={r.release_id} href={url('/learn',pin(r))}>
      <span>{r.purpose === 'trial' ? '试跑' : r.purpose === 'learning' ? '学习' : '实验'}</span>
      <strong>{courseName(r)}　{r.scope_id.endsWith('demo') ? '合成样例' : r.chapters.join() === 'chapter:ds:ch05' ? '第 5 章 · 查找' : r.release_id.slice(-6)}</strong>
      <small>{r.chunk_count} 个片段 · {Object.keys(r.trial_notes).length ? Object.keys(r.trial_notes).length + ' 条关系待复核' : r.chapters.length + ' 个章节'}</small><b>查看图谱 →</b>
    </a>)}
    {flagged.map(r => <a className="libraryRow" key={r.release_id} href={url('/learn',pin(r))}>
      <span>历史</span><strong>{courseName(r)}　原始试跑图</strong>
      <small>{r.chunk_count} 个片段 · {Object.keys(r.trial_notes).length} 条关系待复核</small><b>查看疑点 →</b>
    </a>)}
  </main>
}

function Notes({ notes, subject }: { notes: Note[]; subject: Subject }) {
  return <>{notes.map((note,i) => <div key={i} className="archiveNote">
    <small>{sources[note.source]} · {subject.chapters[note.chapter]}</small>
    <p>{note.text || '旧版未记录说明'}</p>
  </div>)}</>
}

export function Archive({ catalog }: { catalog: Catalog }) {
  const query = new URLSearchParams(location.search)
  const subject = catalog.courses.find(c => c.id === query.get('course')) || (!query.has('course') && catalog.courses[0])
  if (!subject) return <main className="reader">找不到这门历史课程。<a href="/">返回课程</a></main>
  return <Explorer subject={subject} catalog={catalog} initial={query.get('chapter') || ''}/>
}

function Explorer({ subject, catalog, initial }: { subject: Subject; catalog: Catalog; initial: string }) {
  const [selection, set] = useState({chapter:initial, view:'merged', kind:'', scope:'core', focus:'', expand:''})
  const [q, search] = useState('')
  const [selected, selectEdge] = useState('')
  const {chapter, view, kind, scope, focus, expand} = selection
  const { data, error } = useData<Diagram>(url(archivePath(catalog.version,subject.id), selection))
  const change = (patch: Partial<typeof selection>) => {
    selectEdge('')
    set({...selection,focus:'',expand:'',...patch})
  }
  const pick = (name:string) => change({focus:name})
  const edge = data?.edges.find(e => e.id === selected)
  const point = data?.nodes.find(n => n.id === focus)
  const matches = data?.directory.filter(n => n.names.some(a => a.toLowerCase().includes(q.toLowerCase().trim())))
  const missing = chapter && view !== 'merged' && !subject.coverage[view].includes(chapter)
  return <main className="archive">
    <section className="mapFilters">
      <a href="/">‹ 课程</a>
      <select aria-label="历史课程" value={subject.id} onChange={e=>location.assign(url('/archive',{course:e.target.value}))}>
        {catalog.courses.map(c=><option value={c.id} key={c.id}>{c.name}</option>)}
      </select>
      <select aria-label="图谱章节" value={chapter} onChange={e=>change({chapter:e.target.value})}>
        <option value="">全部章节</option>
        {Object.entries(subject.chapters).map(([id,title])=><option key={id} value={id}>{title}</option>)}
      </select>
      <div className="mapGroup">{['merged','ppt','sub'].map(v=><button key={v} aria-pressed={view===v}
        onClick={()=>change({view:v})}>{sources[v]}</button>)}</div>
      <select aria-label="关系类型" value={kind} onChange={e=>change({kind:e.target.value})}>
        <option value="">全部关系</option>
        {Object.entries(types).map(([id,t])=><option key={id} value={id}>{t}</option>)}
      </select>
      <span className="archiveTag">MVP 历史图谱</span>
    </section>
    <div className="mapLayout">
      <section className="mapPanel">
        <div className="mapBar">
          <div className="mapGroup">
            <button aria-pressed={!focus && scope==='core'} onClick={()=>change({scope:'core'})}>核心 Top 80</button>
            <button aria-pressed={!focus && scope==='full'} onClick={()=>change({scope:'full'})}>完整图谱</button>
          </div>
          {focus && <button onClick={()=>change({})}>退出聚焦</button>}
          {data && <small>{data.nodes.length} 个知识点 · {data.edges.length} 条关系</small>}
        </div>
        {error ? <p>{error}　<a href={url('/archive',{course:subject.id})}>重置筛选</a></p> :
          !data ? <p>正在读取图谱…</p> : missing ? <p>历史资料中，该单元暂无{sources[view]}图。请选择其他来源。</p> :
          <Atlas graph={data} center={focus} pick={pick} selected={selected} inspect={e=>selectEdge(e.id)} />}
        <div className="mapKey"><span>课件</span><span>字幕</span><span>双源</span><small>滚轮缩放 · 拖动节点 · 点选连线</small></div>
      </section>
      <aside className="mapList">
        {edge ? <>
          <button onClick={()=>selectEdge('')}>‹ 返回</button>
          <h3>历史关系说明</h3>
          <button onClick={()=>pick(edge.key[0])}>{edge.key[0]}</button> {types[edge.key[1]]} <button onClick={()=>pick(edge.key[2])}>{edge.key[2]}</button>
          <Notes notes={edge.notes} subject={subject}/>
        </> : point && data ? <>
          <button onClick={()=>change({})}>‹ 返回总览</button>
          <h2>{point.name}</h2>
          <Notes notes={point.notes} subject={subject}/>
          <h3>相邻知识点 · {data.neighbours}</h3>
          {data.neighbours>8 && <button onClick={()=>change({focus,expand:expand?'':'1'})}>{expand?'收起':'展开全部邻居'}</button>}
          {data.edges.map(e=><button className="mapLink" key={e.id} onClick={()=>selectEdge(e.id)}>
            {e.key[0]} · {types[e.key[1]]} · {e.key[2]}</button>)}
        </> : <>
          <h2>知识点目录</h2>
          <input type="search" placeholder="搜索名称或别名" aria-label="搜索历史知识点" value={q} onChange={e=>search(e.target.value)} />
          <p><small>当前范围共 {matches?.length ?? 0} 项 · 右侧为关联数</small></p>
          {matches?.map(n=><button key={n.name} className="mapLink" onClick={()=>pick(n.name)}>{n.name}<small>{n.degree}</small></button>)}
        </>}
      </aside>
    </div>
    <small>旧版记录仅供浏览，尚未按本期规则核验。点击目录或节点可查看邻域。</small>
  </main>
}
