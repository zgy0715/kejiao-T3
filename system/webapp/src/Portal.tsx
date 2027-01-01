import { createRoot } from 'react-dom/client'
import { StrictMode, useEffect, useState } from 'react'
import { useData, courseName, url, pin, type Graph, type Meta } from './api'
import { Learn } from './Learn'
import { LecturePage } from './LecturePage'
import type { LectureMapResult } from './lecture-types'
import { Research } from './Research'
import { RetrospectiveResearch, type StudyCatalog } from './RetrospectiveResearch'
import { Ask } from './Sources'
import { availableQuestionViews } from './question-view'
import { Materials } from './Materials'
import { Pilots } from './Pilots'
import { Library, Archive, type Catalog } from './Library'
import { CourseMap, type CourseMapCatalog } from './CourseMap'
import { learningTarget, materialTarget, NAVIGATION_EVENT, originParams, resolveRelease } from './navigation'
import './style.css'
import './maps.css'

function Course({ meta, query, route }: { meta: Meta; query: URLSearchParams; route: string }) {
  const { data, error } = useData<Graph>(url('/api/graph', pin(meta)))
  const lessonEnabled = route !== '/insights' && route !== '/ask' && query.get('layout') !== 'classic'
  const lesson = useData<LectureMapResult>(lessonEnabled ? url('/api/lecture-map',pin(meta)) : null)
  if (!data) return error ? (
    <main className="reader"><h1>课程暂时无法读取</h1><p role="alert">{error}</p>
      <button onClick={()=>location.reload()}>重试当前课程</button></main>
  ) : <p className="reader" role="status">正在读取课程…</p>
  if (route === '/insights') return <Research meta={meta} graph={data} />
  if (route === '/ask') {
    const node = data.nodes.find((n) => n.id === query.get('concept_id'))
    if (!node) return <main className="reader"><h1>当前版本没有所选问答知识点</h1><p>请从本章图谱选择一个知识点进入问答。</p>
      <a href={url('/learn',{...pin(meta),...originParams(query)})}>返回当前章节图谱</a></main>
    const v = query.get('view')
    const view = v === 'ppt' || v === 'sub' ? v : 'merged'
    const availableViews = availableQuestionViews(meta.views, node.roles)
    if (!availableViews.includes(view)) return (
      <main className="reader">
        <h1>当前知识点缺少所选来源</h1>
        <p>请选择该知识点已有的课程材料。</p>
        {availableViews.length > 0 && <a href={url('/ask', {...pin(meta, availableViews[0]), ...originParams(query),
          layout:query.get('layout')||'',concept_id: node.id})}>查看可用来源</a>}
      </main>
    )
    return <Ask id={node.id} name={node.name} aliases={node.names} meta={meta} p={pin(meta, view)} availableViews={availableViews}
      context={{...originParams(query),layout:query.get('layout')||''}} />
  }
  if (lessonEnabled && !lesson.data && !lesson.error) return <p className="reader">正在读取讲次布局…</p>
  if (lesson.data?.available) return <LecturePage meta={meta} all={data} initialMap={lesson.data}/>
  return <>{lesson.error && <p className="reader">本讲重点图布局暂不可用，可使用原学习页。</p>}<Learn meta={meta} all={data} /></>
}

