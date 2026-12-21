import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { checkHealth, type Health } from './health'
import './health.css'

function Network() {
  return (
    <svg className="network" viewBox="0 0 340 220" fill="none" aria-hidden="true">
      <g stroke="currentColor" strokeWidth="1.25">
        <ellipse cx="170" cy="110" rx="152" ry="69" transform="rotate(-20 170 110)" strokeDasharray="3 6" />
        <circle cx="170" cy="110" r="96" opacity=".25" />
        <path d="M33 134 91 77 143 37 230 60 297 105 249 166 150 193 86 157 33 134Z M91 77 86 157 170 110 143 37 M150 193 170 110 230 60 249 166 170 110 91 77 M297 105 170 110" />
      </g>
      <g fill="#e4ecff" stroke="currentColor" strokeWidth="2">
        {[[33,134],[143,37],[230,60],[297,105],[150,193],[86,157]].map(([x,y]) =>
          <circle key={x} cx={x} cy={y} r="6" />)}
      </g>
      <g fill="currentColor">
        <circle cx="91" cy="77" r="11" /><circle cx="249" cy="166" r="12" />
        <circle cx="170" cy="110" r="32" opacity=".14" /><circle cx="170" cy="110" r="21" />
      </g>
      <circle cx="170" cy="110" r="7" fill="white" />
    </svg>
  )
}

function App() {
  const [attempt, setAttempt] = useState(0)
  const [health, setHealth] = useState<Health | null | undefined>(undefined)
  const [checked, setChecked] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 5000)
    let active = true
    checkHealth(controller.signal).catch(() => null).then(result => {
      if (!active) return
      window.clearTimeout(timer)
      setHealth(result)
      setChecked(new Date().toLocaleTimeString('zh-CN', { hour12: false }))
    })
    return () => {
      active = false
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [attempt])

  const busy = health === undefined
  const title = busy ? '正在检查连接' : !health ? '后端未连接' : health.data_ready ? '本地环境已就绪' : '数据目录待初始化'
  return (
    <main>
      <header>
        <svg aria-hidden="true" width="30" height="30" viewBox="0 0 30 30" fill="currentColor">
          <path d="m6 20 9-15 9 15H6l9 6 9-6" fill="none" stroke="currentColor" strokeWidth="2" />
          <circle cx="6" cy="20" r="4"/><circle cx="15" cy="5" r="4"/><circle cx="24" cy="20" r="4"/>
        </svg>
        <a href="/">课程知识图谱</a> <small>PHASE 7 · 本地开发</small>
      </header>
      <section className="hero">
        <div aria-live="polite">
          <span className="label">开发环境检查</span>
          <h1>{title}</h1>
          <p>{busy ? '正在请求本地健康检查接口。' : !health ? '请启动 Flask 并检查端口设置，然后重试。'
            : health.data_ready ? '前后端已连通，数据目录齐全。课程发布状态请返回首页查看。'
            : <>请在 system 目录运行 <code>python -m kg_pipeline init</code>。</>}</p>
          <button disabled={busy} onClick={() => { setHealth(undefined); setAttempt(n => n + 1) }}>
            <svg aria-hidden="true" viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M17 9a7 7 0 1 0-1 5M17 3v6h-6" />
            </svg>
            {busy ? '检查中…' : '重新检查'}
          </button>
        </div>
        <Network />
      </section>
      <dl>
        <div><dt>前端页面</dt><dd>已加载</dd></div>
        <div><dt>后端接口</dt><dd>{busy ? '检查中' : health ? '已连接 · v' + health.version : '连接失败'}</dd></div>
        <div><dt>本地数据目录</dt><dd>{busy ? '检查中' : !health ? '未知' : health.data_ready ? '已初始化' : '目录不完整'}</dd></div>
      </dl>
      <footer>仅检查本地环境，不读取课程内容或调用模型。<span>{checked && !busy && '检查时间 ' + checked}</span></footer>
    </main>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
