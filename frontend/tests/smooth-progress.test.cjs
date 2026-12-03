const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'..','app.js'),'utf8');
const code=source.slice(source.indexOf('const smoothProgress=new Map();'),source.indexOf('let overviewExportRequest'));
// the export's bar and percent run smoothly and never back (user, 3 December 2026)
function setup(){
  let now=0,frames=[];
  const bar={dataset:{smooth:'j'},style:{},closest:()=>null},text={dataset:{smoothText:'j'},textContent:''};
  const document={querySelectorAll:selector=>selector==='[data-smooth]'?[bar]:[text]};
  const c=vm.createContext({performance:{now:()=>now},requestAnimationFrame:fn=>{frames.push(fn);return frames.length;},document});
  vm.runInContext(code,c);
  const run=seconds=>{const end=now+seconds*1000;while(now<end&&frames.length){now=Math.min(end,now+16);const fn=frames.shift();fn(now);}now=end;};
  return {c,bar,text,run,at:t=>{now=t*1000;},to:value=>vm.runInContext(`progressTo('j',${value})`,c),shown:()=>vm.runInContext("smoothProgress.get('j').shown",c)};
}
test('the bar runs towards each new figure over about the time between figures, without a jump',()=>{
  const h=setup();h.to(10);assert.equal(h.shown(),10);
  h.at(1);h.to(20);h.run(.5);
  assert.ok(h.shown()>13&&h.shown()<17,`half way after half the interval: ${h.shown()}`);
  h.run(.6);assert.equal(h.shown(),20);
  assert.equal(h.text.textContent,'20%');assert.equal(h.bar.style.width,'20.00%');
});
test('a lower figure never pulls the bar or the percent back',()=>{
  const h=setup();h.to(40);h.at(1);h.to(35);h.run(1);
  assert.equal(h.shown(),40);
  h.at(2);h.to(41);h.run(.2);const before=h.shown();h.to(39);h.run(.2);
  assert.ok(h.shown()>=before);
});
test('the percent counts up one by one and shows 100 only when the export reaches it',()=>{
  const h=setup();h.to(0);h.at(1);h.to(99.6);const seen=[];
  for(let i=0;i<80;i++){h.run(.016);seen.push(h.text.textContent);}
  const numbers=seen.map(value=>parseInt(value,10));
  assert.ok(numbers.every((value,i)=>i===0||value>=numbers[i-1]));
  assert.ok(!seen.includes('100%'));
  h.to(100);h.run(1);assert.equal(h.text.textContent,'100%');
});
