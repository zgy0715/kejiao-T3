import { useState } from 'react'
import { sources, types, useData } from './api'

type Candidate = { name:string; role:string; quote:string; times:{entry_id:string}[] }
type Link = { head:string; tail:string; kind:string; condition:string; quote:string }
type Row = {
  label:string; source:string; round:number; first:string|null; accepted:boolean; attempts:number
  items:Candidate[]; relations:Link[]
}
type Run = {
  prompt:string; model:string; rows:Row[]; planned:number; accepted:number; attempts:number
  structural:number; first_pass:number; errors:Record<string,number>; median_ms:number
  input_tokens:number; output_tokens:number; spent_cny:string; uncertain_cny:string
}
type Result = {runs:Run[]}
const labels: Record<string,string> = {'graph-1':'基础抽取','graph-2':'逐字引用','graph-3':'编号引用'}
const roles: Record<string,string> = {explained:'讲解候选',reference:'关系端点',mention:'提及'}
const percent = (n:number,d:number) => n + '/' + d + ' · ' + (100*n/d).toFixed(1) + '%'

export function PilotLink() {
  const {data} = useData<Result>('/api/pilots')
  const latest = data?.runs.at(-1)
  return latest ? <a href="/pilots" className="libraryRow">
    <span>抽取</span><strong>真实模型试跑　{latest.model}</strong>
    <small>{data!.runs.length} 批 · 最近采纳 {latest.accepted}/{latest.planned} 项</small><b>核对原句 →</b>
  </a> : null
}

export function Pilots() {
  const {data, error} = useData<Result>('/api/pilots')
  const [key, choose] = useState('')
  const [part, select] = useState('')
  const [round, change] = useState(1)
  const run = data?.runs.find(r=>r.prompt===key) || data?.runs.at(-1)
  if (!data || !run) return <main className="reader">{error || (data?'暂无登记的试跑记录':'读取试跑记录…')}</main>
  const parts = [...new Set(run.rows.map(r=>r.label))]
  const row = run.rows.find(r=>r.label===(part || parts[0]) && r.round===round)!
  return <main className="library pilots">
    <a href="/">‹ 课程首页</a>
    <h1>抽取试跑核查</h1>
    <p>{run.model}　·　各批独立运行。采纳代表结构与原文定位通过，知识点和关系还需语义核验。</p>
    <div className="pilotTable"><table><thead><tr>
      <th>提示词</th><th>首试结构通过</th><th>首试采纳</th><th>最终采纳</th><th>总尝试</th><th>用量估价</th><th>待核预留</th>
    </tr></thead><tbody>{data.runs.map(r=><tr key={r.prompt} className={run===r?'active':''}>
      <td><button aria-pressed={run===r} onClick={()=>choose(r.prompt)}>{labels[r.prompt]}</button></td>
      <td>{percent(r.structural,r.planned)}</td><td>{percent(r.first_pass,r.planned)}</td>
      <td>{r.accepted}/{r.planned}</td><td>{r.attempts}</td><td>¥{r.spent_cny}</td><td>¥{r.uncertain_cny}</td>
    </tr>)}</tbody></table></div>
    <p>{labels[run.prompt]}　·　输入 {run.input_tokens.toLocaleString()} tokens　·　输出 {run.output_tokens.toLocaleString()} tokens　·　尝试耗时中位数 {run.median_ms} ms</p>
    <div className="mapFilters">
      <select aria-label="试跑片段" value={row.label} onChange={e=>select(e.target.value)}>{parts.map(p=><option key={p}>{p}</option>)}</select>
      <div className="mapGroup">{[1,2,3].map(n=><button key={n} aria-pressed={round===n} onClick={()=>change(n)}>第 {n} 轮</button>)}</div>
      <small>{sources[row.source]} · {row.attempts} 次尝试 · {row.accepted?'已采纳':'未采纳'}{row.first && ' · 首次 '+row.first}</small>
    </div>
    {!row.accepted ? <p>此轮未通过校验，保留原始失败记录，不从其他批次补齐。</p> :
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
  </main>
}
