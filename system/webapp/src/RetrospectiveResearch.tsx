import { useState } from 'react'
import { courseName, sources, types, url, useData, type Proof } from './api'
import { Original } from './Sources'
import { defaultFilters as defaults, filterRelations, type StudyFilters as Filters } from './study-relations'
import './retrospective.css'

export type StudyIdentity = {
  course_id: string
  comparison_id: string
  study_scope_id: string
  protocol: string
  chapters: { id: string; title: string }[]
}
export type StudyCatalog = { items: StudyIdentity[] }
type Counts = { K: number; R: number; V: number; E: number; types?: Record<string, number> }
type Cross = { cross: number; denominator: number; unknown: number; rate: number | null }
type Statistics = {
  sources: { ppt: Counts; sub: Counts }
  shared_edges: number
  ppt_only_in_projection: number
  sub_only_in_projection: number
  knowledge_jaccard?: number | null
  shared_knowledge?: number
  knowledge_union?: number
  relation_jaccard?: number | null
  projected_sub_only_cross?: Cross
  shared_cross?: Cross
  subtitle_only_vs_shared_cross_delta_pp?: number | null
}
type Chapter = StudyIdentity['chapters'][number] & {
  ppt_pages: number; subtitle_entries: number; lectures: number; statistics: Statistics
}
type Review = {
  status: 'complete' | 'pending' | 'failed'
  verdict: string | null
  reason: string | null
  retrieval_reason: string | null
  page_count: number
  model_completed: boolean
}
type Endpoint = { id: string; name: string; aliases: string[] }
type Relation = {
  id: string; head: Endpoint; tail: Endpoint; type: string; state: string
  occurrence_chapters: string[]; primary_chapters: (string | null)[]; cross_chapter: boolean | null
  evidence_count: number; conditions: string[]; candidate_id: string | null; review: Review | null
}
type ReviewSummary = {
  total: number; pending: number; failed: number; retrieval_insufficient: number
  model_completed: number; found: number; not_found: number; insufficient: number
}
type Scope = {
  id: string; coverage: Record<string, string>; material_scope: string; chapter_order: string | null
  author_confirmed_date: string | null; development_overlap: boolean; protocol: string
  controls: { model?: string; model_revision?: string; prompt_version?: string; provider?: string }
  ppt_pages: number; subtitle_entries: number; lectures: number; chunks: number
}
type Overview = Omit<StudyIdentity, 'chapters'> & {
  scope: Scope; chapters: Chapter[]; statistics: Statistics; relations: Relation[]; review_summary: ReviewSummary
  method: { name_scope: string | null; receipt_totals: Record<string, number> | null; identity_scope_sensitivity: Statistics | null }
}
type StudyProof = Proof & { release_id: string; snapshot_id: string; course_id: string }
type ReviewPage = {
  asset_id: string; page_no: number; chapter: string; filename: string; preview_id: string | null
  release_id: string; snapshot_id: string; course_id: string; parts: { chunk_id: string; text: string }[]
}
type Detail = {
  relation: Relation
  groups: { chapter: string; source: 'ppt' | 'sub'; condition: string; evidence: StudyProof[] }[]
  review_search: { terms: string[][]; reason: string | null; truncated: number; pages: ReviewPage[] } | null
}
type Tab = 'findings' | 'statistics' | 'evidence' | 'method'
const tabs: Record<Tab, string> = { findings: '研究发现', statistics: '分章与关系统计', evidence: '候选与证据', method: '研究方法与范围' }
const fmt = (n: number) => n.toLocaleString('zh-CN')
const percentage = (n?: number | null) => n == null ? '—' : `${(100 * n).toFixed(2)}%`
const rate = (n: number, d: number) => d ? n / d : null
const union = (s: Statistics) => s.shared_edges + s.ppt_only_in_projection + s.sub_only_in_projection
const relationRate = (s: Statistics) => s.relation_jaccard ?? rate(s.shared_edges, union(s))
const stateLabel = (s: string) => sources[s] || s
const chapterLabel = (c: string) => c.replace(/^ch0*/, '')
const statusText = (r: Relation) => {
  if (!r.review) return '—'
  if (r.review.retrieval_reason) return '检索证据不足'
  if (r.review.status === 'pending') return '待独立复核'
  if (r.review.status === 'failed') return '复核失败'
  return ({ ppt_support_found: '课件也有依据', ppt_support_not_found: '课件未检出支持', insufficient_evidence: '证据不足' } as Record<string,string>)[r.review.verdict || ''] || '待复核'
}
const statusTone = (r: Relation) => r.review?.retrieval_reason || r.review?.verdict === 'insufficient_evidence' ? ' warn' : r.review?.verdict === 'ppt_support_found' ? ' good' : ''
const sourcePin = (row: Pick<StudyProof, 'course_id' | 'release_id' | 'snapshot_id'>, view: string) =>
  ({ course: row.course_id, release_id: row.release_id, snapshot_id: row.snapshot_id, view })
