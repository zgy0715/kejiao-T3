import type { Meta, Params, View } from './api'

type Release = Pick<Meta,'course_id'|'release_id'|'purpose'|'chapters'|'views'>

export const pin = (m: Release, view: View = 'merged') => ({
  course: m.course_id,
  release_id: m.release_id,
  view,
  snapshot_id: m.views[view]!,
})

export function resolveRelease<T extends Release>(query: URLSearchParams,courses: T[],current: T[],route: string): T|undefined {
  const course=query.get('course'), chapter=query.get('chapter'), rid=query.get('release_id')
  const matches=(c:T)=>(!course||c.course_id===course)&&(!chapter||c.chapters.includes(chapter))
  if (rid) return courses.find(c=>c.release_id===rid&&matches(c))
  const eligible=current.filter(matches)
  const purpose=route==='/insights'?'experiment':'learning'
  const selected=eligible.find(c=>c.purpose===purpose)
  if (selected || course&&['/learn','/ask','/insights'].includes(route)) return selected
  return eligible.find(c=>c.purpose==='trial')||eligible[0]
}

export function originParams(query: URLSearchParams): Params {
  const context:Params={}
  for (const key of ['map_course','map_bridge','map_view']) {
    const value=query.get(key)
    if (value) context[key]=value
  }
  if (query.get('graph_scope')==='full') context.graph_scope='full'
  return context
}

function selectedView(query: URLSearchParams, meta: Release): View {
  const value=query.get('view')
  return (value==='ppt'||value==='sub')&&meta.views[value]?value:'merged'
}

export function learningTarget(query: URLSearchParams, meta: Release|undefined, route: string): Params {
  const target:Params={}
  if (meta&&(['/learn','/ask'].includes(route)||route==='/materials'&&(query.has('release_id')||query.has('chapter')))) {
    Object.assign(target,pin(meta,selectedView(query,meta)),originParams(query))
    for (const key of ['concept_id','relation_id','layout']) {
      const value=query.get(key)
      if (value) target[key]=value
    }
  } else {
    const course=query.get('course')
    const chapter=query.get('chapter')
    const view=query.get('view')
    if (course) target.course=course
    if (chapter) target.chapter=chapter
    if (view==='merged'||view==='ppt'||view==='sub') target.view=view
  }
  return target
}

export function materialTarget(query: URLSearchParams,meta: Release|undefined,route: string): Params {
  const target=learningTarget(query,meta,route)
  const chapter=query.get('chapter')||(meta&&meta.chapters.length===1&&['/learn','/ask'].includes(route)?meta.chapters[0]:undefined)
  if (chapter) target.chapter=chapter
  return target
}

export function materialMatches(book: {course_id:string;chapter_id:string},query: URLSearchParams) {
  return (!query.get('course')||book.course_id===query.get('course'))&&
    (!query.get('chapter')||book.chapter_id===query.get('chapter'))
}

export function recordSelection(
  query: URLSearchParams, meta: Release, view: View, full: boolean,
  selection: {kind:'concept'|'relation';id:string}|null,
): Params {
  const origin=originParams(query)
  delete origin.graph_scope
  return {...pin(meta,view),...origin,...(full?{graph_scope:'full'}:{}),
    ...(selection?{[selection.kind==='concept'?'concept_id':'relation_id']:selection.id}:{})}
}

export const NAVIGATION_EVENT='kg-navigation'

export function replaceNavigation(next: string) {
  if (next===location.pathname+location.search) return
  history.replaceState(null,'',next)
  window.dispatchEvent(new Event(NAVIGATION_EVENT))
}
