const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const context=vm.createContext({URL});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../channel-competitors.js'),'utf8'),context);
test('handles are readable without expanding the saved encoded address',()=>{
  const source='https://www.youtube.com/@'+encodeURIComponent('КосмическийСтранник');
  const item={source_url:source,url:'https://www.youtube.com/channel/UC'+'a'.repeat(22)};
  const address=context.competitorAddress(item);
  assert.equal(address.label,'@КосмическийСтранник');assert.equal(address.title,'https://www.youtube.com/@КосмическийСтранник');
  assert.equal(item.source_url,source);
});
test('custom and user channel paths remain accurate and omit protocol and query noise',()=>{
  for(const prefix of ['c','user']){
    const address=context.competitorAddress({source_url:`https://www.youtube.com/${prefix}/channelName/?feature=shared`});
    assert.equal(address.label,`${prefix}/channelName`);assert.match(address.title,/feature=shared/);
  }
});
test('canonical IDs and malformed addresses have a compact safe fallback',()=>{
  for(const source of ['https://www.youtube.com/channel/UC'+'a'.repeat(22),'https://www.youtube.com/@broken%E0%A4%A','invalid','https://example.test/channel']){
    assert.equal(context.competitorAddress({url:source}).label,'YouTube');
  }
});
// The round YouTube button at the foot of the sidebar was removed on 2 December 2026 (2d81fd8); the shared competitors
// open from the round button of the «Тренди» page (trending-videos.js .trend-competitors).
test('the trends page has a competitors button that opens the shared competitors with the cursor in the link field',()=>{
  const html=fs.readFileSync(path.join(__dirname,'../index.html'),'utf8');
  assert.doesNotMatch(html,/id="competitors-open"/);
  const trending=fs.readFileSync(path.join(__dirname,'../trending-videos.js'),'utf8');
  assert.match(trending,/<button type="button" class="[^"]*\btrend-competitors\b[^"]*" title="Конкуренти"/);
  assert.match(trending,/root\.querySelector\('\.trend-competitors'\)[\s\S]{0,120}onclick=\(\)=>openCompetitorsWindow\(\)/);
  const opened=[];
  const page=vm.createContext({URL,document:{getElementById:()=>null}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../channel-competitors.js'),'utf8'),page);
  const body={querySelector:()=>'list'};
  page.modal=title=>opened.push(title);page.$=()=>body;
  page.bindChannelCompetitors=(channel,panel,endpoint,focus)=>opened.push([channel,panel,endpoint,focus]);
  page.openCompetitorsWindow();
  assert.deepEqual(opened,['Конкуренти',[null,'list','/api/competitors',true]]);
});
