export type Point = { x: number; y: number }
export type Size = { width: number; height: number }
export type Route = 'curve' | 'left' | 'right'

export function connect(a: Point, b: Point, label: Point, fromSize: Size, toSize: Size, width: number, route: Route) {
  if (route !== 'curve') {
    const rail = route === 'left' ? 8 : width - 8
    const sign = route === 'left' ? -1 : 1
    const from = { x: a.x + sign * (fromSize.width / 2 + 4), y: a.y }
    const to = { x: b.x + sign * (toSize.width / 2 + 4), y: b.y }
    return { from, to, d: `M${from.x} ${from.y} L${rail} ${from.y} L${rail} ${to.y} L${to.x} ${to.y}` }
  }
  const c = { x: 2 * label.x - (a.x + b.x) / 2, y: 2 * label.y - (a.y + b.y) / 2 }
  const at = (t: number) => ({
    x: (1-t)*(1-t)*a.x + 2*t*(1-t)*c.x + t*t*b.x,
    y: (1-t)*(1-t)*a.y + 2*t*(1-t)*c.y + t*t*b.y,
  })
  const outside = (p: Point, center: Point, size: Size) =>
    Math.abs(p.x-center.x) > size.width/2 + 4 || Math.abs(p.y-center.y) > size.height/2 + 4
  let t0 = 0, t1 = 1
  for (let i=0; i<=120; i++) {
    if (outside(at(i/120), a, fromSize)) { t0=i/120; break }
  }
  for (let i=120; i>=0; i--) {
    if (outside(at(i/120), b, toSize)) { t1=i/120; break }
  }
  if (t0 >= t1) return { from: a, to: b, d: `M${a.x} ${a.y} L${b.x} ${b.y}` }
  const from = at(t0), to = at(t1)
  const control = {
    x: from.x + (t1-t0)*((1-t0)*(c.x-a.x)+t0*(b.x-c.x)),
    y: from.y + (t1-t0)*((1-t0)*(c.y-a.y)+t0*(b.y-c.y)),
  }
  return { from, to, d: `M${from.x} ${from.y} Q${control.x} ${control.y} ${to.x} ${to.y}` }
}