const basePath = (comparison: string) => '/api/studies/' + encodeURIComponent(comparison)

function FilterOptions({ entries }: { entries: Record<string, string> }) {
  return <>{Object.entries(entries).map(([key,label]) => <option key={key} value={key}>{label}</option>)}</>
}

function Findings({ data, navigate, selectStats, openEvidence }: {
  data: Overview; navigate: (tab: Tab) => void; selectStats: (chapter: string) => void; openEvidence: (patch?: Partial<Filters>) => void
}) {
  const s = data.statistics, r = data.review_summary, total = union(s)
  const a = s.projected_sub_only_cross, b = s.shared_cross
  const delta = s.subtitle_only_vs_shared_cross_delta_pp
  return <>
    <section className="studyHero studyCard">
      <div className="studyMainFinding">
        <strong className="studyOverline">主要发现</strong>
        <div className="studyMainNumber"><b>{fmt(s.sub_only_in_projection)}</b><span>项字幕独有关系候选</span></div>
        <p>在已核实的 {data.chapters.length} 章材料中，字幕图谱的 {s.sources.sub.E} 条关系里有 {s.sub_only_in_projection} 条仅由字幕来源检出，占 {percentage(rate(s.sub_only_in_projection, s.sources.sub.E))}。这些关系可作为课堂补充内容的核查线索。</p>
        <button className="studyPrimary" onClick={() => openEvidence()}>查看 {s.sub_only_in_projection} 项候选与原文 <span aria-hidden="true">→</span></button>
      </div>
      <div className="studySourceFinding">
        <h2>两种来源的关系规模</h2>
        <div className="studySourceNumbers">
          <button onClick={() => openEvidence({ state: 'ppt' })} title="查看课件检出的全部关系"><b>{s.sources.ppt.E}</b><span>课件关系</span></button>
          <button onClick={() => openEvidence({ state: 'sub' })} title="查看字幕检出的全部关系"><b>{s.sources.sub.E}</b><span>字幕关系</span></button>
          <button onClick={() => openEvidence({ state: 'shared' })}><b>{s.shared_edges}</b><span>共同检出</span></button>
        </div>
        <div className="studyComposition" aria-label={`仅课件 ${s.ppt_only_in_projection}，共同 ${s.shared_edges}，字幕候选 ${s.sub_only_in_projection}`}>
          {[[s.ppt_only_in_projection,'ppt_only','ppt'],[s.shared_edges,'shared','shared'],[s.sub_only_in_projection,'subtitle_only_candidate','sub']].map(([count,state,cls]) =>
            <button key={String(state)} className={String(cls)} style={{ width: `${100 * Number(count) / Math.max(total, 1)}%` }}
              onClick={() => openEvidence({state:String(state)})} aria-label={`${stateLabel(String(state))} ${count}`} />)}
        </div>
        <div className="studyCompositionLegend"><span><i className="ppt"/>仅课件 {s.ppt_only_in_projection}</span><span><i className="shared"/>共同 {s.shared_edges}</span><span><i className="sub"/>字幕候选 {s.sub_only_in_projection}</span></div>
        <small>原始差集固定。X01 课件反查结果独立记录。</small>
      </div>
    </section>
    <div className="studyTwo">
      <section className="studyCard studyPanel"><h2>两源关系重合度</h2><div className="studyFindingValue"><b>{percentage(relationRate(s))}</b><span>{s.shared_edges} 条共同关系 / {total} 条并集</span></div>
        <p>独立讲解知识点重合度为 {percentage(s.knowledge_jaccard)}（{s.shared_knowledge ?? '—'} / {s.knowledge_union ?? '—'}），可进一步对照两类来源的具体关系及原文。</p>
        <div className="studyMini">课件 <b>{s.sources.ppt.K}</b> 个讲解知识点　字幕 <b>{s.sources.sub.K}</b> 个讲解知识点</div>
      </section>
      <section className="studyCard studyPanel"><h2>跨章联系比例</h2><div className="studyFindingValue"><b>{delta == null ? '—' : `${delta >= 0 ? '+' : ''}${delta.toFixed(2)}`}</b><span>个百分点</span></div>
        {a && b ? <><p>字幕候选为 {percentage(a.rate)}（{a.cross} / {a.denominator}），共同关系为 {percentage(b.rate)}（{b.cross} / {b.denominator}）。仅在主章可判定的关系中计算。</p><div className="studyMini">主章未知：字幕候选 {a.unknown} 项 · 共同关系 {b.unknown} 项</div></> : <p>该研究未登记可判定的跨章统计。</p>}
      </section>
    </div>
    <div className="studyBottom">
      <section className="studyCard studyPanel"><div className="studyRowTitle"><h2>各章研究结果</h2><button className="studyTextButton" onClick={() => selectStats('')}>查看分章明细 →</button></div>
        <div className="studyChapterCards">{data.chapters.map(c => <button key={c.id} onClick={() => selectStats(c.id)}><b>{chapterLabel(c.id)} {c.title}</b><span><strong>{c.statistics.sources.ppt.E}</strong> 课件　<strong>{c.statistics.sources.sub.E}</strong> 字幕</span></button>)}</div>
      </section>
      <section className="studyCard studyPanel"><div className="studyRowTitle"><h2>候选证据核查</h2><button className="studyTextButton" onClick={() => openEvidence()}>进入候选与证据 →</button></div>
        <div className="studyStatusLine"><button className="studyPill warn" onClick={() => openEvidence({review:'retrieval'})}>检索证据不足 {r.retrieval_insufficient}</button><button className="studyPill" onClick={() => openEvidence({review:'pending'})}>待独立复核 {r.pending}</button>{r.model_completed > 0 && <button className="studyPill good" onClick={() => openEvidence({review:'model'})}>已模型复核 {r.model_completed}</button>}</div>
        <p className="studyHint">{r.model_completed === r.total ? '全部候选已有模型复核结果。' : '已登记候选的课件检索与复核状态。'} <button className="studyTextButton" onClick={() => navigate('method')}>查看研究方法</button></p>
      </section>
    </div>
  </>
}

