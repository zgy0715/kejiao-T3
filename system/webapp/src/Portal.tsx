import { createRoot } from 'react-dom/client'
import { StrictMode } from 'react'
import { useData, courseName, url, pin, type Graph, type Meta } from './api'
import { Learn } from './Learn'
import { LecturePage } from './LecturePage'
import type { LectureMapResult } from './lecture-types'
import { Research } from './Research'
import { RetrospectiveResearch, type StudyCatalog } from './RetrospectiveResearch'
import { Ask } from './Sources'
import { Materials } from './Materials'
import { Pilots } from './Pilots'
import { Library, Archive, type Catalog } from './Library'
import { CourseMap, type CourseMapCatalog } from './CourseMap'
import './style.css'
import './maps.css'

const query = new URLSearchParams(location.search)
const route = location.pathname
function Course({ meta }: { meta: Meta }) {
  const { data, error } = useData<Graph>(url('/api/graph', pin(meta)))
  const lessonEnabled = route !== '/insights' && route !== '/ask' && query.get('layout') !== 'classic'
  const lesson = useData<LectureMapResult>(lessonEnabled ? url('/api/lecture-map',pin(meta)) : null)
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
  if (lessonEnabled && !lesson.data && !lesson.error) return <p className="reader">正在读取讲次布局…</p>
  if (lesson.data?.available) return <LecturePage meta={meta} all={data} initialMap={lesson.data}/>
  return <>{lesson.error && <p className="reader">本讲重点图布局暂不可用，可使用原学习页。</p>}<Learn meta={meta} all={data} /></>
}

function App() {
  const { data, error } = useData<{ courses: Meta[]; current: string[]; materials: boolean }>('/api/meta?history=1')
  const courses = data?.courses || []
  const current = courses.filter((c) => data?.current.includes(c.release_id))
  const reading = route === '/materials'
  const archive = route === '/archive'
  const map = route === '/course-map'
  const catalog = useData<Catalog>('/api/archive')
  const courseMaps = useData<CourseMapCatalog>('/api/course-map')
  const rid = query.get('release_id')
  const researchRoute = route === '/insights' && !rid
  const retrospective = useData<StudyCatalog>(researchRoute ? url('/api/studies', {course: query.get('course') || ''}) : null)
  const selectedStudy = retrospective.data?.items.find(s => !query.get('comparison_id') || s.comparison_id === query.get('comparison_id'))
  const waitingStudy = researchRoute && !retrospective.data && !retrospective.error
  const home = route === '/' && !query.size && ((!courseMaps.data&&!courseMaps.error) ||
    !!courseMaps.data?.courses.length || !!catalog.data?.courses.length || !!data?.materials)
  const pilots = route === '/pilots'
  const standalone = reading || home || archive || pilots || map || !!selectedStudy
  const eligible = current.filter(c=>(!query.get('course') || c.course_id===query.get('course')) &&
    (!query.get('chapter') || c.chapters.includes(query.get('chapter')!)))
  const meta = rid
    ? courses.find((c) => c.release_id === rid)
    : eligible.find((c) => c.purpose === (route === '/insights' ? 'experiment' : 'learning')) ||
      eligible.find((c) => c.purpose === 'trial') || eligible[0]
  const p: Record<string, string> = meta ? pin(meta) : {}
  const researchCourse = query.get('course') || selectedStudy?.course_id || meta?.course_id || ''
  const researchCourses = Array.from(new Set([...(selectedStudy ? [selectedStudy.course_id] : []), ...current.map(c=>c.course_id)]))
  return (
    <>
      <header className="top">
        <a href="/" className="brand">
          <svg viewBox="0 0 36 36" width="33" height="33" fill="none">
            <rect width="36" height="36" rx="10" fill="#106b61"/>
            <path d="M18 7 7 25l21 2L18 7Zm0 0-1 13-10 5m10-5 11 7" stroke="#bdebe4" strokeWidth="1.8" />
            <g fill="#fff">
              <circle cx="18" cy="7" r="3" />
              <circle cx="7" cy="25" r="3" />
              <circle cx="28" cy="27" r="3" />
            </g>
            <circle cx="17" cy="20" r="3" fill="#ffdb82" />
          </svg>
          课程知识图谱
        </a>
        <nav>
          {(courseMaps.data?.courses.length || catalog.data?.courses.length || data?.materials) ? <a href="/" className={home || archive ? 'on' : ''}>课程</a> : null}
          {!!courseMaps.data?.courses.length && <a className={map?'on':''} href={url('/course-map',{
            course:query.get('map_course')||query.get('course')||meta?.course_id||courseMaps.data.courses[0].id,
            bridge:query.get('map_bridge')||'',view:query.get('map_view')||'',
          })}>{query.has('map_course')?'返回课程地图':'知识地图'}</a>}
          <a className={!standalone && route !== '/insights' ? 'on' : ''} href={standalone ? '/learn' : url('/learn', p)}>
            学习
          </a>
          <a className={route === '/insights' ? 'on' : ''} href={url('/insights', { course: researchCourse })}>
            研究
          </a>
          {(reading || data?.materials) && <a className={reading ? 'on' : ''} href="/materials">课程资料</a>}
        </nav>
        {selectedStudy ? <div className="course"><select aria-label="研究课程" value={selectedStudy.course_id}
          onChange={e=>location.assign(url('/insights',{course:e.target.value}))}>{researchCourses.map(id=><option key={id} value={id}>{courseName({course_id:id})}</option>)}</select></div> : !standalone && meta && (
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
                  {c.lecture_title ? `${c.lecture_title} · ${c.chunk_count} 个片段` : c.scope_id.endsWith('demo')
                    ? (c.scope_id.endsWith(':search-demo')?'查找样例 ':'合成小图 ') + c.release_id.slice(-5)
                    : c.chunk_count + ' 个片段 · ' + (Object.keys(c.trial_notes).length ? '待复核 ' : '') + c.release_id.slice(-6)}
                </option>
              ))}
            </select>
          </div>
        )}
      </header>
      {pilots ? <Pilots /> : reading ? <Materials /> : map ? (
        courseMaps.data ? <CourseMap catalog={courseMaps.data} course={query.get('course')||''}/> : <p className="reader">{courseMaps.error||'正在读取课程…'}</p>
      ) : home || archive ? (
        home && !courseMaps.data && !courseMaps.error ? <p className="reader">读取正式课程目录…</p> :
        archive ? (catalog.error ? <p className="reader">{catalog.error}</p> : !catalog.data ? <p className="reader">读取课程…</p> : <Archive catalog={catalog.data} />) :
        !catalog.data && !courseMaps.data?.courses.length ? <p className="reader">{catalog.error||'读取课程…'}</p> :
        <Library catalog={catalog.data||{version:'',courses:[]}} courseMaps={courseMaps.data} materials={!!data?.materials} releases={current}
          flagged={courses.filter(c => !current.includes(c) && Object.keys(c.trial_notes).length > 0)} />
      ) : selectedStudy ? <RetrospectiveResearch key={selectedStudy.comparison_id} identity={selectedStudy} /> : waitingStudy ? (
        <main className="reader"><p>正在读取已登记的研究版本…</p></main>
      ) : researchRoute && (retrospective.error || query.has('comparison_id')) ? (
        <main className="reader"><h1>研究版本暂不可用</h1><p>{retrospective.error || '请选择本机已登记的研究版本。'}</p><a href={url('/insights',{course:researchCourse})}>重新选择研究版本</a></main>
      ) : meta ? (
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
