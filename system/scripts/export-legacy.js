// Run locally on the old site's origin. Only reads the selected course.
;(() => {
  const course = prompt('输入旧站课程 ID')
  if (!course) return
  const prefix = 'kg.note.' + course + '.'
  const rows = []
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith(prefix))
      rows.push({
        course,
        key,
        name: key.slice(prefix.length),
        note: localStorage.getItem(key),
        time: null,
        version: null,
      })
  }
  const old = JSON.parse(localStorage.getItem('kg.progress.v1') || '{}')
  for (const [name, level] of Object.entries(old[course] || {})) {
    if ([0, 1, 2].includes(level))
      rows.push({ course, key: 'kg.progress.v1.' + name, name, note: '', level, time: null, version: 'v1' })
  }
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' }))
  link.download = 'learning-' + course + '.json'
  link.click()
  URL.revokeObjectURL(link.href)
})()