function StatsView({ data, chapter, choose, openEvidence }: { data: Overview; chapter: string; choose: (id: string) => void; openEvidence: (patch: Partial<Filters>) => void }) {
  const c = data.chapters.find(row => row.id === chapter)
  const s = c?.statistics || data.statistics
  const max = Math.max(1, ...Object.values(s.sources.ppt.types || {}), ...Object.values(s.sources.sub.types || {}))
  return <>
    <div className="studyChapterTabs"><button aria-pressed={!chapter} onClick={() => choose('')}>{data.chapters.length} 章汇总</button>{data.chapters.map(c => <button key={c.id} aria-pressed={chapter===c.id} onClick={()=>choose(c.id)}>{c.title}</button>)}</div>
    <div className="studyTwo">
      <section className="studyCard studyPanel"><h2>{c?.title || `${data.chapters.length} 章`} · 分源规模</h2><p className="studyHint">独立讲解 K、仅引用 R、节点 V、最终关系 E</p>
        <table className="studyMetricsTable"><thead><tr><th>来源</th><th>讲解 K</th><th>引用 R</th><th>节点 V</th><th>关系 E</th></tr></thead><tbody>{(['ppt','sub'] as const).map(k=><tr key={k}><th>{sources[k]}</th>{(['K','R','V','E'] as const).map(x=><td key={x}>{s.sources[k][x]}</td>)}</tr>)}</tbody></table>
        <div className="studyMini">讲解重合 {percentage(s.knowledge_jaccard)}　·　关系重合 {percentage(relationRate(s))}（{s.shared_edges}/{union(s)}）</div>
      </section>
      <section className="studyCard studyPanel"><h2>关系类型构成</h2><div className="studyBarLegend"><span><i className="studyBlue"/>课件</span><span><i className="studyGreen"/>字幕</span></div>
        {Object.entries(types).map(([kind,label])=><button key={kind} className="studyTypeBars" onClick={()=>openEvidence({state:'',chapter,kind})}><span>{label}</span><div>{(['ppt','sub'] as const).map(k=><div className="studyBarLine" key={k}><i className={k==='ppt'?'studyBlue':'studyGreen'} style={{width:`${(s.sources[k].types?.[kind] || 0)/max*100}%`}}/><b>{s.sources[k].types?.[kind] || 0}</b></div>)}</div></button>)}
      </section>
    </div>
    <section className="studyCard studyPanel"><div className="studyRowTitle"><h2>原始差集</h2><small>固定口径，筛选仅影响关系清单</small></div><div className="studyDiffCards">{[['shared',s.shared_edges],['ppt_only',s.ppt_only_in_projection],['subtitle_only_candidate',s.sub_only_in_projection]].map(([state,n])=><button key={state} onClick={()=>openEvidence({state:String(state),chapter})}><span>{stateLabel(String(state))}</span><b>{n}</b></button>)}</div>{chapter && <p className="studyHint">上方为本章独立复算的统计。下钻在课程固定关系列表中按本章出现位置查看。</p>}</section>
    <section className="studyCard studyPanel studyAllChapters"><h2>分章对照</h2><div className="studyTableScroll"><table className="studyMetricsTable"><thead><tr><th>章节</th><th>课件页</th><th>字幕条目</th><th>课件关系</th><th>字幕关系</th><th>共同</th><th>字幕候选</th><th>关系重合</th></tr></thead><tbody>{data.chapters.map(c=><tr key={c.id}><th><button className="studyTextButton" onClick={()=>choose(c.id)}>{c.title}</button></th><td>{c.ppt_pages}</td><td>{fmt(c.subtitle_entries)}</td><td>{c.statistics.sources.ppt.E}</td><td>{c.statistics.sources.sub.E}</td><td>{c.statistics.shared_edges}</td><td>{c.statistics.sub_only_in_projection}</td><td>{percentage(relationRate(c.statistics))}</td></tr>)}</tbody></table></div></section>
  </>
}