function App() {
  const [address,setAddress]=useState(location.pathname+location.search)
  useEffect(()=>{
    const refresh=()=>setAddress(location.pathname+location.search)
    window.addEventListener(NAVIGATION_EVENT,refresh)
    window.addEventListener('popstate',refresh)
    return ()=>{window.removeEventListener(NAVIGATION_EVENT,refresh);window.removeEventListener('popstate',refresh)}
  },[])
  const page=new URL(address,location.origin)
  const route=page.pathname, query=page.searchParams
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
  const meta=resolveRelease(query,courses,current,route)
  const researchCourse = query.get('course') || selectedStudy?.course_id || meta?.course_id || ''
  const researchCourses = Array.from(new Set([...(selectedStudy ? [selectedStudy.course_id] : []), ...current.map(c=>c.course_id)]))
  const navigationQuery=new URLSearchParams(query)
  if (!navigationQuery.has('course') && (map || archive || selectedStudy)) {
    const course=selectedStudy?.course_id||(map?courseMaps.data?.courses[0]?.id:catalog.data?.courses[0]?.id)
    if(course) navigationQuery.set('course',course)
  }
  const learnParams=learningTarget(navigationQuery,meta,route)
  const materialsParams=materialTarget(navigationQuery,meta,route)
  const mapParams={
    course:query.get('map_course')||navigationQuery.get('course')||meta?.course_id||courseMaps.data?.courses[0]?.id||'',
    bridge:query.get('map_bridge')||(map?query.get('bridge')||'':''),
    view:query.get('map_view')||(map?query.get('view')||'':''),
  }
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
          {!!courseMaps.data?.courses.length && <a className={map?'on':''} href={url('/course-map',mapParams)}>{query.has('map_course')?'返回课程地图':'知识地图'}</a>}
          <a className={!standalone && route !== '/insights' ? 'on' : ''} href={url('/learn',learnParams)}>
            学习
          </a>
          <a className={route === '/insights' ? 'on' : ''} href={url('/insights', { course: researchCourse })}>
            研究
          </a>
          {(reading || data?.materials) && <a className={reading ? 'on' : ''} href={url('/materials',materialsParams)}>课程资料</a>}
        </nav>
        {selectedStudy ? <div className="course"><select aria-label="研究课程" value={selectedStudy.course_id}
          onChange={e=>location.assign(url('/insights',{course:e.target.value}))}>{researchCourses.map(id=><option key={id} value={id}>{courseName({course_id:id})}</option>)}</select></div> : !standalone && meta && (
          <div className="course">
            <span className="trial">{meta.purpose === 'trial' ? '试跑' : meta.purpose === 'learning' ? '学习版' : '实验版'}</span>
            <select
              aria-label="课程与版本"
              value={meta.release_id}
              onChange={e=>{
                const next=courses.find(c=>c.release_id===e.target.value)
                if(!next)return
                const origin=query.get('map_course')===next.course_id?originParams(query):{}
                delete origin.graph_scope
                location.assign(url(route==='/insights'?route:'/learn',{...pin(next),...origin}))
              }}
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
      {pilots ? <Pilots /> : reading ? (
        rid&&!data&&error ? <main className="reader"><h1>课程版本暂时无法读取</h1><p role="alert">{error}</p><button onClick={()=>location.reload()}>重试当前页面</button></main> :
        rid&&!data ? <p role="status" className="reader">正在核对课程版本…</p> :
        rid&&!meta ? <main className="reader"><h1>资料所关联的课程版本不可用</h1><a href={url('/course-map',mapParams)}>返回课程地图</a></main> :
        <Materials scope={materialsParams} back={learnParams}/>
      ) : map ? (
        courseMaps.data ? <CourseMap catalog={courseMaps.data} course={query.get('course')||''}/> :
          courseMaps.error ? <main className="reader"><h1>课程地图暂时无法读取</h1><p role="alert">{courseMaps.error}</p><button onClick={()=>location.reload()}>重试当前课程地图</button></main> :
            <p className="reader" role="status">正在读取课程目录…</p>
      ) : home || archive ? (
        home && !courseMaps.data && !courseMaps.error ? <p className="reader">读取正式课程目录…</p> :
        archive ? (catalog.error ? <p className="reader">{catalog.error}</p> : !catalog.data ? <p className="reader">读取课程…</p> : <Archive catalog={catalog.data} />) :
        !catalog.data && !courseMaps.data?.courses.length ? <p className="reader">{catalog.error||'读取课程…'}</p> :
        <Library catalog={catalog.data||{version:'',courses:[]}} courseMaps={courseMaps.data} materials={!!data?.materials} releases={current}
          flagged={courses.filter(c => !current.includes(c) && Object.keys(c.trial_notes).length > 0)} />
      ) : selectedStudy ? <RetrospectiveResearch key={selectedStudy.comparison_id} identity={selectedStudy} /> : waitingStudy ? (
        <main className="reader"><p>正在读取已登记的研究版本…</p></main>
      ) : researchRoute && (retrospective.error || query.has('comparison_id') || !!query.get('course')&&!meta) ? (
        <main className="reader"><h1>{retrospective.error?'研究版本暂时无法读取':query.has('comparison_id')?'所选研究版本不可用':'当前课程暂无已登记的正式研究'}</h1>
          <p>{retrospective.error||'可返回课程地图查看现有章节和研究发布状态。'}</p>
          {retrospective.error?<button onClick={()=>location.reload()}>重试当前研究</button>:<a href={url('/course-map',mapParams)}>返回课程地图</a>}
        </main>
      ) : meta ? (
        <Course meta={meta} query={query} route={route} />
      ) : !data && !error ? (
        <main className="reader" role="status"><h1>正在读取课程版本…</h1><p>正在加载本地课程目录，请稍候。</p></main>
      ) : (
        <main className="reader">
          <h1>
            {error ? '服务暂时不可用' : rid ? '此课程版本不可用' : query.get('course') ? `${courseName({course_id:query.get('course')!})} 暂无正式学习版` : '还没有已发布的课程'}
          </h1>
          <p>
            {error ||
            (rid ? '该版本可能已移除或与所选课程、章节不一致。' : query.get('course') ? '可返回本课程知识地图查看已登记的资料和章节发布状态。' : '请先在本机校验并发布课程包。可运行离线演示，无需在线凭据。')}
          </p>
          {error ? <button onClick={()=>location.reload()}>重试当前页面</button> : <a href={url('/course-map',mapParams)}>返回课程地图</a>}　<a href="/health">检查本地环境 ↗</a>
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
