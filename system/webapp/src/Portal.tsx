import { createRoot } from 'react-dom/client'
import { StrictMode } from 'react'
import { useData, courseName, url, pin, type Graph, type Meta } from './api'
import { Learn } from './Learn'
import { Research } from './Research'
import { Ask } from './Sources'
import { Materials } from './Materials'
import './style.css'

const query = new URLSearchParams(location.search)
const route = location.pathname
function Course({ meta }: { meta: Meta }) {
  const { data, error } = useData<Graph>(url('/api/graph', pin(meta)))
  if (!data) return <p className="reader">{error || '正在读取课程…'}</p>
  if (route === '/insights') return <Research meta={meta} graph={data} />
  if (route === '/ask') {
    const node = data.nodes.find((n) => n.id === query.get('concept_id'))
    const v = query.get('view')
    return node ? (
      <Ask id={node.id} name={node.name} p={pin(meta, v === 'ppt' || v === 'sub' ? v : 'merged')} />
    ) : (
      <p className="reader">请从知识点进入问答。</p>
    )
  }
  return <Learn meta={meta} all={data} />
}

function App() {
  const { data, error } = useData<{ courses: Meta[]; current: string[]; materials: boolean }>('/api/meta?history=1')
  const courses = data?.courses || []
  const current = courses.filter((c) => data?.current.includes(c.release_id))
  const reading = route === '/materials'
  const rid = query.get('release_id')
  const meta = rid
    ? courses.find((c) => c.release_id === rid)
    : current.find((c) => c.purpose === (route === '/insights' ? 'experiment' : 'learning')) ||
      current.find((c) => c.purpose === 'trial') || current[0]
  const p: Record<string, string> = meta ? pin(meta) : {}
  return (
    <>
      <header className="top">
        <a href="/" className="brand">
          <svg viewBox="0 0 36 36" width="33" height="33" fill="none">
            <path d="M18 5 5 25l23 4L18 5Zm0 0-1 15-12 5m12-5 11 9" stroke="#90b6ff" strokeWidth="2" />
            <g fill="#fff">
              <circle cx="18" cy="5" r="4" />
              <circle cx="5" cy="25" r="4" />
              <circle cx="28" cy="29" r="4" />
            </g>
            <circle cx="17" cy="20" r="4" fill="#6ce5bd" />
          </svg>
          课程知识图谱
        </a>
        <nav>
          <a className={!reading && route !== '/insights' ? 'on' : ''} href={reading ? '/' : url('/', p)}>
            学习
          </a>
          <a className={route === '/insights' ? 'on' : ''} href={reading ? '/insights' : url('/insights', p)}>
            研究
          </a>
          {(reading || data?.materials) && <a className={reading ? 'on' : ''} href="/materials">课程资料</a>}
        </nav>
        {!reading && meta && (
          <div className="course">
            <span className="trial">{meta.purpose === 'trial' ? '试跑' : meta.purpose === 'learning' ? '学习版' : '实验版'}</span>
            <select
              aria-label="课程与版本"
              value={meta.release_id}
              onChange={(e) =>
                location.assign(url(route === '/ask' ? '/' : route, { release_id: e.target.value }))
              }
            >
              {courses.map((c) => (
                <option key={c.release_id} value={c.release_id}>
                  {courseName(c)} · {c.purpose === 'experiment' ? '实验 ' : c.purpose === 'learning' ? '学习 ' : '试跑 '}
                  {!current.includes(c) && '历史 '}
                  {c.scope_id.endsWith('demo')
                    ? (c.scope_id.endsWith(':search-demo')?'查找样例 ':'合成小图 ') + c.release_id.slice(-5)
                    : c.release_id.slice(-6)}
                </option>
              ))}
            </select>
          </div>
        )}
      </header>
      {reading ? <Materials /> : meta ? (
        <Course meta={meta} />
      ) : (
        <main className="reader">
          <h1>
            {error ? '服务暂时不可用' : !data ? '正在读取版本…' : rid ? '此版本不可用' : '还没有已发布的课程'}
          </h1>
          <p>
            {error ||
              (rid ? '请重新选择课程版本。' : '请先在本机校验并发布课程包。可运行离线演示，无需在线凭据。')}
          </p>
          <a href="/">重新加载</a>　<a href="/health">检查本地环境 ↗</a>
        </main>
      )}
    </>
  )
}
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