function RelationEvidence({ path, row, titles }: { path:string; row?:Relation; titles:Record<string,string> }) {
  const result = useData<Detail>(row ? `${path}/relations/${encodeURIComponent(row.id)}` : null)
  if (!row) return <section className="studyCard studyPanel"><h2>关系与原文</h2><p>请选择一条关系。</p></section>
  const detail = result.data
  return <section id="study-relation-detail" className="studyCard studyPanel studyEvidenceDetail" aria-live="polite">
    <button className="studyTextButton studyBackToList" onClick={()=>document.getElementById('study-relation-list')?.scrollIntoView({block:'start'})}>← 返回关系列表</button>
    <div className="studyRowTitle"><h2>关系与原文</h2><span className={'studyPill'+statusTone(row)}>{row.review ? statusText(row) : stateLabel(row.state)}</span></div>
    <h3 className="studyRelationTitle">{row.head.name} <span>{types[row.type]} {row.type==='contrasts'?'↔':'→'}</span> {row.tail.name}</h3>
    <p className="studyHint">{row.occurrence_chapters.map(c=>titles[c]||c).join('、')} · {row.evidence_count} 处原文证据 · {row.cross_chapter===null?'主章归属待定':row.cross_chapter?'跨章联系':'同章联系'}</p>
    {row.conditions.some(Boolean) && <p className="studyConditions">适用条件：{row.conditions.filter(Boolean).join('；')}</p>}
    {result.error ? <p role="alert">{result.error}</p> : !detail ? <p>读取原文证据…</p> : <>
      {detail.groups.map((g,i)=><div className="studyProofGroup" key={`${g.chapter}-${g.source}-${i}`}><h4>{sources[g.source]} · {titles[g.chapter] || g.chapter}</h4>{g.evidence.map((proof,j)=><Original key={`${proof.evidence_id}-${j}`} row={proof} p={sourcePin(proof,g.source)} open={i===0&&j===0}/>)}</div>)}
      {row.review && <div className="studyReviewDetail"><h4>X01 · 课件反查</h4>
        <p>{row.review.retrieval_reason==='no_candidate_pages'?'在入选课件文字中未检索到端点名称。':row.review.retrieval_reason==='insufficient_coverage'?'当前候选页只覆盖单端或两端间缺少可核实的邻页上下文。':row.review.status==='pending'?'当前独立语义复核待完成。':row.review.verdict==='ppt_support_found'?'已在送审文字中检出支持。':row.review.verdict==='ppt_support_not_found'?'当前送审课件文字未检出支持。':statusText(row)} </p>
        {detail.review_search && <><p className="studyHint">检索词：{detail.review_search.terms.map(t=>t.join(' / ')).join('　↔　')}</p>
          {detail.review_search.pages.length>0 && <details className="studyReviewPages"><summary>查看实际检索的 {detail.review_search.pages.length} 页课件</summary>{detail.review_search.pages.map(p=><details key={`${p.asset_id}-${p.page_no}`}><summary>{titles[p.chapter]||p.chapter} · 第 {p.page_no} 页</summary><small>{p.filename}</small><p className="studyPageText">{p.parts.map(x=>x.text).join('\n')}</p>{p.preview_id&&<a href={url('/api/media/'+p.preview_id,sourcePin(p,'ppt'))} target="_blank" rel="noreferrer">打开原课件第 {p.page_no} 页 ↗</a>}</details>)}</details>}
          {detail.review_search.truncated>0&&<small>其余 {detail.review_search.truncated} 个命中页按固定检索窗口未纳入。</small>}</>}
      </div>}
    </>}
  </section>
}

