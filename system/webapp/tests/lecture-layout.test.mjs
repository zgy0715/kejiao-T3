import assert from 'node:assert/strict'
import test from 'node:test'
import { layoutConnections } from '../src/lecture-geometry.ts'

const node = (id,x,y,width=80,height=40) => ({id, center:{x,y}, size:{width,height}})
const edge = (id,from,to,x,y) => ({id,from,to,anchor:{x,y}, route:'curve', labelSize:{width:44,height:24}})

test('a relationship detours past an intervening concept and retains a label outside all pills', () => {
  const nodes = [node('a',70,100),node('b',330,100),node('obstacle',200,100,100,60)]
  const [result] = layoutConnections(nodes,[edge('e','a','b',200,100)],{width:400,height:210})
  assert.ok(result.shape.points.every(p => !(p.x>150 && p.x<250 && p.y>70 && p.y<130)))
  assert.ok(result.label)
  const p=result.label
  assert.ok(nodes.every(n => Math.abs(p.x-n.center.x) >= (n.size.width+44)/2 ||
                              Math.abs(p.y-n.center.y) >= (n.size.height+24)/2))
})

test('labels occupy distinct space and a crowded relationship stays available as a line', () => {
  const nodes = [node('a',45,35,70,36),node('b',135,35,70,36)]
  const edges=[edge('one','a','b',90,35),edge('two','b','a',90,35)]
  const results=layoutConnections(nodes,edges,{width:180,height:70})
  assert.equal(results.length,2)
  assert.ok(results.every(r=>r.shape.d.startsWith('M')))
  assert.equal(results.filter(r=>r.label).length,0)
})

test('a cross-theme connection uses the space outside an intervening theme', () => {
  const nodes = [
    {...node('a',65,120),group:'first'},
    {...node('b',535,120),group:'last'},
  ]
  const zones=[
    {id:'first',left:10,right:130,top:35,bottom:205},
    {id:'middle',left:185,right:415,top:35,bottom:205},
    {id:'last',left:470,right:590,top:35,bottom:205},
  ]
  const [result]=layoutConnections(nodes,[edge('cross','a','b',300,120)],{width:600,height:240},[],zones)
  for (let i=1;i<result.shape.points.length;i++) {
    const a=result.shape.points[i-1],b=result.shape.points[i]
    for (let t=0;t<=1;t+=.02) {
      const x=a.x+(b.x-a.x)*t,y=a.y+(b.y-a.y)*t
      assert.ok(!(x>185&&x<415&&y>35&&y<205))
    }
  }
})
