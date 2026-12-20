import { useState } from 'react'
import type { Concept, Meta } from './api'

type Row = {
  course: string
  name: string
  id?: string
  key: string
  note: string
  level?: number
  time?: string
  version?: string
}
type Entry = { note: string; level: number; imports?: Row[] }
export type Notes = Record<string, Entry>
export const keyFor = (course: string) => 'kg.learn.v2.' + course
export function loadNotes(meta: Meta): Notes {
  try {
    const course=meta.course_id
    const notes:Notes=JSON.parse(localStorage.getItem(keyFor(course)) || '{}') ?? {}
    for (const [id,target] of Object.entries(meta.redirects)) {
      const earlier=notes[id]
      if(!earlier || id===target) continue
      if(!notes[target]) notes[target]={...earlier}
      else {
        const current=notes[target]
        const imports=[...(current.imports??[])]
        if(!imports.some(r=>r.key===id)) imports.push({course,key:id,id,name:id,note:earlier.note,
          level:earlier.level,version:'v2'})
        notes[target]={...current,imports}
      }
    }
    return notes
  } catch {
    return {}
  }
}
function legacy(course: string) {
  const prefix = 'kg.note.' + course + '.'
  const items: Row[] = []
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith(prefix))
      items.push({ course, key, name: key.slice(prefix.length), note: localStorage.getItem(key) || '' })
  }
  const old = JSON.parse(localStorage.getItem('kg.progress.v1') || '{}')
  for (const [name, level] of Object.entries(old[course] ?? {})) {
    if (typeof level === 'number')
      items.push({ course, key: 'kg.progress.v1.' + name, name, note: '', level, version:'v1' })
  }
  return items
}
function parse(text: string, course: string): Row[] {
  const rows = JSON.parse(text)
  if (
    !Array.isArray(rows) ||
    rows.some(
      (r) =>
        !r ||
        r.course !== course ||
        typeof r.name !== 'string' ||
        typeof r.note !== 'string' ||
        typeof r.key !== 'string' ||
        (r.level !== undefined && ![0, 1, 2].includes(r.level)),
    )
  )
    throw Error()
  return rows
}
export const levels = ['未学', '在学', '已会']
export function Notebook({ id, notes, save }: { id: string; notes: Notes; save: (notes: Notes) => void }) {
  const entry = notes[id] || { note: '', level: 0 }
  const update = (part: Partial<Entry>) => save({ ...notes, [id]: { ...entry, ...part } })
  const [last, setLast] = useState('')
  return (
    <div className="notes">
      <h3>掌握程度</h3>
      <div className="switch">
        {levels.map((label, i) => (
          <button key={i} aria-pressed={entry.level === i} onClick={() => update({ level: i })}>
            {label}
          </button>
        ))}
      </div>
      <h3>我的笔记</h3>
      <textarea
        aria-label="我的笔记"
        placeholder="写下思路，自动保存在本机…"
        value={entry.note}
        onChange={(e) => update({ note: e.target.value })}
      />
      <button
        disabled={!entry.note}
        onClick={() => {
          setLast(entry.note)
          update({ note: '' })
        }}
      >
        清空笔记
      </button>
      {last && (
        <button
          onClick={() => {
            update({ note: last })
            setLast('')
          }}
        >
          撤销清空
        </button>
      )}
      {entry.imports?.map((r, i) => (
        <details key={i}>
          <summary>
            导入记录 {i + 1} · {r.name}
          </summary>
          <small>
            {r.version || '版本未知'} · {r.time || '时间未知'} · {r.key}
          </small>
          <p>{r.note}</p>
          {r.note && (
            <button onClick={() => update({ note: [entry.note, r.note].filter(Boolean).join('\n') })}>
              追加到笔记
            </button>
          )}
          {r.level !== undefined && (
            <button onClick={() => update({ level: r.level })}>使用「{levels[r.level]}」</button>
          )}
        </details>
      ))}
    </div>
  )
}

export function Migration({
  meta,
  nodes,
  notes,
  save,
}: {
  meta: Meta
  nodes: Concept[]
  notes: Notes
  save: (n: Notes) => void
}) {
  const [rows, set] = useState<Row[]>([])
  const [targets, select] = useState<string[]>([])
  const [notice, status] = useState('')
  const [undo, backup] = useState<{ before: Notes; after: Notes }>()
  const preview = (items: Row[]) => {
    set(items)
    status(items.length ? '' : '没有可导入记录')
    select(
      items.map((r) => {
        const id = r.id && (meta.redirects[r.id] || r.id)
        const matches = nodes.filter((n) => (id ? n.id === id : n.names.includes(r.name)))
        return matches.length === 1 ? matches[0].id : ''
      }),
    )
  }
  return (
    <details className="migrate">
      <summary>迁移学习记录</summary>
      <p>仅导入本课程。重名和拆分项需认领。冲突记录会保留各版本。</p>
      <button
        onClick={() => {
          try {
            preview(legacy(meta.course_id))
          } catch {
            status('旧记录格式错误')
          }
        }}
      >
        读取本站旧记录
      </button>
      <input
        aria-label="导入旧记录"
        type="file"
        accept=".json"
        onChange={async (e) => {
          const f = e.target.files?.[0]
          if (f)
            try {
              preview(parse(await f.text(), meta.course_id))
            } catch {
              preview([])
              status('文件格式或课程不匹配')
            }
        }}
      />
      {rows.map((r, i) => (
        <div key={i}>
          <strong>{r.name}</strong> {r.level !== undefined && levels[r.level]}
          <p>{r.note}</p>
          <select
            aria-label={r.name + ' 的归属'}
            value={targets[i]}
            onChange={(e) => select(targets.map((v, k) => (k === i ? e.target.value : v)))}
          >
            <option value="">待认领</option>
            {nodes.map((n) => (
              <option key={n.id} value={n.id}>
                {n.name} · {n.id.slice(-5)}
              </option>
            ))}
          </select>
        </div>
      ))}
      {!!rows.length && (
        <button
          onClick={() => {
            const next = { ...notes }
            let count = 0
            rows.forEach((r, i) => {
              const id = targets[i]
              if (
                !id ||
                Object.values(next).some((n) =>
                  n.imports?.some((x) => JSON.stringify(x) === JSON.stringify(r)),
                )
              )
                return
              const entry = next[id] || { note: r.note, level: r.level ?? 0 }
              if(!notes[id] && entry.imports && !entry.imports.some(x=>x.level!==undefined) && r.level!==undefined)
                entry.level=r.level
              next[id] = { ...entry, imports: [...(entry.imports || []), r] }
              count++
            })
            if (count) {
              backup({ before: notes, after: next })
              save(next)
            }
            status('新导入 ' + count + ' 条，待认领 ' + targets.filter((t) => !t).length + ' 条')
          }}
        >
          确认导入
        </button>
      )}
      {undo && (
        <button
          disabled={notes !== undo.after}
          onClick={() => {
            save(undo.before)
            backup(undefined)
            status('已撤销')
          }}
        >
          撤销本次导入
        </button>
      )}
      <p role="status">{notice}</p>
    </details>
  )
}
