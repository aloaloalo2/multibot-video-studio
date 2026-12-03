const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../app.js'),'utf8');
test('repeated video sound uses one continuous audio run',()=>{
  const clips=[{id:'a',kind:'video',stream_looped:true,asset_id:'v',start:0,duration:3,trim_start:0},{id:'b',kind:'video',stream_looped:true,asset_id:'v',start:3,duration:3,trim_start:0}];
  const context=vm.createContext({seconds:x=>Number(x)||0,isUniversal:()=>true,universalClips:()=>clips,memoForProject:(_key,fn)=>fn(),state:{channel:{settings:{}}}});
  vm.runInContext(source.slice(source.indexOf('function streamBufferedVideo('),source.indexOf('function buildAudioNodes('))+source.slice(source.indexOf('function streamPlayback('),source.indexOf('function loopBuffer('))+source.slice(source.indexOf('function audioRuns('),source.indexOf('function syncLoop(')),context);
  const runs=context.audioRuns();assert.equal(runs.get('a').owner,'a');assert.equal(runs.get('b').owner,'a');assert.equal(runs.get('a').end,6);
  assert.equal(context.streamBufferedVideo({kind:'video',stream_looped:true,duration:121}),false);
});
test('an ordinary film plays its voice and music through the elements even with repeat on',()=>{
  // user, 2 December 2026: «відкриваю, музики нема, озвучки нема… нічого не чую»
  const voice={id:'v',kind:'audio',asset_id:'a',start:0,duration:738,trim_start:0},music={id:'m',kind:'audio',asset_id:'b',start:0,duration:738,trim_start:0};
  let clips=[voice,music];
  const context=vm.createContext({seconds:x=>Number(x)||0,isUniversal:()=>true,universalClips:()=>clips,memoForProject:(_key,fn)=>fn(),
    state:{channel:{settings:{}}},repeatTimeline:true,timelineOrigin:()=>0,timelineSpan:()=>738});
  vm.runInContext(source.slice(source.indexOf('function streamBufferedVideo('),source.indexOf('function buildAudioNodes('))+source.slice(source.indexOf('function streamPlayback('),source.indexOf('function loopBuffer('))+source.slice(source.indexOf('function audioRuns('),source.indexOf('function syncLoop(')),context);
  assert.equal(context.loopsWholeTimeline(voice),false);
  assert.equal(context.loopsWholeTimeline(music),false);
  clips=[{...voice,id:'r1',duration:369},{...voice,id:'r2',start:369,duration:369}];
  assert.equal(context.audioRuns().size,0);
  context.state.channel.settings.stream_24_7=true;clips=[voice,music];
  assert.equal(context.loopsWholeTimeline(music),true);   // a 24/7 stream keeps its gapless loop
  context.repeatTimeline=false;
  assert.equal(context.loopsWholeTimeline(music),false);
});
test('opening a project: only a stream shows the repeat button and repeats, by itself or by the saved choice',()=>{
  assert.match(source,/const stream=streamPlayback\(\);\$\('timeline-repeat'\)\.hidden=!stream;/);
  assert.match(source,/repeatTimeline=stream&&\(state\.channel\?\.settings\?\.stream_24_7===true\|\|savedTimelineRepeat\(\)\);updateTimelineRepeat\(\);/);
  assert.doesNotMatch(source,/\{repeatTimeline=true;updateTimelineRepeat\(\);\}/);
});
