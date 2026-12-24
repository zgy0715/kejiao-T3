// Course covers are illustrations, independent of the archived graph data.
export function Cover({database}: {database:boolean}) {
  const points = [[117,38],[67,85],[167,85],[38,135],[93,135],[144,135],[198,135]]
  return <svg viewBox="0 0 240 180" fill="none" aria-hidden="true">
    <g stroke="currentColor" opacity=".16" strokeWidth="1">
      {Array.from({length:15},(_,i)=><path key={i} d={`M${i*25-180} 180l320 -180 M${i*25-90} 0l320 180`}/>)}
    </g>
    <g stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
      {database ? <>
        <path d="M35 82v32l55 31h82l35-20V89M88 72L35 42M170 57l32-19" strokeDasharray="4 4"/>
        {[103,73,43].map(y=><g key={y} transform={`translate(120 ${y+6})`}>
          <path d="M-47 0v22a47 18 0 0 0 94 0V0" fill="currentColor"/>
          <path d="M-45 0v22c0 9 21 16 47 16V4" fill="white" fillOpacity=".4" stroke="none"/>
          <ellipse rx="47" ry="18" fill="#e0defe"/>
          <ellipse rx="32" ry="11" opacity=".42"/>
          <circle cx="28" cy="24" r="3" fill="#ffe789" stroke="none"/>
        </g>)}
        {[[35,73],[205,91],[184,144]].map(([x,y])=><g key={x} transform={`translate(${x} ${y})`}>
          <path d="M-13-6L0-13 13-6V8L0 15-13 8Z" fill="white"/>
          <path d="M0 1l13-7V8L0 15Z" fill="currentColor"/><path d="M-13-6L0 1"/>
        </g>)}
      </> : <>
        <path d="M117 38V60H67V85M117 60h50v25M67 85v25H38v25M67 110h26v25M167 85v25h-23v25M167 110h31v25"/>
        {points.map(([x,y],i)=><g key={x} transform={`translate(${x} ${y})`}>
          <path d="M-16 -8L0-17 16-8V8L0 17-16 8Z" fill={i===0?'#ffde87':'white'}/>
          <path d="M0 1l16-9V8L0 17Z" fill="currentColor"/>
          <path d="M-16-8L0 1V17L-16 8Z" fill="currentColor" fillOpacity=".3"/>
        </g>)}
      </>}
    </g>
  </svg>
}