function EvidenceView({ data, path, filters, setFilters }: { data:Overview; path:string; filters:Filters; setFilters:(f:Filters)=>void }) {
  const [selected, select] = useState('')
  const [page, setPage] = useState(1)
  const titles = Object.fromEntries(data.chapters.map(c=>[c.id,c.title]))
  const rows = filterRelations(data.relations, filters, types)
  const pageSize=15, pages=Math.max(1,Math.ceil(rows.length/pageSize)), activePage=Math.min(page,pages)
  const visible=rows.slice((activePage-1)*pageSize,activePage*pageSize)
  const current=rows.find(r=>r.id===selected)||visible[0]
  const update=(patch:Partial<Filters>)=>{setFilters({...filters,...patch});setPage(1);select('')}
  const move=(n:number)=>{setPage(n);select('')}
  const pick=(id:string)=>{select(id);if(window.matchMedia('(max-width:900px)').matches) requestAnimationFrame(()=>document.getElementById('study-relation-detail')?.scrollIntoView({block:'start'}))}
  return <div className="studyEvidenceGrid">
    <section id="study-relation-list" className="studyCard studyPanel"><div className="studyRowTitle"><h2>关系与候选清单</h2><small>当前 {rows.length} 项 / 原研究 {data.relations.length} 条关系</small></div>
      <div className="studyFilterSearch"><input type="search" aria-label="搜索知识点或关系" placeholder="搜索知识点、别名或关系" value={filters.query} onChange={e=>update({query:e.target.value})}/><button className="studyTextButton" onClick={()=>{setFilters(defaults);setPage(1);select('')}}>重置</button></div>
      <div className="studyFilters">
        <select aria-label="来源状态" value={filters.state} onChange={e=>update({state:e.target.value,review:''})}><option value="">全部来源状态</option><FilterOptions entries={{subtitle_only_candidate:'字幕独有候选',shared:'共同检出',ppt_only:'仅课件检出',ppt:'全部课件关系',sub:'全部字幕关系'}}/></select>
        <select aria-label="出现章节" value={filters.chapter} onChange={e=>update({chapter:e.target.value})}><option value="">全部章节</option>{data.chapters.map(c=><option key={c.id} value={c.id}>{c.title}</option>)}</select>
        <select aria-label="关系类型" value={filters.kind} onChange={e=>update({kind:e.target.value})}><option value="">全部类型</option><FilterOptions entries={types}/></select>
        <select aria-label="跨章状态" value={filters.cross} onChange={e=>update({cross:e.target.value})}><option value="">全部跨章状态</option><FilterOptions entries={{true:'跨章',false:'同章',null:'主章未知'}}/></select>
        <select aria-label="复核状态" value={filters.review} onChange={e=>update({review:e.target.value,state:e.target.value?'subtitle_only_candidate':filters.state})}><option value="">全部复核状态</option><FilterOptions entries={{retrieval:'检索证据不足',pending:'待独立复核',model:'已模型复核',failed:'复核失败'}}/></select>
      </div>
      <div className="studyTableScroll"><table className="studyRelationTable"><thead><tr><th>关系</th><th>出现章节</th><th>跨章</th><th>状态</th></tr></thead><tbody>{visible.map(r=><tr key={r.id} className={r.id===current?.id?'studySelected':''}><td><button className="studyRelationPick" aria-pressed={r.id===current?.id} onClick={()=>pick(r.id)}><b>{r.head.name}</b><span>{types[r.type]} {r.type==='contrasts'?'↔':'→'}</span><b>{r.tail.name}</b></button></td><td>{r.occurrence_chapters.map(c=>titles[c]||c).join('、')}</td><td>{r.cross_chapter===null?'未知':r.cross_chapter?'跨章':'同章'}</td><td><span className={'studyPill'+statusTone(r)}>{r.review?statusText(r):stateLabel(r.state)}</span></td></tr>)}</tbody></table></div>
      {!rows.length?<p className="studyEmpty">没有匹配关系。可以调整筛选或搜索词。</p>:<div className="studyPagination"><button disabled={activePage===1} onClick={()=>move(activePage-1)}>上一页</button><span>{activePage} / {pages} 页</span><button disabled={activePage===pages} onClick={()=>move(activePage+1)}>下一页</button></div>}
    </section>
    <RelationEvidence path={path} row={current} titles={titles}/>
  </div>
}

