import { useState, useRef, useEffect } from 'react'
import { Atlas, Chapters } from './Atlas'
import {
  pin,
  url,
  types,
  sources,
  useData,
  chapterName,
  type Meta,
  type View,
  type Graph,
  type Concept,
  type Edge,
  type Detail,
  type Params,
} from './api'
import { Original, EdgeInfo } from './Sources'
import { Notebook, Migration, keyFor, loadNotes, type Notes } from './Notes'
import { originParams, recordSelection, replaceNavigation } from './navigation'

type Hit = Concept & {
  match: 'name' | 'alias' | 'mention'
  locations: { text: string; source: string; spans: { page_no?: number; start_ms?: number }[] }[]
}
type Selection = {
  id: string
  view: View
  compare: boolean
  chapter: string
  kind: string
  state: string
  expanded: boolean
  edge?: Edge
}
function Comparison({
  meta,
  view,
  s,
  pick,
  inspect,
  network,
}: {
  meta: Meta
  view: View
  s: Selection
  pick: (id: string) => void
  inspect: (e: Edge) => void
  network: boolean
}) {
  const p = { ...pin(meta, view), chapter: s.chapter, relation_type: s.kind, source_state: s.state }
  const { data, error } = useData<Graph>(url('/api/graph', { ...p, concept_id: s.id, neighbours: s.expanded ? '10000' : '8' }))
  const missing = s.id && error?.includes('不存在')
  return (
    <div className="half">
      <h3>{sources[view]}</h3>
      {missing ? (
        <p className="empty">
          {meta.coverage[view] === 'complete' ? '当前筛选未检出' : '资料不完整，无法判断'}
        </p>
      ) : (
        data ? <Atlas graph={data} center={s.id} pick={pick} inspect={inspect} notes={meta.trial_notes}
          branches={!network} network={network} /> : error || '加载中…'
      )}
    </div>
  )
}
function RelationList({
  id,
  p,
  names,
  inspect,
}: {
  id: string
  p: Params
  names: Params
  inspect: (e: Edge) => void
}) {
  const [cursor, set] = useState('')
  const { data, error } = useData<{ items: Edge[]; next_cursor: string | null }>(
    url('/api/concepts/' + id + '/relations', { ...p, cursor }),
  )
  return (
    <>
      {error}
      {data?.items.map((e) => (
        <button className="linkRow" key={e.id} onClick={() => inspect(e)}>
          {names[e.key[0]]} · {types[e.key[1]]} · {names[e.key[2]]}
          {e.conflicts.length > 0 ? '（有分歧）' : ''} ↗
        </button>
      ))}
      {cursor && <button onClick={() => set('')}>首页</button>}
      {data?.next_cursor && <button onClick={() => set(data.next_cursor!)}>下一页</button>}
    </>
  )
}
export function Learn({ meta, all }: { meta: Meta; all: Graph }) {
  const query = new URLSearchParams(location.search)
  const initial: Selection = {
    id: query.get('concept_id') || '',
    view: query.get('view') === 'sub' && meta.views.sub ? 'sub' : query.get('view') === 'ppt' && meta.views.ppt ? 'ppt' : 'merged',
    compare: false,
    chapter: meta.chapters.includes(query.get('chapter')||'') ? query.get('chapter')! : '',
    kind: '',
    state: '',
    expanded: false,
    edge: all.edges.find(e=>e.id===query.get('relation_id')),
  }
  const [s, set] = useState(initial)
  const [q, search] = useState('')
  const [directory, show] = useState(false)
  const [network, setNetwork] = useState(false)
  const [mobile, open] = useState(false)
  const [notes, write] = useState(() => loadNotes(meta))
  const [notice, status] = useState('')
  const panel = useRef<HTMLElement>(null)
  const stack = useRef<{ selection: Selection; scroll: number; focus: HTMLElement }[]>([])
  useEffect(()=>{
    const selection=s.edge?{kind:'relation' as const,id:s.edge.id}:s.id?{kind:'concept' as const,id:s.id}:null
    replaceNavigation(url('/learn',{...recordSelection(new URLSearchParams(location.search),meta,s.view,false,selection),layout:'classic',chapter:s.chapter}))
  },[meta,s.view,s.id,s.edge?.id,s.chapter])
  const change = (patch: Partial<Selection>) => {
    stack.current.push({
      selection: s,
      scroll: panel.current?.scrollTop || 0,
      focus: document.activeElement as HTMLElement,
    })
    set({ ...s, edge: undefined, expanded: false, ...patch })
    if (panel.current) panel.current.scrollTop = 0
  }
  const back = () => {
    const last = stack.current.pop()
    if (last) {
      set(last.selection)
      requestAnimationFrame(() => {
        if (panel.current) panel.current.scrollTop = last.scroll
        last.focus?.focus()
      })
    } else set({ ...initial, id: '' })
    open(false)
  }
  const pick = (id: string) => {
    change({ id })
    show(false)
    open(true)
  }
  const inspect = (edge: Edge) => {
    change({ edge })
    open(true)
  }
  const save = (next: Notes) => {
    try {
      localStorage.setItem(keyFor(meta.course_id), JSON.stringify(next))
      write(next)
      status('')
    } catch {
      status('本地存储不可用，未能保存。')
    }
  }
  const p = { ...pin(meta, s.view), chapter: s.chapter, relation_type: s.kind, source_state: s.state }
  const params = { ...p, concept_id: s.id, neighbours: s.expanded ? '10000' : '8' }
  const graph = useData<Graph>(url('/api/graph', params))
  const catalog = useData<Graph>(url('/api/graph', p))
  const detail = useData<Detail>(s.id ? url('/api/concepts/' + s.id, p) : null)
  const [cursor, page] = useState('')
  const hits = useData<{ items: Hit[]; next_cursor: string | null }>(
    q ? url('/api/search', { ...pin(meta, s.view), chapter: s.chapter, q, cursor }) : null,
  )
  const g = graph.data,
    d = detail.data
  const names = Object.fromEntries(all.nodes.map((n) => [n.id, n.name]))
  const list = (catalog.data?.nodes || []).filter(
    (n) => n.explained && (!s.chapter || n.chapter === s.chapter),
  )
  const linked = (catalog.data?.nodes || []).filter((n) => !n.explained)
  const switchView = (view: View, compare = false) => {
    const node = all.nodes.find((n) => n.id === s.id)
    change({ view, compare, id: view === 'merged' || node?.roles[view] ? s.id : '' })
    page('')
  }
  useEffect(() => {
    const close = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        open(false)
        show(false)
      }
    }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [])
  const row = (n: Concept) => (
    <button key={n.id} className={'topic ' + (s.id === n.id ? 'active' : '')} onClick={() => pick(n.id)}>
      <i className={'dot level' + (notes[n.id]?.level || 0)} />
      {n.name}
      <span>›</span>
    </button>
  )
  const err = graph.error || detail.error || hits.error
  return (
    <main className={'workspace ' + (directory ? 'directory ' : '') + (mobile ? 'opened' : '')}>
      <aside className="side">
        <div className="section-title">
          <h3>课程目录</h3>
          <button className="collapse" onClick={() => show(false)}>
            关闭
          </button>
        </div>
        <input
          type="search"
          aria-label="搜索知识点"
          value={q}
          onChange={(e) => {
            search(e.target.value)
            page('')
          }}
          placeholder="搜索名称、别名或提及"
        />
        <select
          aria-label="章节"
          value={s.chapter}
          onChange={(e) => {
            change({ chapter: e.target.value, id: '' })
            page('')
          }}
        >
          <option value="">全部章节</option>
          {meta.chapters.map((c) => (
            <option value={c} key={c}>
              {chapterName(c)}
            </option>
          ))}
        </select>
        {q ? (
          <>
            {hits.data?.items.map((n, i) => (
              <div key={i}>
                <small>{{ name: '标准名', alias: '别名', mention: '原文提及' }[n.match]}</small>
                {n.id ? row(n) : <b>{n.name}</b>}
                {n.locations.map((l, j) => (
                  <details key={j}>
                    <summary>
                      {sources[l.source]} ·{' '}
                      {l.spans[0]?.page_no
                        ? '第 ' + l.spans[0].page_no + ' 页'
                        : (l.spans[0]?.start_ms || 0) / 1000 + ' 秒'}
                    </summary>
                    {l.text}
                  </details>
                ))}
              </div>
            ))}
            {!hits.data?.items.length && <p>未找到匹配，请尝试别名或缩短关键词。</p>}
            {cursor && <button onClick={() => page('')}>首页</button>}
            {hits.data?.next_cursor && <button onClick={() => page(hits.data!.next_cursor!)}>下一页</button>}
          </>
        ) : (
          <>
            <h4>主讲知识点 · {list.length}</h4>
            {list.map(row)}
            <p className="progressText">
              已会 {list.filter((n) => notes[n.id]?.level === 2).length} / {list.length}
            </p>
            {!!linked.length && (
              <details>
                <summary>仅引用 · {linked.length}</summary>
                {linked.map(row)}
              </details>
            )}
          </>
        )}
        <Migration meta={meta} nodes={all.nodes} notes={notes} save={save} />
        <a className="system" href="/health">
          环境检查 ↗
        </a>
      </aside>
      <section className="canvas">
        <div className="toolbar">
          <button className="collapse" onClick={() => show(true)}>
            目录
          </button>
          <div className="switch">
            {(['merged', 'ppt', 'sub'] as View[]).map((v) => (
              <button
                key={v}
                disabled={!meta.views[v]}
                aria-pressed={s.view === v && !s.compare}
                onClick={() => switchView(v)}
              >
                {sources[v]}
              </button>
            ))}
            <button
              disabled={!meta.views.ppt || !meta.views.sub}
              aria-pressed={s.compare}
              onClick={() => switchView('merged', true)}
            >
              对照
            </button>
          </div>
          <select aria-label="关系类型" value={s.kind} onChange={(e) => change({ kind: e.target.value })}>
            <option value="">全部关系</option>
            {Object.entries(types).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          {!!meta.comparison_ids.length && (
            <select aria-label="来源状态" value={s.state} onChange={(e) => change({ state: e.target.value })}>
              <option value="">全部来源</option>
              {['shared', 'ppt_only', 'subtitle_only_candidate'].map((k) => (
                <option key={k} value={k}>
                  {sources[k]}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="canvasTitle">
          <div>
            {(s.id || s.edge || stack.current.length > 0) && <button onClick={back}>← 返回</button>}
            <strong>
              {s.id ? names[s.id] + '的联系' : s.chapter ? chapterName(s.chapter) : '课程图谱'}
            </strong>
          </div>
          {g && (
            <small>
              {g.nodes.length} 个节点　{g.total} 条关系
            </small>
          )}
          <button className="narrow" onClick={() => open(true)}>
            详情
          </button>
        </div>
        {notice && <p role="alert">{notice}</p>}
        {err ? (
          <p role="alert">
            {err} <button onClick={() => change({ id: '', view: 'merged' })}>回到融合图</button>
          </p>
        ) : s.compare ? (
          <div className="comparison">
            {(['ppt', 'sub'] as View[]).map((v) => (
              <Comparison key={v} meta={meta} view={v} s={s} pick={pick} inspect={inspect} network={network} />
            ))}
          </div>
        ) : g ? (
          <Atlas graph={g} center={s.id} pick={pick} inspect={inspect} selected={s.edge?.id}
            notes={meta.trial_notes} branches={!network} network={network} />
        ) : (
          <p>加载课程图谱…</p>
        )}
        {g?.truncated && (
          <button className="expand" onClick={() => set({ ...s, expanded: true })}>
            展开其余 {g.neighbour_total - g.nodes.length + 1} 个邻居
          </button>
        )}
        <div className="legend">
          <span>课件</span>
          <span>字幕</span>
          <span>双来源</span>
          {!!meta.comparison_ids.length && <span>字幕独有候选</span>}
          {g?.edges.some(e => meta.trial_notes[e.id]) && <span>待复核</span>}
          <button className="layoutToggle" aria-pressed={network} onClick={()=>setNetwork(!network)}>
            {network ? '切换分支图' : '切换网络图'}
          </button>
        </div>
      </section>
      <aside className="panel" ref={panel}>
        <button className="narrow" onClick={() => open(false)}>
          关闭详情
        </button>
        {s.edge ? (
          <>
            <button onClick={back}>← 返回</button>
            {meta.trial_notes[s.edge.id] && <p className="warning"><b>关系待复核　</b>{meta.trial_notes[s.edge.id]}</p>}
            <EdgeInfo edge={s.edge} names={names} p={p} pick={pick} />
          </>
        ) : d ? (
          <section key={s.id + s.view}>
            <small>
              {chapterName(d.node.chapter)} · {d.node.explained ? '课程概念' : '引用知识点'}
            </small>
            <h1>{d.node.name}</h1>
            {d.node.names.length > 1 && <p>也称 {d.node.names.slice(1).join('、')}</p>}
            {d.learning_card.blocks.map((b) => (
              <div className="quote" key={b.evidence_id}>
                <p>{b.text}</p>
                {d.evidence
                  .filter((r) => r.evidence_id === b.evidence_id)
                  .map((r) => (
                    <Original key={r.evidence_id} row={r} p={p} />
                  ))}
              </div>
            ))}
            {!d.learning_card.blocks.length ? (
              <p>
                当前来源仅作引用，尚无独立讲解。
                {s.view !== 'merged' && <button onClick={() => switchView('merged')}>查看融合图</button>}
              </p>
            ) : (
              <small>以上为课程原文，可展开查看完整上下文。</small>
            )}
            {!!d.featured_relations.length && (
              <>
                <h3>重点联系</h3>
                {d.relations
                  .filter((e) => d.featured_relations.includes(e.id))
                  .map((e) => (
                    <button className="linkRow" key={e.id} onClick={() => inspect(e)}>
                      {names[e.key[0]]} · {types[e.key[1]]} · {names[e.key[2]]} ↗
                    </button>
                  ))}
              </>
            )}
            <details>
              <summary>全部联系 · {d.total}</summary>
              <RelationList key={url(s.id, p)} id={s.id} p={p} names={names} inspect={inspect} />
            </details>
            <a className="primary" href={url('/ask', { ...pin(meta, s.view), ...originParams(query),layout:'classic',concept_id: s.id })}>
              围绕这个知识点提问 ↗
            </a>
            <Notebook id={s.id} notes={notes} save={save} />
          </section>
        ) : s.id ? (
          <p>正在读取讲解…</p>
        ) : (
          <>
            <small>学习概览</small>
            <h2>{s.chapter ? chapterName(s.chapter) : '从哪里开始？'}</h2>
            {meta.purpose === 'trial' && !meta.scope_id.endsWith('demo') &&
              <p>本次试跑只覆盖 {meta.chunk_count} 个片段。孤立节点有讲解，但当前范围内没有通过核验的连线。</p>}
            <p>选择目录中的知识点查看讲解，或点击连线核对两端的关系与出处。</p>
            <div className="coverage">
              {(['ppt', 'sub'] as const).map((k) => (
                <div key={k}>
                  {sources[k]} <b>{meta.views[k] ? sources[meta.coverage[k]] : '缺少资料'}</b>
                </div>
              ))}
            </div>
            {!meta.comparison_ids.length && <p>当前资料不满足双源比较条件，暂不标注独有关系。</p>}
            {g?.edges.filter(e => meta.trial_notes[e.id]).map(e =>
              <button key={e.id} className="linkRow orange" onClick={() => inspect(e)}>
                待复核 · {names[e.key[0]]} 与 {names[e.key[2]]} ↗
              </button>
            )}
            <h3>学习主题</h3>
            {list.slice(0, 5).map(row)}
            {!!meta.chapters.length && (
              <details>
                <summary>章节导航</summary>
                <Chapters chapters={meta.chapters} choose={(chapter) => change({ chapter, id: '' })} />
              </details>
            )}
            <details>
              <summary>关系列表 · {g?.total || 0}</summary>
              {g?.edges.map((e) => (
                <button className="linkRow" key={e.id} onClick={() => inspect(e)}>
                  {names[e.key[0]]} · {types[e.key[1]]} · {names[e.key[2]]}
                </button>
              ))}
            </details>
          </>
        )}
      </aside>
    </main>
  )
}
