const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../app.js'),'utf8');
test('repeated video sound uses one continuous audio run',()=>{
  const clips=[{id:'a',kind:'video',stream_looped:true,asset_id:'v',start:0,duration:3,trim_start:0},{id:'b',kind:'video',stream_looped:true,asset_id:'v',start:3,duration:3,trim_start:0}];
  const context=vm.createContext({seconds:x=>Number(x)||0,isUniversal:()=>true,universalClips:()=>clips,memoForProject:(_key,fn)=>fn()});
  vm.runInContext(source.slice(source.indexOf('function streamBufferedVideo('),source.indexOf('function buildAudioNodes('))+source.slice(source.indexOf('function audioRuns('),source.indexOf('function syncLoop(')),context);
  const runs=context.audioRuns();assert.equal(runs.get('a').owner,'a');assert.equal(runs.get('b').owner,'a');assert.equal(runs.get('a').end,6);
  assert.equal(context.streamBufferedVideo({kind:'video',stream_looped:true,duration:121}),false);
});
