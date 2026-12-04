const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../trending-videos.js'),'utf8');
// the length is typed in minutes and sent as words at the channel's pace (script-length.js, e7af528)
const lengthSource=fs.readFileSync(path.join(__dirname,'../script-length.js'),'utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve,reject;return {promise:new Promise((r,j)=>{resolve=r;reject=j;}),resolve:value=>resolve(value),reject:error=>reject(error)};};
function harness({submitReply,recommendation}={}){
  // «Адаптувати під мій стиль» (use_wishes) sits in its own label beside the host choice (cfb60a4)
  const heroLabel={title:'',hidden:false},wishesLabel={title:'',hidden:true},wordsLabel={hidden:false};
  // the rest of the form: the title's language chip, the competitor's caption, the host avatar and our style thumbnails
  // the rest of the form stays hidden until the author picks a channel: none is preselected (ab049b2)
  const parts={'.trend-idea-rest':{hidden:true},'.trend-title-original':{replaceChildren(){},append(){}},'.trend-title-flag':{},'.trend-hero-avatar':{},'.trend-style-strip':{}};
  const fields={channel:{value:'',disabled:false},title:{value:'Exact competitor title',disabled:false,addEventListener(){}},words:{value:'14',disabled:false,dataset:{},closest:selector=>selector==='label'?wordsLabel:null},use_thumbnail:{checked:true,disabled:false},
    use_hero:{checked:true,disabled:false,closest:()=>heroLabel},use_wishes:{checked:false,disabled:false,closest:()=>wishesLabel}};
  const note={hidden:true,textContent:''},button={disabled:false,querySelector:()=>null},calls=[],navigations=[];
  const root={isConnected:true,querySelector:selector=>selector==='.trend-idea-feedback'?note:selector==='[data-wishes-choice]'?wishesLabel:parts[selector]||fields[selector.match(/name="?([^"\]]+)"?\]/)[1]],querySelectorAll:()=>Object.values(fields)};
  const state={channels:[{id:'own',name:'Our channel',hero_reference:{url:'/host.png'}},{id:'other',name:'Other'}],navigation:3,modalGeneration:0};
  const elements={'modal-backdrop':{hidden:false},'modal-body':{querySelector:()=>root},'modal-actions':{querySelector:()=>button,prepend(){}}};
  const h={fields,note,button,calls,navigations,root,state,heroLabel,wishesLabel,action:null,html:'',used:[],pickers:[]};
  const context=vm.createContext({state,bindTitleTranslation:(input,options)=>{h.translation=options;return {refresh(){},dispose(){},translate:async()=>{}};},crypto:{randomUUID:()=> 'stable-request-id'},esc:String,$:id=>elements[id],modal:(title,html,actions)=>{state.modalGeneration++;h.html=html;h.action=actions[0];},closeModal:()=>{state.modalGeneration++;root.isConnected=false;},api:async(path,method='GET',body)=>{
    calls.push({path,method,body});
    if(path==='/api/health')return {trending_use_idea:true};
    if(method==='POST')return submitReply?submitReply.promise:{project_id:'project'};
    return recommendation?recommendation.promise:{target_words:1350,words_per_minute:135};
  },selectChannel:async id=>{navigations.push(['channel',id]);return true;},selectProject:async id=>navigations.push(['project',id]),
    // the channel select is a picture dropdown with the channels' logos (60c8922)
    StudioUI:{picker:(select,options)=>h.pickers.push({select,options})},channelIdentityIcon:channel=>`<i>${channel?.id}</i>`,
    heroAvatar:()=>'',styleStrip:()=>'',titleTranslationOptions:async()=>({channels:{}}),document:{createElement:()=>({append(){}})}});
  vm.runInContext(lengthSource,context);vm.runInContext(source.slice(source.indexOf('function openTrendingIdea')),context);
  h.open=()=>context.openTrendingIdea({id:'abcdefghijk',title:'Exact competitor title',title_uk:'Український заголовок',for_channels:[{id:'own'}]},'own',()=>h.used.push('abcdefghijk'));
  h.pick=id=>{fields.channel.value=id;fields.channel.onchange();};
  h.openFor=id=>{h.open();h.pick(id);};
  return h;
}
test('opening the idea dialog reads settings without creating a project or starting an author',async()=>{
  const h=harness();h.open();await tick();
  // nothing is preselected: only the channel shows, no length is read and the button waits for the choice (ab049b2)
  assert.ok(h.html.includes('<option value="" selected disabled>Оберіть канал</option>'));
  assert.equal(h.root.querySelector('.trend-idea-rest').hidden,true);assert.equal(h.button.disabled,true);
  assert.ok(h.calls.every(c=>!c.path.includes('/episode-ideas')));
  h.pick('own');await tick();
  assert.ok(h.calls.every(c=>c.method==='GET'));
  assert.ok(h.html.includes('name="use_thumbnail" type="checkbox" checked'));
  assert.ok(h.html.includes('value="Exact competitor title"'));
  assert.equal(h.root.querySelector('.trend-idea-rest').hidden,false);
  assert.equal(h.fields.words.value,'10');assert.equal(h.fields.words.dataset.wpm,135);   // 1350 words at 135 a minute
  assert.equal(h.button.disabled,false);
  assert.deepEqual(h.used,[]);
  assert.equal(h.pickers.length,1);assert.equal(h.pickers[0].select,h.fields.channel);assert.equal(h.pickers[0].options.picture('own'),'<i>own</i>');
  assert.equal(h.wishesLabel.hidden,true); // «Адаптувати під мій стиль» is gone (26 November 2026)
});
test('unchecked source sends title-only choice and duplicate clicks share one request',async()=>{
  const reply=deferred(),h=harness({submitReply:reply});h.openFor('own');await tick();h.fields.use_thumbnail.checked=false;
  const first=h.action.run();await h.action.run();
  const posts=h.calls.filter(c=>c.method==='POST');assert.equal(posts.length,1);
  assert.equal(posts[0].body.use_thumbnail,false);assert.equal(posts[0].body.title,'Exact competitor title');
  assert.equal(posts[0].body.channel_id,'own');assert.equal(posts[0].body.request_id,'stable-request-id');
  assert.equal(posts[0].body.target_words,1350);   // 10 minutes at the channel's 135 words a minute
  assert.equal(posts[0].body.use_hero,false);assert.equal(posts[0].body.use_channel_wishes,false);
  reply.resolve({project_id:'created'});await first;
  // after the openings start the channel's page opens, where the new card shows «Opus готує зачини» (6777549)
  assert.deepEqual(h.navigations,[['channel','own']]);
  assert.deepEqual(h.used,['abcdefghijk']);
});
test('a late creation response does not navigate after the author leaves the dialog',async()=>{
  const reply=deferred(),h=harness({submitReply:reply});h.openFor('own');await tick();
  const first=h.action.run();h.state.modalGeneration++;
  reply.resolve({project_id:'created'});await first;assert.deepEqual(h.navigations,[]);
  assert.deepEqual(h.used,['abcdefghijk']);
});
test('a failed creation keeps the source available',async()=>{
  const reply=deferred(),h=harness({submitReply:reply});h.openFor('own');await tick();
  const pending=h.action.run();reply.reject(new Error('Creation unavailable'));await pending;
  assert.deepEqual(h.used,[]);assert.equal(h.note.textContent,'Creation unavailable');assert.equal(h.button.disabled,false);
});
test('a late length recommendation keeps the author’s own word target',async()=>{
  const recommendation=deferred(),h=harness({recommendation});h.openFor('own');
  h.fields.words.value='42';h.fields.words.oninput();recommendation.resolve({target_words:1300,words_per_minute:130});await tick();
  assert.equal(h.fields.words.value,'42');
});
test('creating openings waits for the chosen title translation',async()=>{
  const h=harness();h.openFor('own');await tick();h.translation.onBusy(true);
  assert.equal(h.button.disabled,true);await h.action.run();assert.ok(h.calls.every(c=>c.method==='GET'));
  h.translation.onBusy(false);assert.equal(h.button.disabled,false);
});

test('host choice reaches the idea request and resets when the selected channel has no host',async()=>{
  const h=harness();h.openFor('own');await tick();
  h.fields.use_hero.checked=false;h.fields.use_wishes.checked=true;await h.action.run();
  const body=h.calls.find(c=>c.method==='POST').body;
  assert.equal(body.use_hero,false);assert.equal(body.use_channel_wishes,false);   // the hidden style choice is never sent on
  const other=harness();other.openFor('own');await tick();other.pick('other');
  assert.equal(other.fields.use_hero.checked,false);assert.equal(other.fields.use_hero.disabled,true);
  assert.equal(other.heroLabel.hidden,true); // a channel without a host shows no host choice at all
});
