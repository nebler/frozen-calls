import {readFileSync} from 'node:fs'
import {runInNewContext} from 'node:vm'
const script=readFileSync('index.html','utf8').split('<script>')[1].split('</script>')[0]
const widths=[]
const g={clearRect(){},moveTo(){},lineTo(){},beginPath(){},stroke(){widths.push(this.lineWidth)}}
const state={points:[[1,0,10,'A'],[2,1,10,'A'],[3,2,1,'B'],[4,3,19,'B']],phase:'matched'}
await runInNewContext(script,{document:{querySelector(){return {getContext(){return g}}}},fetch:async()=>({json:async()=>state})})
if(!(widths.at(-1)>3*widths[1]))throw Error('flat and steep strokes have too little contrast: '+widths)