function MethodView({ data }: { data: Overview }) {
  const s=data.scope, m=data.method, r=data.review_summary
  return <div className="studyMethod">
    <section className="studyCard studyPanel"><h2>本次研究使用的材料</h2><p>{s.material_scope}</p><dl><div><dt>课件</dt><dd>{s.ppt_pages} 页，{sources[s.coverage.ppt] || s.coverage.ppt}</dd></div><div><dt>字幕</dt><dd>{s.lectures} 讲，{fmt(s.subtitle_entries)} 条，{sources[s.coverage.sub] || s.coverage.sub}</dd></div><div><dt>参与研究的片段</dt><dd>{s.chunks}</dd></div><div><dt>章节连续性依据</dt><dd>{s.chapter_order || '按确认的章节顺序'}</dd></div><div><dt>范围确认日期</dt><dd>{s.author_confirmed_date || '已登记'}</dd></div></dl></section>
    <section className="studyCard studyPanel"><h2>研究方法与结果口径</h2><p>回顾性分章复算采用历史同一抽取模型、章内原始术语及独立三轮票据，在所选文字范围内按原判断证据重算，再以已验证的课程身份汇总。</p><dl><div><dt>抽取模型</dt><dd>{s.controls.model_revision || s.controls.model || '已登记'}</dd></div><div><dt>提示规则</dt><dd>{s.controls.prompt_version || '已登记'}</dd></div><div><dt>名称范围</dt><dd>{m.name_scope==='historical_chapter'?'冻结历史章内术语':m.name_scope||'已登记'}</dd></div><div><dt>开发样本重叠</dt><dd>{s.development_overlap?'所选范围含历史开发材料，采用回顾性研究口径':'独立登记'}</dd></div></dl><p>完整章节的课件与课堂资料仍有覆盖限制。统计与结论对应本次已核实的文字范围。</p>{m.identity_scope_sensitivity&&<p className="studyHint">范围内身份敏感性复算的关系重合度：{percentage(m.identity_scope_sensitivity.relation_jaccard)}。</p>}</section>
    <section className="studyCard studyPanel"><h2>独立 X01 课件反查</h2><p>固定 {r.total} 项字幕独有候选。其中 {r.retrieval_insufficient} 项课件检索证据不足，{r.pending} 项待独立判断，{r.model_completed} 项已完成模型判断。原始比较结果独立保存。</p><p>检索范围限定所选课件文字，同页或相邻页覆盖两端时才进入三次独立语义复核。</p></section>
    <section className="studyCard studyPanel"><h2>固定研究版本</h2><dl><div><dt>研究范围 ID</dt><dd className="studyId">{data.study_scope_id}</dd></div><div><dt>比较 ID</dt><dd className="studyId">{data.comparison_id}</dd></div><div><dt>研究规则</dt><dd>{data.protocol}</dd></div></dl><a href="/pilots">查看历史试跑与核查记录 ↗</a></section>
  </div>
}

