import { useState } from 'react'
import { sources, types, useData } from './api'

type Candidate = { name:string; role:string; quote:string; times:{entry_id:string}[] }
type Link = { head:string; tail:string; kind:string; condition:string; quote:string }
type Row = {
  label:string; source:string; round:number; first:string|null; accepted:boolean; attempts:number
  items:Candidate[]; relations:Link[]
  rejection_count?: number
  rejections?: {kind:string;reason:string;candidate:unknown}[]
  revalidation?: {attempt_id:string;policy:string;finish_reason:string;reviewed_at:string}
}
type Run = {
  job:string; scope_id?:string; dataset_version?:string; chunk_count?:number; status?:string; reason?:string
  prompt:string; model:string; rows:Row[]; planned:number; accepted:number; attempts:number
  structural:number; first_pass:number; errors:Record<string,number>; median_ms:number
  input_tokens:number; output_tokens:number; spent_cny:string; uncertain_cny:string
  rejection_count?:number
  revalidated?:number
}
type Result = {runs:Run[]}
const labels: Record<string,string> = {'graph-1':'基础抽取','graph-2':'逐字引用','graph-3':'编号引用','graph-4':'上下文与关系方向','graph-5':'名称端点与逐项定位'}
const roles: Record<string,string> = {explained:'讲解候选',reference:'关系端点',mention:'提及'}
const errors: Record<string,string> = {
  unsupported_name:'所选原句缺少名称', invalid_endpoint:'端点无效', invalid_sentence_range:'编号越界',
  unlocated_quote:'引文无法定位',no_grounded_items:'没有有效候选', invalid_output:'回复结构错误',pending:'未执行',
  invalid_item_schema:'知识点字段或角色无效', invalid_relation_schema:'关系字段或类型无效', invalid_detail_schema:'讲解细节字段或类型无效'
}
const percent = (n:number,d:number) => n + '/' + d + ' · ' + (100*n/d).toFixed(1) + '%'
const scopeOf = (run:Run) => run.scope_id || 'legacy'
const scopeLabel = (run:Run) => (run.chunk_count || run.planned/3)+' 个片段（每片段三轮）'

function rejectionLabel(row: NonNullable<Row['rejections']>[number]) {
  const candidate = row.candidate
  if (candidate && typeof candidate === 'object') {
    const fields = candidate as Record<string,unknown>
    if (typeof fields.name === 'string') return fields.name
    if (typeof fields.head === 'string' && typeof fields.tail === 'string') return `${fields.head} → ${fields.tail}`
  }
  return row.kind === 'detail' ? '讲解细节' : row.kind === 'relation' ? '关系候选' : '知识点候选'
}

export function PilotLink() {
  const {data} = useData<Result>('/api/pilots')
  const latest = data?.runs.at(-1)
  return latest ? <a href="/pilots" className="libraryRow">
    <span>抽取</span><strong>真实模型试跑　{latest.model}</strong>
    <small>{scopeLabel(latest)} · 采纳 {latest.accepted}/{latest.planned} 项</small><b>核对原句 →</b>
  </a> : null
}

