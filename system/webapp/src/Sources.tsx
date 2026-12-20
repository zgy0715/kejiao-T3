import { useState } from 'react'
import { type Proof, type Params, type Edge, sources, types, useData, url } from './api'

const time = (ms: number) =>
  new Date(ms).toISOString().slice(11, 19) + '.' + String(ms % 1000).padStart(3, '0')
export function Original({ row, p, open = false }: { row: Proof; p: Params; open?: boolean }) {
  const media = (id: string) => url('/api/media/' + id, p)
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
      <blockquote>{row.quote}</blockquote>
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
  facts?: { text: string; evidence_ids: string[] }[]
  fallback_reason: string | null
  status: string
}
export function Ask({ id, name, p }: { id: string; name: string; p: Params }) {
  const [question, setQuestion] = useState('')
  const [messages, set] = useState<{ q: string; a: Answer }[]>([])
  const [busy, wait] = useState(false)
  const [error, setError] = useState('')
  return (
    <main className="reader">
      <a href={url('/', { ...p, concept_id: id })}>← 返回知识点</a>
      <h1>关于「{name}」的问答</h1>
      <p>本次会话仅使用当前课程版本的资料。切换课程或版本将开始新会话。</p>
      {messages.map(({ q, a }, i) => (
        <section key={i}>
          <h3>{q}</h3>
          {a.status === 'partial' && <small>部分可答</small>}
          {a.fallback_reason && <p>{a.fallback_reason}</p>}
          {a.facts?.map((f, j) => (
            <div key={j}>
              {f.text}
              {a.citations
                .filter((c) => f.evidence_ids.includes(c.evidence_id))
                .map((c) => (
                  <Original key={c.evidence_id} row={c} p={p} />
                ))}
            </div>
          ))}
          {!a.facts && a.citations.map((c) => <Original key={c.evidence_id} row={c} p={p} open />)}
        </section>
      ))}
      <form
        onSubmit={async (e) => {
          e.preventDefault()
          if (!question.trim() || busy) return
          wait(true)
          setError('')
          try {
            const r = await fetch('/api/question', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                ...p,
                concept_id: id,
                question,
                history: messages.slice(-3).map((x) => x.q),
              }),
            })
            if (!r.ok) throw Error()
            set([...messages, { q: question, a: await r.json() }])
            setQuestion('')
          } catch {
            setError('查询失败，请检查课程版本或重新提交。')
          } finally {
            wait(false)
          }
        }}
      >
        <input
          aria-label="问题"
          value={question}
          maxLength={1000}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="输入问题，查阅课程依据"
        />
        <button className="primary" disabled={busy || !question.trim()}>
          {busy ? '正在检索…' : '提问'}
        </button>
      </form>
      <p role="status">{error}</p>
    </main>
  )
}