export function RetrospectiveResearch({ identity }: { identity: StudyIdentity }) {
  const path=basePath(identity.comparison_id)
  const result=useData<Overview>(path)
  const [tab,setTab]=useState<Tab>('findings')
  const [chapter,setChapter]=useState('')
  const [filters,setFilters]=useState<Filters>(defaults)
  const data=result.data
  const navigate=(next:Tab)=>setTab(next)
  const selectStats=(id:string)=>{setChapter(id);setTab('statistics')}
  const openEvidence=(patch:Partial<Filters>={})=>{setFilters({...defaults,...patch});setTab('evidence')}
  if (!data) return <main className="studyPage"><p role="status">{result.error || '正在校验研究版本及原文…'}</p></main>
  return <main className="studyPage">
    <div className="studyHeading"><div><h1>{courseName(data)} · 双源研究</h1><p>{data.chapters.map(c=>c.title).join('、')}章节的回顾性分章比较</p></div><details className="studyDownloads"><summary>导出研究结果 <span aria-hidden="true">⌄</span></summary><div>{Object.entries({csv:'全研究指标 CSV',candidates:'字幕候选及复核状态 CSV',edges:'原始关系 CSV',json:'研究与复核 JSON',svg:'关系类型图 SVG'}).map(([format,label])=><a key={format} href={url(`${path}/export`,{format})}>{label} ↓</a>)}</div></details></div>
    <div className="studyScope"><b>所选材料已核实</b><span>{data.scope.ppt_pages} 页课件 · {data.scope.lectures} 讲 · {fmt(data.scope.subtitle_entries)} 条字幕</span><button className="studyTextButton" onClick={()=>navigate('method')}>完整章节覆盖：{Object.values(data.scope.coverage).every(k=>k==='complete')?'完整':'部分'} · 查看研究范围 ↗</button></div>
    <nav className="studyTabs" aria-label="研究栏目">{Object.entries(tabs).map(([id,label])=><button key={id} aria-current={tab===id?'page':undefined} className={tab===id?'selected':''} onClick={()=>navigate(id as Tab)}>{label}</button>)}</nav>
    {tab==='findings'?<Findings data={data} navigate={navigate} selectStats={selectStats} openEvidence={openEvidence}/>:tab==='statistics'?<StatsView data={data} chapter={chapter} choose={setChapter} openEvidence={openEvidence}/>:tab==='evidence'?<EvidenceView data={data} path={path} filters={filters} setFilters={setFilters}/>:<MethodView data={data}/>}
  </main>
}