export function Pilots() {
  const {data, error} = useData<Result>('/api/pilots')
  const [scope, chooseScope] = useState('')
  const [key, choose] = useState('')
  const [part, select] = useState('')
  const [round, change] = useState(1)
  const latest = data?.runs.at(-1)
  if (!data || !latest) return <main className="reader">{error || (data?'暂无登记的试跑记录':'读取试跑记录…')}</main>
  const scopes = new Map(data.runs.map(r=>[scopeOf(r),r]))
  const activeScope = scopes.has(scope) ? scope : scopeOf(latest)
  const runs = data.runs.filter(r=>scopeOf(r)===activeScope)
  const run = runs.find(r=>r.job===key) || runs.at(-1)!
  const parts = [...new Set(run.rows.map(r=>r.label))]
  const row = run.rows.find(r=>r.label===(parts.includes(part) ? part : parts[0]) && r.round===round)!
  return <main className="library pilots">
    <a href="/">‹ 课程首页</a>
    <h1>抽取试跑核查</h1>
    <p>{run.model}　·　选择同一资料范围比较。通过定位的候选还需进行语义核验。</p>
    <div className="mapFilters pilotScope">
      <label htmlFor="pilot-scope">试跑范围</label>
      <select id="pilot-scope" value={activeScope} onChange={e=>{chooseScope(e.target.value);choose('');select('');change(1)}}>
        {[...scopes].map(([id,r])=><option key={id} value={id}>{scopeLabel(r)}</option>)}
      </select>
      <small>{run.dataset_version ? '资料版本 '+run.dataset_version : ''}</small>
    </div>
    <div className="pilotTable"><table><thead><tr>
      <th>提示词</th><th>状态</th><th>首试结构通过</th><th>首试采纳</th><th>最终采纳</th><th>候选剔除</th><th>总尝试</th><th>用量估价</th><th>待核预留</th>
    </tr></thead><tbody>{runs.map(r=><tr key={r.job} className={run===r?'active':''}>
      <td><button aria-pressed={run===r} onClick={()=>{choose(r.job);select('');change(1)}}>{labels[r.prompt]}</button></td>
      <td>{r.status==='complete' || r.accepted===r.planned ? '完成' : r.reason==='cancelled' ? '已暂停' : '未完成'}</td>
      <td>{percent(r.structural,r.planned)}</td><td>{percent(r.first_pass,r.planned)}</td>
      <td>{r.accepted}/{r.planned}{!!r.revalidated && <small> · 离线复验 {r.revalidated}</small>}</td><td>{r.prompt==='graph-5' ? r.rejection_count : '—'}</td><td>{r.attempts}</td><td>¥{r.spent_cny}</td><td>¥{r.uncertain_cny}</td>
    </tr>)}</tbody></table></div>
    <p>{labels[run.prompt]}　·　输入 {run.input_tokens.toLocaleString()} tokens　·　输出 {run.output_tokens.toLocaleString()} tokens　·　尝试耗时中位数 {run.median_ms} ms</p>
    {run.prompt==='graph-5' && <p>该版逐项检查证据。采纳的回复可含已排除候选，剔除项单独计数。</p>}
    {run.accepted<run.planned && <p className="warning">本批未完成，以上比例使用全部计划请求作为分母。</p>}
    <div className="mapFilters">
      <select aria-label="试跑片段" value={row.label} onChange={e=>select(e.target.value)}>{parts.map(p=><option key={p}>{p}</option>)}</select>
      <div className="mapGroup">{[1,2,3].map(n=><button key={n} aria-pressed={round===n} onClick={()=>change(n)}>第 {n} 轮</button>)}</div>
      <small>{sources[row.source]} · {row.attempts} 次尝试 · {row.accepted?'已采纳':!row.attempts?'未执行':'未采纳'}{row.first && ' · 首次 '+(errors[row.first] || row.first)}</small>
    </div>
    {row.revalidation && <p className="pilotReceipt">离线复验采纳原始失败回复（{row.revalidation.attempt_id}）。{row.revalidation.finish_reason==='legacy_unrecorded' && '历史记录未保存供应商结束状态。'}</p>}
    {!row.accepted ? <p>{row.attempts?'此轮尚未通过校验，已保留尝试记录。':'此轮尚未执行。'}</p> :
      <div className="pilotCols">
        <section><h2>知识点候选 · {row.items.length}</h2>
          {row.items.map((n,i)=><article key={i}><b>{n.name}</b>　<small>{roles[n.role]} {n.times.length>0 && '· 原条号 '+n.times[0].entry_id+'–'+n.times.at(-1)!.entry_id}</small><p>{n.quote}</p></article>)}
        </section>
        <section><h2>关系候选 · {row.relations.length}</h2>
          {!row.relations.length && <p>该轮未抽取关系。</p>}
          {row.relations.map((e,i)=><article key={i}><b>{e.head}　{types[e.kind]}　{e.tail}</b>
            {e.condition && <p>条件　{e.condition}</p>}<p>{e.quote}</p></article>)}
        </section>
      </div>}
    {!!row.rejections?.length && <section className="pilotRejected">
      <h3>本轮候选剔除 · {row.rejections.length}</h3>
      {row.rejections.map((r,i)=><div key={i}>
        <strong>{rejectionLabel(r)}</strong>
        <small>{errors[r.reason] || r.reason}</small>
      </div>)}
    </section>}
  </main>
}
