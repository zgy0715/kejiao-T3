import { useState, useRef } from 'react'
import { Cover } from './Cover'
import { Atlas } from './Atlas'
import { PilotLink } from './Pilots'
import type { CourseMapCatalog } from './CourseMap'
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
type Group = { id:string; count:number; relations:number; topics:string[]; shared:string[] }
type Diagram = { groups?: Group[]; total_edges?: number;  nodes: Point[]; edges: (Edge & {notes: Note[]})[]; directory: Item[]; neighbours: number }

const archivePath = (v: string, c: string) => '/api/archive/' + v + '/' + c

export function Library({ catalog, courseMaps, materials, releases, flagged }: {
  catalog: Catalog; courseMaps?:CourseMapCatalog; materials: boolean; releases: Meta[]; flagged: Meta[]
}) {
  const book = useData<{course_id: string; chapter_id: string; lectures: number; pages: unknown[]}>(materials ? '/api/materials' : null).data
  return <main className="library">
    <div className="shelfHeading"><h1>我的课程</h1>
      <a href="/health" className="systemLink">环境检查 ↗</a></div>
    {!!courseMaps?.courses.length ? <>
      <p>选择课程，按章节学习，查看知识点与跨章联系。</p>
      <div className="shelves">{courseMaps.courses.map(s=><article className="subject" key={s.id}>
        <div className="subjectTop"><div className="subjectTitle"><span className="eyebrow">正式课程目录</span>
          <h2><a href={url('/course-map',{course:s.id})}>{s.name}</a></h2>
          <div className="subjectNumbers"><div><b>{s.published}</b> / {s.chapters} 章节单元已发布</div></div>
        </div><Cover database={s.id==='db'}/></div>
        <footer><a href={url('/archive',{course:s.id})}>历史图谱</a><a href={url('/course-map',{course:s.id})} className="openMap">知识地图　→</a></footer>
      </article>)}</div>
    </> : catalog.courses.length > 0 && <>
      <p>按章浏览知识点，选择一个概念，查看它与其他知识点的联系。</p>
      <div className="shelves">{catalog.courses.map(s => {
        const link = (chapter = '') => url('/archive', {course:s.id, chapter})
        const missing = Object.keys(s.chapters).length - s.coverage.sub.length
        return <article key={s.id} className="subject">
          <div className="subjectTop">
            <div className="subjectTitle">
              <span className="eyebrow">MVP 历史图谱</span>
              <h2><a href={link()}>{s.name}</a></h2>
              <div className="subjectNumbers">
                <div><b>{s.nodes}</b> 知识点</div><div><b>{s.edges}</b> 关系</div>
              </div>
            </div>
            <Cover database={s.id==='db'}/>
          </div>
          <div className="chapterLinks">{Object.entries(s.chapters).map(([id,title]) =>
            <a key={id} href={link(id)}>{title}</a>)}</div>
          <footer>
            <small>{missing ? missing + ' 个单元暂无字幕图' : '各单元均有课件图和字幕图'}</small>
            <a href={link()} className="openMap">知识地图　→</a>
          </footer>
        </article>
      })}</div>
    </>}
    <h2 className="shelfLabel">学习与核查</h2>
    <div className="resourceList">
    {book && book.pages && <a href={url('/materials',{course:book.course_id,chapter:book.chapter_id})} className="libraryRow">
      <span>原件</span><strong>{courseName(book)}　{book.chapter_id === 'chapter:ds:ch05' ? '第 5 章 · 查找' : book.chapter_id}</strong>
      <small>{book.pages.length} 页课件 · {book.lectures} 讲字幕</small><b>查阅资料 →</b>
    </a>}
    {releases.map(r => <a className="libraryRow" key={r.release_id} href={url('/learn',pin(r))}>
      <span>{r.purpose === 'trial' ? '试跑' : r.purpose === 'learning' ? '学习' : '实验'}</span>
      <strong>{courseName(r)}　{r.scope_id.endsWith('demo') ? '合成样例' : r.chapters.join() === 'chapter:ds:ch05' ? '第 5 章 · 查找' : r.release_id.slice(-6)}</strong>
      <small>{r.chunk_count} 个片段 · {Object.keys(r.trial_notes).length ? Object.keys(r.trial_notes).length + ' 条关系待复核' : r.chapters.length + ' 个章节'}</small><b>查看图谱 →</b>
    </a>)}
    <PilotLink />
    {flagged.map(r => <a className="libraryRow" key={r.release_id} href={url('/learn',pin(r))}>
      <span>历史</span><strong>{courseName(r)}　原始试跑图</strong>
      <small>{r.chunk_count} 个片段 · {Object.keys(r.trial_notes).length} 条关系待复核</small><b>查看疑点 →</b>
    </a>)}
    </div>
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
  const [selection, set] = useState({chapter:initial, view:'merged', kind:'', scope:'overview', focus:'', expand:''})
  const sidebar = useRef<HTMLElement>(null)
  const [q, search] = useState('')
  const [selected, selectEdge] = useState('')
  const {chapter, view, kind, scope, focus, expand} = selection
  const { data, error } = useData<Diagram>(url(archivePath(catalog.version,subject.id), selection))
  const change = (patch: Partial<typeof selection>) => {
    selectEdge('')
    if ('chapter' in patch || 'kind' in patch || 'view' in patch) search('')
    sidebar.current?.scrollTo(0,0)
    set({...selection,focus:'',expand:'',...patch})
  }
  const pick = (name:string) => {
    change({focus:name})
    if (window.innerWidth <= 800) document.querySelector('.mapPanel')?.scrollIntoView()
  }
  const inspect = (id:string) => {
    selectEdge(id)
    sidebar.current?.scrollTo(0,0)
    if (window.innerWidth <= 800) sidebar.current?.scrollIntoView()
  }
  const overview = scope === 'overview' && !focus
  const edge = data?.edges.find(e => e.id === selected)
  const point = data?.nodes.find(n => n.id === focus)
  const matches = data?.directory.filter(n => n.names.some(a => a.toLowerCase().includes(q.toLowerCase().trim())))
  const missing = chapter && view !== 'merged' && !subject.coverage[view].includes(chapter)
  return <main className="archive">
    <section className="mapFilters">
      <a href="/">‹ 我的课程</a>
      <select aria-label="历史课程" value={subject.id} onChange={e=>location.assign(url('/archive',{course:e.target.value}))}>
        {catalog.courses.map(c=><option value={c.id} key={c.id}>{c.name}</option>)}
      </select>
      <select aria-label="图谱章节" value={chapter} onChange={e=>change({chapter:e.target.value,scope:'overview'})}>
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
            <button aria-pressed={overview} onClick={()=>change({scope:'overview'})}>{chapter ? '章节重点' : '章节地图'}</button>
            <button aria-pressed={!focus && scope==='core'} onClick={()=>change({scope:'core'})}>核心 Top 80</button>
            <button aria-pressed={!focus && scope==='full'} onClick={()=>change({scope:'full'})}>完整图谱</button>
          </div>
          {chapter && <button onClick={()=>change({chapter:'',scope:'overview'})}>全部章节</button>}
          {focus && <button onClick={()=>change({})}>退出聚焦</button>}
          {data && <small>{overview ? data.directory.length : data.nodes.length} 个知识点 · {data.total_edges ?? data.edges.length} 条关系
            {overview && chapter && data.total_edges !== data.edges.length && <> · 显示 {data.edges.length} 条重点关系</>}</small>}
        </div>
        {error ? <p>{error}　<a href={url('/archive',{course:subject.id})}>重置筛选</a></p> :
          !data ? <p>正在读取图谱…</p> : missing ? <p>历史资料中，该单元暂无{sources[view]}图。请选择其他来源。</p> :
          !data.directory.length ? <p>当前筛选没有匹配的知识点，请切换来源或关系类型。</p> :
          overview && !chapter ? <ChapterMap groups={data.groups!} subject={subject} open={id=>change({chapter:id})} pick={pick}/> :
          <Atlas graph={data} center={focus} branches={overview} network={!focus && !overview} pick={pick} selected={selected} inspect={e=>inspect(e.id)} />}
        {overview && !chapter ? <div className="mapKey">分支表示章节归属，跨章同名知识点在总数中只计一次。</div> : <div className="mapKey"><span>课件</span><span>字幕</span><span>双源</span><small>{overview || focus ? '点选关系查看说明' : '滚轮缩放 · 拖动节点 · 点选连线'}</small></div>}
      </section>
      <aside className="mapList" ref={sidebar}>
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
          {data.edges.map(e=><button className="mapLink" key={e.id} onClick={()=>inspect(e.id)}>
            {e.key[0]} · {types[e.key[1]]} · {e.key[2]}</button>)}
        </> : <>
          <h2>{chapter ? subject.chapters[chapter] : '知识点目录'}</h2>
          <input type="search" placeholder="搜索名称或别名" aria-label="搜索历史知识点" value={q} onChange={e=>search(e.target.value)} />
          <p><small>当前范围共 {matches?.length ?? 0} 项 · 右侧为关联数</small></p>
          {matches?.map(n=><button key={n.name} className="mapLink" onClick={()=>pick(n.name)}>{n.name}<small>{n.degree}</small></button>)}
        </>}
      </aside>
    </div>
    <small>旧版记录仅供浏览，尚未按本期规则核验。点击目录或节点可查看邻域。</small>
  </main>
}
function ChapterMap({groups,subject,open,pick}:{
  groups:Group[]; subject:Subject; open:(id:string)=>void; pick:(name:string)=>void
}) {
  const shared = [...new Set(groups.flatMap(g=>g.shared))]
  return <div className="chapterMap">
    <div className="mapHeading"><h2>{subject.name}</h2><small>选择章节浏览关系，或点选重点知识点</small></div>
    {groups.map(g=><section key={g.id} className="branch">
      <button className="branchRoot" onClick={()=>open(g.id)}>
        <strong>{subject.chapters[g.id]}　›</strong>
        <span>{g.count} 个知识点 · {g.relations} 条关系</span>
      </button>
      <div className="branchTopics">
        {g.topics.map(name=><button key={name} onClick={()=>pick(name)}>{name}</button>)}
        {!g.count && <small>当前来源或关系类型下暂无记录</small>}
      </div>
    </section>)}
    {!!shared.length && <details className="sharedTopics">
      <summary>跨章同名知识点　{shared.length}</summary>
      {shared.map(n=><button key={n} onClick={()=>pick(n)}>{n}<small>{groups.filter(g=>g.shared.includes(n)).map(g=>subject.chapters[g.id]).join(' · ')}</small></button>)}
    </details>}
  </div>
}
