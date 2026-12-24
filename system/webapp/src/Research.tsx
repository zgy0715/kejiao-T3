import { useState } from 'react'
import { pin, url, sources, types, useData, type Meta, type Graph, type Params, type Proof } from './api'
import { EdgeInfo } from './Sources'

type Metric = {
  counts: Record<string, number>
  types: Record<string, { count: number }>
  stability: { round_counts: number[] }
  cross: { cross: number; denominator: number; unknown: number }
  containment: { depth: number | null }
  total_degree_mean: number | null
  exclusions: Record<string, number>
  stages: Record<string, number>
  judgments: { completed: number; conflicts: number; support_rate: number | null }
  quality: { completed_chunks: number }
}
type Candidate = {
  id: string
  relation_id: string
  cross_chapter: boolean | null
  review: { verdict: string | null; status: string; review_id: string } | null
  review_evidence: Proof[]
  ppt_exclusions: string[]
}
type Result = {
  version: string
  policy: string
  comparison: { comparison_id: string; metrics: Record<string, number | null> } | null
  statistics: {
    ppt?: Metric
    sub?: Metric
    course_mapping?: {pairs: number; requests: number; attempts: number; same: number; different: number;
      uncertain: number; actual_cny: string; uncertain_cny: string}
    shared: number
    union: number
    subtitle_only: number
    ppt_only: number
    knowledge_intersection: number
    knowledge_union: number
  }
  candidates: Candidate[]
  stable_diff: string[][] | null
  unavailable: string | null
  snapshot: { scope_id: string; mapping_version: string; dataset_version: string }
}
type Run = {
  source_kind: string
  replicate_no: number
  model: string
  prompt_hash: string
  status: string
  request_attempts: number
  run_id: string
}
const verdicts: Params = {
  ppt_support_found: '课件也有依据',
  ppt_support_not_found: '检索范围内未检出支持',
  insufficient_evidence: '证据不足',
  pending: '待复核',
  failed: '复核失败',
}
const ratio = (n: number, d: number) => (d ? ((n / d) * 100).toFixed(1) + '%' : '无分母')
export function Research({ meta, graph }: { meta: Meta; graph: Graph }) {
  const p = pin(meta)
  const { data, error } = useData<Result>(url('/api/insights', p))
  const runs = useData<{ items: Run[] }>(url('/api/runs', p))
  const [filter, set] = useState('')
  const [kind, type] = useState('')
  const [cross, scope] = useState('')
  const [id, select] = useState('')
  if (!data) return <p>{error || '读取研究结果…'}</p>
  const stats = data.statistics
  const candidates = Object.fromEntries(data.candidates.map((c) => [c.relation_id, c]))
  const names = Object.fromEntries(graph.nodes.map((n) => [n.id, n.name]))
  const edges = graph.edges.filter(
    (e) =>
      (!filter || filter === e.state) &&
      (!kind || kind === e.key[1]) &&
      (!cross || String(candidates[e.id]?.cross_chapter) === cross),
  )
  const edge = edges.find((e) => e.id === id)
  const selected = candidates[id]
  const results = data.candidates.map((c) => c.review?.verdict || c.review?.status || 'pending')
  return (
    <main className="research">
      <div className="section-title">
        <h1>双源研究</h1>
        <div className="downloads">
          {Object.entries({ csv: '指标 CSV', candidates: '候选 CSV', json: 'JSON', svg: '图表 SVG' }).map(
            ([format, label]) => (
              <a
                key={format}
                href={url('/api/export', { ...p, format, comparison_id: meta.comparison_ids[0] || '' })}
              >
                {label} ↓
              </a>
            ),
          )}
        </div>
      </div>
      <p>
        {meta.chunk_count} 个片段　·　
        {(['ppt', 'sub'] as const)
          .map((k) => sources[k] + ' ' + (meta.views[k] ? sources[meta.coverage[k]] : '缺失'))
          .join('　')}
        　·　{meta.purpose === 'trial' ? '试跑数据，仅用于功能验证' : '已发布范围'}
      </p>
      {!data.comparison && (
        <p className="warning">
          不可比较 ·{' '}
          {data.unavailable === 'missing_source'
            ? '缺少另一来源'
            : data.unavailable === 'incomplete_coverage'
              ? '资料覆盖不完整'
              : '范围或实验配置不一致'}
          。仅列已完成的来源。
        </p>
      )}
      <div className="researchGrid qualityGrid">
        <section>
          <h3>关系从抽取到发布</h3>
          <p className="muted">各阶段为去重后的关系数，可查看稳定性与语义核验带来的变化。</p>
          <div className="stageLegend"><span>课件</span><span>字幕</span></div>
          {Object.entries({raw:'原始候选',stable:'三轮稳定',located:'原文定位',verified:'语义通过',final:'最终保留'}).map(([stage,label])=>
            <div className="stageRow" key={stage}>
              <strong>{label}</strong>
              <div>{(['ppt','sub'] as const).map(source=>{
                const metric=stats[source]
                return metric ? <div className={'stageBar '+source} key={source}>
                  <i style={{width:100*metric.stages[stage]/Math.max(stats.ppt?.stages.raw || 0,stats.sub?.stages.raw || 0,1)+'%'}}/>
                  <b>{metric.stages[stage]}</b>
                </div> : null
              })}</div>
            </div>)}
        </section>
        <section>
          <h3>语义核验统计</h3>
          {stats.course_mapping && <div className="mappingQuality">
            <small>课程级术语归并</small>
            <strong>{stats.course_mapping.same}<small> / {stats.course_mapping.pairs} 对同义候选确认</small></strong>
            <p>不同义 {stats.course_mapping.different} · 不确定 {stats.course_mapping.uncertain}</p>
            <small>{stats.course_mapping.attempts} 次尝试 · 用量估价 ¥{stats.course_mapping.actual_cny}</small>
          </div>}
          {(['ppt','sub'] as const).map(source => stats[source] && <div className="verifyRow" key={source}>
            <b>{sources[source]}</b>
            <span>{stats[source]!.judgments.completed} 组判断 · {stats[source]!.judgments.conflicts} 组冲突</span>
            <strong>{stats[source]!.judgments.support_rate === null ? '—' : (100*stats[source]!.judgments.support_rate!).toFixed(0)+'%'}</strong>
          </div>)}
          <small>这里的支持比例来自模型判断，教学正确率仍需抽检。</small>
        </section>
      </div>
      <div className="researchGrid">
        <section>
          <h3>分源规模与质量</h3>
          <table>
            <thead>
              <tr>
                {[
                  '来源',
                  '讲解',
                  '引用',
                  '节点',
                  '关系',
                  '平均度',
                  '包含深度',
                  '跨章 / 已知',
                  '归属未知',
                ].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(['ppt', 'sub'] as const).map((k) => {
                const m = stats[k]
                return (
                  m && (
                    <tr key={k}>
                      <td>{sources[k]}</td>
                      {['K', 'R', 'V', 'E'].map((n) => (
                        <td key={n}>{m.counts[n]}</td>
                      ))}
                      <td>{m.total_degree_mean?.toFixed(2) ?? '—'}</td>
                      <td>{m.containment.depth ?? '—'}</td>
                      <td>
                        {m.cross.cross} / {m.cross.denominator}
                      </td>
                      <td>{m.cross.unknown}</td>
                    </tr>
                  )
                )
              })}
            </tbody>
          </table>
          <details>
            <summary>稳定性与排除量</summary>
            {(['ppt', 'sub'] as const).map((k) => {
              const m = stats[k]
              return (
                m && (
                  <p key={k}>
                    {sources[k]} · 完成 {m.quality.completed_chunks} 段 · 三轮关系{' '}
                    {m.stability.round_counts.join(' / ')} · 稳定、定位、语义、最终各阶段排除{' '}
                    {['stable', 'located', 'verified', 'final'].map((t) => m.exclusions[t]).join(' / ')}
                  </p>
                )
              )
            })}
          </details>
        </section>
        <section>
          <h3>关系构成</h3>
          {Object.entries(types).map(([k, name]) => (
            <button key={k} className="bars" onClick={() => type(kind === k ? '' : k)}>
              {name}
              {(['ppt', 'sub'] as const).map((v) => {
                const m = stats[v]
                return (
                  m && (
                    <span key={v}>
                      {sources[v]} {m.types[k].count}
                      <i style={{ width: (100 * m.types[k].count) / Math.max(1, m.counts.E) + '%' }} />
                    </span>
                  )
                )
              })}
            </button>
          ))}
        </section>
      </div>
      {data.comparison && (
        <>
          <div className="metrics">
            {Object.entries({
              shared: stats.shared,
              ppt_only: stats.ppt_only,
              subtitle_only_candidate: stats.subtitle_only,
            }).map(([k, v]) => (
              <button
                key={k}
                aria-pressed={k === filter}
                onClick={() => {
                  set(k === filter ? '' : k)
                  scope('')
                }}
              >
                {sources[k]} <strong>{v}</strong>
              </button>
            ))}
          </div>
          <p>
            讲解重合 {stats.knowledge_intersection} / {stats.knowledge_union}（
            {ratio(stats.knowledge_intersection, stats.knowledge_union)}）　关系重合 {stats.shared} /{' '}
            {stats.union}（{ratio(stats.shared, stats.union)}）　字幕候选 {stats.subtitle_only} /{' '}
            {stats.sub?.counts.E}　仅按稳定性筛选的差集 {data.stable_diff?.length}
          </p>
          <p>
            独立复核{'　'}
            {Array.from(new Set(results))
              .map((x) => verdicts[x] + ' ' + results.filter((y) => y === x).length)
              .join('　') || '无候选'}
          </p>
        </>
      )}
      <section>
        <div className="section-title">
          <h3>关系列表 · {edges.length}</h3>
          <div>
            <select value={kind} aria-label="关系类型" onChange={(e) => type(e.target.value)}>
              <option value="">全部类型</option>
              {Object.entries(types).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            {data.comparison && (
              <select
                value={cross}
                aria-label="候选跨章状态"
                onChange={(e) => {
                  scope(e.target.value)
                  set(e.target.value ? 'subtitle_only_candidate' : '')
                }}
              >
                <option value="">全部章节状态</option>
                <option value="true">跨章候选</option>
                <option value="false">同章候选</option>
                <option value="null">归属未知候选</option>
              </select>
            )}
          </div>
        </div>
        <div className="split">
          <div>
            {edges.map((e) => (
              <button
                className={'linkRow ' + (id === e.id ? 'active' : '')}
                key={e.id}
                onClick={() => select(e.id)}
              >
                {names[e.key[0]]} · {types[e.key[1]]} · {names[e.key[2]]}{'　'}
                <span className={candidates[e.id] ? 'orange' : ''}>{sources[e.state || ''] || e.sources.map(s=>sources[s]).join(' · ')}</span>
                {candidates[e.id] &&
                  ' · ' +
                    verdicts[
                      candidates[e.id].review?.verdict || candidates[e.id].review?.status || 'pending'
                    ]}
              </button>
            ))}
          </div>
          <div>
            {edge ? (
              <>
                <EdgeInfo
                  edge={edge}
                  names={names}
                  p={p}
                  pick={(concept_id) => location.assign(url('/', { ...p, concept_id }))}
                />
                {selected && (
                  <>
                    <small>课件排除原因 · {selected.ppt_exclusions.join('、') || '无对应记录'}</small>

                  </>
                )}
              </>
            ) : (
              <p>选择一条关系查看原始证据。</p>
            )}
          </div>
        </div>
      </section>
      <details>
        <summary>快照、版本与运行记录</summary>
        <p>
          比较 {data.comparison?.comparison_id || '无'} · 数据 {data.snapshot.dataset_version} · {data.policy}{' '}
          · v{data.version}
        </p>
        {Object.entries(meta.views).map(([v, s]) => (
          <p key={v}>
            {sources[v]} · {s || '无'}
          </p>
        ))}
        {runs.data?.items.map((r) => (
          <p key={r.run_id}>
            {sources[r.source_kind]} 第 {r.replicate_no} 轮 · {r.status} · {r.model} · 请求{' '}
            {r.request_attempts} 次 · 提示词 {r.prompt_hash}
          </p>
        ))}
      </details>
    </main>
  )
}
