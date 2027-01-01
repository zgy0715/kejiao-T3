export type Point = { x: number; y: number }
export type Size = { width: number; height: number }
export type Route = 'curve' | 'left' | 'right'
export type Rect = { left: number; right: number; top: number; bottom: number }
export type ThemeZone = Rect & { id: string }
type Shape = { from: Point; to: Point; d: string; points: Point[] }
type PlottedNode = { id: string; center: Point; size: Size; group?: string }
type PlottedEdge = {
  id: string; from: string; to: string; anchor: Point; route: Route
  labelSize?: Size
}

export function connect(a: Point, b: Point, label: Point, fromSize: Size, toSize: Size, width: number, route: Route): Shape {
  if (route !== 'curve') {
    const rail = route === 'left' ? 8 : width - 8
    const sign = route === 'left' ? -1 : 1
    const from = { x: a.x + sign * (fromSize.width / 2 + 4), y: a.y }
    const to = { x: b.x + sign * (toSize.width / 2 + 4), y: b.y }
    return polyline([from, {x:rail,y:from.y}, {x:rail,y:to.y}, to])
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
  if (t0 >= t1) return polyline([a,b])
  const from = at(t0), to = at(t1)
  const control = {
    x: from.x + (t1-t0)*((1-t0)*(c.x-a.x)+t0*(b.x-c.x)),
    y: from.y + (t1-t0)*((1-t0)*(c.y-a.y)+t0*(b.y-c.y)),
  }
  const points = Array.from({length:61}, (_,i)=>at(t0+(t1-t0)*i/60))
  return { from, to, points, d: `M${from.x} ${from.y} Q${control.x} ${control.y} ${to.x} ${to.y}` }
}

function polyline(points: Point[]): Shape {
  return {from:points[0], to:points[points.length-1], points,
    d:points.map((p,i)=>`${i?'L':'M'}${p.x} ${p.y}`).join(' ')}
}

function rect(center: Point, size: Size, margin=0): Rect {
  return {left:center.x-size.width/2-margin, right:center.x+size.width/2+margin,
    top:center.y-size.height/2-margin, bottom:center.y+size.height/2+margin}
}

function overlaps(a: Rect,b: Rect) {
  return a.left<b.right && a.right>b.left && a.top<b.bottom && a.bottom>b.top
}

function hits(a: Point,b: Point,r: Rect) {
  let start=0, finish=1
  for (const [p,q,min,max] of [[a.x,b.x,r.left,r.right],[a.y,b.y,r.top,r.bottom]]) {
    const distance=q-p
    if (!distance) {
      if (p<min || p>max) return false
      continue
    }
    const t1=(min-p)/distance, t2=(max-p)/distance
    start=Math.max(start,Math.min(t1,t2))
    finish=Math.min(finish,Math.max(t1,t2))
    if (start>finish) return false
  }
  return true
}

const crosses = (path: Point[], boxes: Rect[]) => path.slice(1).some((p,i)=>boxes.some(box=>hits(path[i],p,box)))
const distance = (a: Point,b: Point) => Math.hypot(a.x-b.x,a.y-b.y)
const inside = (p: Point, size: Size) => p.x>=4 && p.x<=size.width-4 && p.y>=4 && p.y<=size.height-4

function exit(node: PlottedNode, toward: Point): Point {
  const dx=toward.x-node.center.x, dy=toward.y-node.center.y
  const t=Math.min(1,(node.size.width/2+4)/Math.abs(dx),(node.size.height/2+4)/Math.abs(dy))
  return {x:node.center.x+t*dx,y:node.center.y+t*dy}
}

function via(from: PlottedNode,to: PlottedNode,bends: Point[]): Shape {
  const points=[from.center,...bends,to.center].filter((p,i,all)=>i===0||distance(p,all[i-1])>0.01)
  if (points.length<2) return polyline([from.center,to.center])
  points[0]=exit(from,points[1])
  points[points.length-1]=exit(to,points[points.length-2])
  return polyline(points)
}

const orientation = (a: Point,b: Point,c: Point) => (b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x)

function lineCrossings(a: Point[],b: Point[]) {
  let count=0
  for (let i=1;i<a.length;i++) for (let j=1;j<b.length;j++) {
    const p=a[i-1],q=a[i],r=b[j-1],s=b[j]
    if (orientation(p,q,r)*orientation(p,q,s)<-0.01 && orientation(r,s,p)*orientation(r,s,q)<-0.01) count++
  }
  return count
}

function routeScore(shape: Shape,prior: Shape[]) {
  const length=shape.points.slice(1).reduce((sum,p,i)=>sum+distance(p,shape.points[i]),0)
  return length+prior.reduce((sum,other)=>sum+lineCrossings(shape.points,other.points)*100,0)
}

/** Only obstructed authored routes need a short detour between clearance corners. */
function detour(from: PlottedNode,to: PlottedNode,boxes: Rect[],bounds: Size): Shape | undefined {
  const vertices=[from.center,to.center,...boxes.flatMap(b=>[
    {x:b.left-1,y:b.top-1},{x:b.right+1,y:b.top-1},
    {x:b.left-1,y:b.bottom+1},{x:b.right+1,y:b.bottom+1},
  ]).filter(p=>inside(p,bounds))]
  const costs=vertices.map((_,i)=>i===0?0:Infinity), previous=vertices.map(()=>-1)
  const remaining=new Set(vertices.map((_,i)=>i))
  while (remaining.size) {
    const i=[...remaining].reduce((best,j)=>costs[j]<costs[best]?j:best)
    if (!Number.isFinite(costs[i])) return
    if (i===1) break
    remaining.delete(i)
    for (const j of remaining) {
      const cost=costs[i]+distance(vertices[i],vertices[j])+8
      if (cost<costs[j] && !crosses([vertices[i],vertices[j]],boxes)) {
        costs[j]=cost
        previous[j]=i
      }
    }
  }
  if (previous[1]===-1) return
  const points=[vertices[1]]
  for (let i=previous[1];i>=0;i=previous[i]) points.unshift(vertices[i])
  return via(from,to,points.slice(1,-1))
}

function along(points: Point[],fraction: number): Point {
  const lengths=points.slice(1).map((p,i)=>distance(points[i],p))
  let remaining=lengths.reduce((a,b)=>a+b,0)*fraction
  for (let i=0;i<lengths.length;i++) {
    if (remaining<=lengths[i] && lengths[i]>0) {
      const t=remaining/lengths[i], a=points[i], b=points[i+1]
      return {x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t}
    }
    remaining-=lengths[i]
  }
  return points[points.length-1]
}

/**
 * Routes preserve the authored positions where safe. Label candidates follow their
 * own path, avoid measured pills/headers and other visible paths, and may be omitted.
 * Supply selected/active edges first to give their labels placement priority.
 */
export function layoutConnections(nodes: PlottedNode[],edges: PlottedEdge[],bounds: Size,headers: Rect[]=[],zones: ThemeZone[]=[]):
    {id:string;shape:Shape;label?:Point}[] {
  const byId=new Map(nodes.map(n=>[n.id,n]))
  const byZone=new Map(zones.map(zone=>[zone.id,zone]))
  const links=edges.flatMap(edge=>{
    const from=byId.get(edge.from), to=byId.get(edge.to)
    if (!from || !to) return []
    return [{edge,from,to,cross:Boolean(from.group&&to.group&&from.group!==to.group)}]
  })
  // Lay out short links within their theme first. Longer links can use the
  // gutters around other themes and yield to these local reading paths.
  links.sort((a,b)=>Number(a.cross)-Number(b.cross)||distance(a.from.center,a.to.center)-distance(b.from.center,b.to.center))
  const routed:{edge:PlottedEdge;shape:Shape}[]=[]
  for (const {edge,from,to,cross} of links) {
    const obstacles=[...nodes.filter(n=>n!==from&&n!==to).map(n=>rect(n.center,n.size,7)),...headers]
    const otherZones=cross?zones.filter(zone=>zone.id!==from.group&&zone.id!==to.group).map(zone=>({
      left:zone.left+1,right:zone.right-1,top:zone.top+1,bottom:zone.bottom-1,
    })):[]
    const blocked=[...obstacles,...otherZones]
    const a=from.center,b=to.center
    const original=connect(a,b,edge.anchor,from.size,to.size,bounds.width,edge.route)
    const parallel=links.filter(link=>[link.from.id,link.to.id].includes(from.id)&&[link.from.id,link.to.id].includes(to.id)).length>1
    const candidates=[original]
    if (!parallel) {
      candidates.unshift(via(from,to,[]))
      candidates.push(via(from,to,[{x:a.x,y:b.y}]),via(from,to,[{x:b.x,y:a.y}]))
    }
    const startZone=byZone.get(from.group||''), endZone=byZone.get(to.group||'')
    if (cross&&startZone&&endZone) {
      const left=a.x<b.x?startZone:endZone, right=a.x<b.x?endZone:startZone
      const top=a.y<b.y?startZone:endZone, bottom=a.y<b.y?endZone:startZone
      if (left.right<right.left) {
        const x=(left.right+right.left)/2
        candidates.push(via(from,to,[{x,y:a.y},{x,y:b.y}]))
      }
      if (top.bottom<bottom.top) {
        const y=(top.bottom+bottom.top)/2
        candidates.push(via(from,to,[{x:a.x,y},{x:b.x,y}]))
      }
    }
    const safe=candidates.filter(shape=>shape.points.every(p=>inside(p,bounds))&&!crosses(shape.points,blocked))
    const prior=routed.map(r=>r.shape)
    const roomy=obstacles.map(r=>({left:r.left-14,right:r.right+14,top:r.top-14,bottom:r.bottom+14}))
    const shape=safe.length?safe.reduce((best,next)=>routeScore(next,prior)<routeScore(best,prior)?next:best):
      detour(from,to,[...roomy,...otherZones],bounds) || detour(from,to,blocked,bounds) ||
      detour(from,to,obstacles,bounds) || original
    routed.push({edge,shape})
  }
  const occupied=[...nodes.map(n=>rect(n.center,n.size,5)),...headers]
  return routed.map(({edge,shape})=>{
    const size=edge.labelSize
    if (!size) return {id:edge.id,shape}
    const others=routed.filter(r=>r.edge!==edge && r.edge.labelSize)
    for (const fraction of [.5,.4,.6,.3,.7,.2,.8,.1,.9]) {
      const point=along(shape.points,fraction)
      const box=rect(point,size,3)
      if (box.left<2 || box.top<2 || box.right>bounds.width-2 || box.bottom>bounds.height-2 ||
          occupied.some(other=>overlaps(box,other)) ||
          others.some(other=>crosses(other.shape.points,[box]))) continue
      occupied.push(box)
      return {id:edge.id,shape,label:point}
    }
    return {id:edge.id,shape}
  })
}
