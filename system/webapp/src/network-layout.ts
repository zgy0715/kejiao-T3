type Node = { id: string; name: string }
type Edge = { key: [string, string, string] }
type Point = { x: number; y: number }
type Tile = { points: Map<string, Point>; width: number; height: number }

function tile(points: Map<string, Point>): Tile {
  const values = [...points.values()]
  const minX = Math.min(...values.map(p => p.x))
  const minY = Math.min(...values.map(p => p.y))
  const width = Math.max(...values.map(p => p.x)) - minX + 2
  const height = Math.max(...values.map(p => p.y)) - minY + 2
  return {
    points: new Map([...points].map(([id, p]) => [id, { x: p.x - minX + 1, y: p.y - minY + 1 }])),
    width, height,
  }
}

function componentTile(ids: string[], neighbours: Map<string, Set<string>>): Tile {
  const points = new Map<string, Point>()
  const radius = ids.length > 300 ? ids.length / (2 * Math.PI) : Math.max(0.6, Math.sqrt(ids.length) / 2)
  ids.forEach((id, i) => {
    const angle = 2 * Math.PI * i / ids.length
    points.set(id, { x: radius * Math.cos(angle), y: radius * Math.sin(angle) })
  })
  // Bound quadratic relaxation for very large connected components. The overview
  // remains navigable through zoom, the chapter filter and the local branch view.
  const steps = ids.length <= 300 ? Math.min(75, Math.floor(600000 / ids.length ** 2)) : 0
  const links = ids.flatMap(id => [...neighbours.get(id)!].sort()
    .filter(other => id < other).map(other => [id, other] as const))
  for (let step = 0; step < steps; step++) {
    const force = new Map(ids.map(id => [id, { x: 0, y: 0 }]))
    const apply = (a: string, b: string, strength: (distance: number) => number) => {
      const p = points.get(a)!, q = points.get(b)!
      const dx = p.x - q.x, dy = p.y - q.y
      const distance = Math.max(0.001, Math.hypot(dx, dy))
      const magnitude = strength(distance) / distance
      const x = dx * magnitude, y = dy * magnitude
      const left = force.get(a)!, right = force.get(b)!
      left.x += x
      left.y += y
      right.x -= x
      right.y -= y
    }
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) apply(ids[i], ids[j], d => 0.7 / d)
    }
    for (const [a, b] of links) apply(a, b, d => -0.9 * (d - 1))
    const temperature = 0.4 * (1 - step / steps) + 0.02
    for (const id of ids) {
      const p = points.get(id)!, f = force.get(id)!
      const factor = Math.min(1, temperature / Math.max(0.001, Math.hypot(f.x, f.y)))
      p.x += f.x * factor
      p.y += f.y * factor
    }
  }
  return tile(points)
}

/** Deterministic display positions for the dense full network, independent of published coordinates. */
export function layoutNetwork(nodes: Node[], edges: Edge[], aspect: number) {
  const names = new Map(nodes.map(n => [n.id, n.name]))
  const ids = [...names.keys()].sort()
  const neighbours = new Map(ids.map(id => [id, new Set<string>()]))
  for (const { key: [a, , b] } of edges) {
    if (neighbours.has(a) && neighbours.has(b)) {
      neighbours.get(a)!.add(b)
      neighbours.get(b)!.add(a)
    }
  }
  const labelOrder = [...ids].sort((a, b) => neighbours.get(b)!.size - neighbours.get(a)!.size
    || names.get(a)!.localeCompare(names.get(b)!) || a.localeCompare(b))
  const remaining = new Set(ids)
  const components: string[][] = [], isolated: string[] = []
  for (const id of ids) {
    if (!remaining.delete(id)) continue
    const members = [id]
    for (const member of members) {
      for (const other of [...neighbours.get(member)!].sort()) {
        if (remaining.delete(other)) members.push(other)
      }
    }
    if (members.length === 1) isolated.push(id)
    else components.push(members.sort())
  }
  components.sort((a, b) => b.length - a.length || a[0].localeCompare(b[0]))
  const tiles = components.map(component => componentTile(component, neighbours))
  if (isolated.length) {
    const columns = Math.ceil(Math.sqrt(isolated.length * Math.max(0.7, aspect)))
    tiles.push(tile(new Map(isolated.map((id, i) => [id, { x: i % columns * 1.5, y: Math.floor(i / columns) }]))))
  }
  const positions = new Map<string, Point>()
  if (!tiles.length) return { positions, labelOrder }
  const area = tiles.reduce((sum, t) => sum + t.width * t.height, 0)
  const shelfWidth = Math.max(...tiles.map(t => t.width), Math.sqrt(area * Math.max(0.7, aspect)))
  let x = 0, y = 0, shelfHeight = 0
  for (const t of tiles) {
    if (x && x + t.width > shelfWidth) {
      x = 0
      y += shelfHeight
      shelfHeight = 0
    }
    for (const [id, point] of t.points) positions.set(id, { x: x + point.x, y: y + point.y })
    x += t.width
    shelfHeight = Math.max(shelfHeight, t.height)
  }
  const values = [...positions.values()]
  const centerX = (Math.min(...values.map(p => p.x)) + Math.max(...values.map(p => p.x))) / 2
  const centerY = (Math.min(...values.map(p => p.y)) + Math.max(...values.map(p => p.y))) / 2
  for (const p of values) {
    p.x -= centerX
    p.y -= centerY
  }
  return { positions, labelOrder }
}
