const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'..','thumbnail.js'),'utf8');
// styleStrip draws the channel's own thumbnails beside «Адаптувати під мій стиль» (4a80fab)
const strip=source.slice(source.indexOf('function styleStrip('),source.indexOf('\n',source.indexOf('function styleStrip(')));
const open=strip+'\n'+source.slice(source.indexOf('function thumbnailWriterOptions('),source.indexOf('function showThumbnailState('));
const generation="const thumbnailCreatePending=new Set();if(typeof thumbnailRuns==='undefined')globalThis.thumbnailRuns=new Map();if(typeof thumbnailBusy==='undefined')globalThis.thumbnailBusy=id=>thumbnailRuns.get(id)?.status==='running';if(typeof showThumbnailState==='undefined')globalThis.showThumbnailState=()=>{};"+
  // a started cover also refreshes the stream workspace's cover when one is open (document.querySelector('.stream-workspace'))
  "if(typeof document==='undefined')globalThis.document={querySelector:()=>null};\n"+source.slice(source.indexOf('async function generateThumbnail('),source.indexOf('// While a thumbnail is made'));

test('one create action uses the remembered writer while preserving each project wishes',async()=>{
  let actions,heading,html,choice;const calls=[],preferences=new Map([['videokey-ui:thumbnail-writer:c','deepseek']]);
  const saved={p:{status:'done',wishes:'Акцент на проблемі.\nБез зайвих елементів.'},other:{status:'failed',wishes:'Інше побажання'}};
  const button={dataset:{},classList:{add(){}},querySelector:()=>({})},footer={append(){},prepend(){},querySelector:()=>button};
  const c=vm.createContext({state:{},api:async url=>({title:'¿Qué pasaría?',script:'Texto español.',job:saved[url.split('/')[3]]}),thumbnailRuns:new Map(),thumbnailSources:new Map(),
    thumbnailIcon:'<svg/>',modal:(title,body,buttons)=>{heading=title;html=body;actions=buttons;},$:id=>id==='modal-actions'?footer:{value:'Make the face large',dataset:{},classList:{add(){}},closest(){return this;}},esc:s=>s,
    document:{createElement:()=>({append(){}}),querySelector:()=>null,querySelectorAll:()=>[]},showThumbnailState(){},thumbnailBusy:()=>false,
    localStorage:{getItem:key=>preferences.get(key),setItem:(key,value)=>preferences.set(key,value)},captureChoice:(root,options)=>{choice=options;},
    generateThumbnail:(...args)=>calls.push(args),status(){}});
  const ui=vm.runInContext(fs.readFileSync(path.join(__dirname,'..','ui-controls.js'),'utf8')+'\nStudioUI;',vm.createContext({localStorage:c.localStorage}));
  c.StudioUI={...ui,choice:c.captureChoice};
  vm.runInContext(open,c);await c.openThumbnail({id:'p',channel_id:'c'});
  assert.deepEqual(Array.from(choice.items,item=>item.label),['Codex','Claude','Claude + OpenRouter']); // OpenRouter drawing in beta (038c028)
  assert.equal(choice.value,'claude');
  assert.equal(heading,'Нове прев’ю');assert.equal(actions.length,1);assert.equal(actions[0].label,'Створити');assert.equal(actions[0].primary,true);
  const wishes=()=>html.match(/id="thumb-create-wishes"[^>]*>([\s\S]*?)<\/textarea>/)[1];
  assert.equal(wishes(),saved.p.wishes);choice.onChange('trending');actions[0].run();
  assert.equal(calls[0][1],'trending');assert.equal(calls[0][2],'Make the face large');
  await c.openThumbnail({id:'other',channel_id:'c'});assert.equal(wishes(),saved.other.wishes);assert.equal(choice.value,'trending');
  await c.openThumbnail({id:'empty',channel_id:'other-channel'});assert.equal(wishes(),'');assert.equal(choice.value,'claude');
  await c.openThumbnail({id:'p',channel_id:'c'});assert.equal(wishes(),saved.p.wishes);
});
test('trending request preserves source title/script and creates a new image without a base',async()=>{
  const calls=[];
  const c=vm.createContext({state:{},thumbnailSources:new Map([['p',{title:'¿Qué pasaría?',script:'Texto español.'}]]),
    api:async(...args)=>{calls.push(args);return args[1]==='POST'?{job:{status:'running',writer:'trending'}}:{writers:['trending']};},thumbnailRuns:new Map(),
    // every element has a dataset, as in the DOM: the clone window's «Адаптувати під мій стиль» reads the backdrop's mode (8c0c4b6)
    $:()=>({hidden:true,dataset:{}}),showThumbnailState(){},markThumbnailCard(){},pollThumbnail(){},status(){}});
  vm.runInContext(generation,c);await vm.runInContext("generateThumbnail({id:'p'},'trending','More emotion')",c);
  const body=calls.find(args=>args[1]==='POST')[2];assert.equal(body.writer,'trending');assert.equal(body.title,'¿Qué pasaría?');
  assert.equal(body.script,'Texto español.');assert.equal(body.base,undefined);assert.equal(body.wishes,'More emotion');
  assert.equal(body.channel_wishes,undefined); // the channel-wishes choice belongs to clone mode only
});
test('an older running server cannot silently launch the normal paid mode for a trending request',async()=>{
  const calls=[];let error;
  const c=vm.createContext({state:{},thumbnailSources:new Map(),$:()=>null,api:async(...args)=>{calls.push(args);return {};},status:text=>error=text});
  vm.runInContext(generation,c);await vm.runInContext("generateThumbnail({id:'p'},'trending','Idea')",c);
  assert.equal(calls.length,1);assert.notEqual(calls[0][1],'POST');assert.match(error,/перезапуску/);
});

test('host checkbox sends the explicit per-run choice and is omitted when unavailable',async()=>{
  for(const choice of [true,false,null]){
    let body;
    const c=vm.createContext({state:{},thumbnailSources:new Map(),thumbnailRuns:new Map(),
      $:id=>id==='thumb-use-hero'?(choice===null?null:{checked:choice}):{hidden:true,dataset:{}},
      api:async(url,method,value)=>{body=value;return {job:{status:'running'}};},
      showThumbnailState(){},markThumbnailCard(){},pollThumbnail(){},status:message=>{throw new Error(message);}});
    vm.runInContext(generation,c);await vm.runInContext("generateThumbnail({id:'p',name:'T'},'claude','Idea')",c);
    assert.equal(body.use_hero,choice===null?undefined:choice);
  }
});


test('clone mode reads the chosen URL once and sends a per-cover reference without changing the episode title',async()=>{
  for(const mode of ['clone','new']){
    const calls=[],backdrop={hidden:true,dataset:{thumbnailProject:'p',thumbnailMode:mode}};
    const c=vm.createContext({state:{channel:{id:'c'}},thumbnailSources:new Map([['p',{title:'Our episode',script:'Our script',reference_selection:true}]]),thumbnailRuns:new Map(),
      $:id=>id==='modal-backdrop'?backdrop:id==='thumb-reference-url'?{value:' https://youtu.be/abcdefghijk '}:id==='thumb-use-hero'?{checked:false}:id==='thumb-use-wishes'?{checked:true}:null,
      api:async(...args)=>{calls.push(args);return args[0].endsWith('/idea-reference')?{id:'abcdefghijk',url:'https://youtu.be/abcdefghijk'}:{job:{status:'running'}};},
      showThumbnailState(){},markThumbnailCard(){},pollThumbnail(){},status:message=>{throw Error(message);}});
    vm.runInContext(generation,c);await vm.runInContext("generateThumbnail({id:'p',channel_id:'c'},'claude','Wishes')",c);
    assert.equal(calls.length,mode==='clone'?2:1);
    const posted=calls.at(-1);assert.equal(posted[0],'/api/projects/p/thumbnail');
    assert.equal(posted[2].reference_id,mode==='clone'?'abcdefghijk':'');assert.equal(posted[2].title,'Our episode');
    assert.equal(posted[2].use_hero,false);
    assert.equal(posted[2].channel_wishes,mode==='clone'?true:undefined); // «Адаптувати під мій стиль», clone only (8c0c4b6)
    if(mode==='clone')assert.equal(calls[0][2].url,'https://youtu.be/abcdefghijk');
  }
});
test('empty clone URL starts no metadata read or paid generation',async()=>{
  let calls=0,message;
  const c=vm.createContext({state:{},thumbnailSources:new Map([['p',{reference_selection:true}]]),
    $:id=>id==='modal-backdrop'?{dataset:{thumbnailProject:'p',thumbnailMode:'clone'}}:id==='thumb-reference-url'?{value:' '}:null,
    api:async()=>{calls++;},status:text=>message=text});
  vm.runInContext(generation,c);await vm.runInContext("generateThumbnail({id:'p'},'claude','')",c);
  assert.equal(calls,0);assert.match(message,/посилання/);
});

test('a displayed matching reference is reused for generation without another metadata read',async()=>{
  const calls=[],backdrop={hidden:true,dataset:{thumbnailProject:'p',thumbnailMode:'clone'}};
  const c=vm.createContext({state:{channel:{id:'c'}},thumbnailSources:new Map([['p',{reference_selection:true,referenceUrl:'https://youtu.be/abcdefghijk',reference:{id:'abcdefghijk'}}]]),thumbnailRuns:new Map(),
    $:id=>id==='modal-backdrop'?backdrop:id==='thumb-reference-url'?{value:'https://youtu.be/abcdefghijk'}:null,
    api:async(...args)=>{calls.push(args);return {job:{status:'running'}};},showThumbnailState(){},markThumbnailCard(){},pollThumbnail(){},status:message=>{throw Error(message);}});
  vm.runInContext(generation,c);await vm.runInContext("generateThumbnail({id:'p',channel_id:'c'},'claude','Wishes')",c);
  assert.equal(calls.length,1);assert.equal(calls[0][2].reference_id,'abcdefghijk');
});

function referenceFixture(data,api){
  const controls={},source={};
  const element=()=>({hidden:false,isConnected:true,value:'',textContent:'',dataset:{},listeners:{},classList:{toggle(){}},addEventListener(event,handler){this.listeners[event]=handler;},removeAttribute(name){delete this[name];},setAttribute(){},querySelector(){return this.label||(this.label={textContent:''});}});
  for(const id of ['modal-backdrop','thumb-reference-url','thumb-reference-preview','thumb-reference-image','thumb-reference-caption','thumb-reference-field','thumb-brief-layout','thumb-create-wishes','modal-body','thumb-reference-state','thumb-reference-load','thumb-state','modal-actions'])controls[id]=element();
  controls['thumb-reference-url'].value=data.clone_reference?.url||'';
  const heroLabel={hidden:false};if(data.hero_reference)controls['thumb-use-hero']={checked:false,closest:()=>heroLabel};
  const buttons=['new','clone'].map(mode=>({...element(),dataset:{thumbMode:mode}})),writers=[element()];
  // since 024e910 the label and gating reach only the create button, never the writer dropdown's own picker buttons
  const actionButtons='#modal-actions button:not(.ui-picker-button):not(.ui-picker-item)';
  controls['modal-backdrop'].querySelectorAll=selector=>selector==='[data-thumb-mode]'?buttons:selector===actionButtons?writers:[];
  const c=vm.createContext({$:id=>controls[id],state:{channel:{id:'c'}},thumbnailSources:new Map([['p',source]]),thumbnailFrames:2,showThumbnailState(){},api,setTimeout,clearTimeout});
  vm.runInContext(sourceText(),c);
  c.data=data;vm.runInContext("setupThumbnailModes({id:'p',channel_id:'c'},data)",c);
  return {controls,buttons,source,writers,heroLabel};
}
function sourceText(){return source.slice(source.indexOf('function setupThumbnailModes('),source.indexOf('const thumbnailLanguageRuns='));}

test('regular thumbnails accept a zero-frame minimum while animated thumbnails retain their requirement',()=>{
  for(const minimum of [0,2]){
    const {writers,controls}=referenceFixture({pictures:0,creation_min_frames:minimum},()=>{throw Error('opening starts no work');});
    assert.ok(writers.every(button=>(button.dataset.gated==='1')===(minimum>0)));
    assert.equal(controls['thumb-state'].textContent.includes('готові кадри'),minimum>0);
  }
});

test('saved clone preview appears beside wishes on opening without a metadata or model request',()=>{
  const reference={id:'abcdefghijk',url:'https://youtu.be/abcdefghijk',thumbnail_url:'/cached.jpg',title:'Source title'};
  const {controls,source}=referenceFixture({clone_reference:reference},()=>{throw Error('unexpected request');});
  assert.equal(controls['thumb-reference-preview'].hidden,false);
  assert.equal(controls['thumb-reference-image'].src,'/cached.jpg');
  assert.equal(controls['thumb-reference-image'].hidden,false);
  assert.equal(controls['thumb-reference-caption'].textContent,'Прев’ю конкурента');
  assert.equal(controls['thumb-reference-image'].title,'Source title');
  assert.match(controls['thumb-create-wishes'].placeholder,/клонованого/);
  assert.equal(source.reference,reference);
  assert.equal(controls['thumb-reference-load'].disabled,true);
});

test('a late reference response cannot replace the newer pasted URL or a closed modal',async()=>{
  const pending=[];
  const {controls,buttons}=referenceFixture({},()=>new Promise(resolve=>pending.push(resolve)));
  buttons[1].listeners.click();
  const field=controls['thumb-reference-url'];
  field.value='https://youtu.be/abcdefghijk';const first=field.listeners.change();
  field.value='https://youtu.be/12345678901';const second=field.listeners.change();
  pending[1]({id:'new',thumbnail_url:'/new.jpg'});await second;
  pending[0]({id:'old',thumbnail_url:'/old.jpg'});await first;
  assert.equal(controls['thumb-reference-image'].src,'/new.jpg');
  assert.equal(controls['thumb-reference-load'].disabled,true);
  field.value='https://youtu.be/12345678902';field.listeners.input();
  assert.equal(controls['thumb-reference-load'].disabled,false);
  field.value='https://youtu.be/zzzzzzzzzzz';const third=field.listeners.change();
  controls['thumb-reference-preview'].isConnected=false;
  pending[2]({id:'closed',thumbnail_url:'/closed.jpg'});await third;
  assert.equal(controls['thumb-reference-image'].src,undefined);
});


test('empty clone mode leaves no blank image column and gates generation until its reference resolves',async()=>{
  let resolve;
  const {controls,buttons,writers}=referenceFixture({},()=>new Promise(done=>{resolve=done;}));
  buttons[1].listeners.click();
  assert.equal(controls['thumb-reference-preview'].hidden,true);
  assert.ok(writers.every(button=>button.dataset.referenceMissing==='1'));
  assert.equal(controls['thumb-brief-layout'].hidden,true);
  assert.equal(controls['modal-actions'].hidden,true);
  controls['thumb-reference-url'].value='https://youtu.be/abcdefghijk';
  const pending=controls['thumb-reference-url'].listeners.change();
  assert.equal(controls['thumb-reference-preview'].hidden,true);
  resolve({id:'abcdefghijk',thumbnail_url:'/ready.jpg'});await pending;
  assert.equal(controls['thumb-reference-preview'].hidden,false);
  assert.ok(writers.every(button=>button.dataset.referenceMissing===''));
  assert.equal(controls['thumb-brief-layout'].hidden,false);
  assert.equal(controls['modal-actions'].hidden,false);
  controls['thumb-reference-url'].value='';controls['thumb-reference-url'].listeners.input();
  assert.equal(controls['thumb-reference-preview'].hidden,true);
  assert.ok(writers.every(button=>button.dataset.referenceMissing==='1'));
  assert.equal(controls['thumb-brief-layout'].hidden,true);
  assert.equal(controls['modal-actions'].hidden,true);
  buttons[0].listeners.click();
  assert.equal(controls['thumb-brief-layout'].hidden,false);
  assert.equal(controls['modal-actions'].hidden,false);
  buttons[1].listeners.click();
  controls['modal-body'].channelSettingsCleanup();
  assert.equal(controls['modal-actions'].hidden,false);
});

test('clone writer labels follow the selected mode and concurrent reference reads are deduplicated',async()=>{
  let calls=0,resolve;
  const {controls,buttons,writers}=referenceFixture({},()=>{calls++;return new Promise(done=>{resolve=done;});});
  buttons[1].listeners.click();
  assert.deepEqual(writers.map(button=>button.label.textContent),['Клонувати']);
  const field=controls['thumb-reference-url'];field.value='https://youtu.be/abcdefghijk';
  const pending=field.listeners.change();
  await field.listeners.change();assert.equal(calls,1);
  resolve({id:'abcdefghijk',thumbnail_url:'/ready.jpg'});await pending;
  assert.equal(controls['modal-actions'].hidden,false);
  buttons[0].listeners.click();
  assert.deepEqual(writers.map(button=>button.label.textContent),['Створити']);
});


test('host choice stays available in both clone and new-thumbnail modes',()=>{
  const reference={id:'abcdefghijk',url:'https://youtu.be/abcdefghijk',thumbnail_url:'/cached.jpg'};
  const {heroLabel,buttons}=referenceFixture({hero_reference:true,clone_reference:reference},()=>{throw Error('no request');});
  assert.equal(heroLabel.hidden,false);
  buttons[0].listeners.click();assert.equal(heroLabel.hidden,false);
  buttons[1].listeners.click();assert.equal(heroLabel.hidden,false);
});

test('a late preview read cannot reopen a replaced dialog or a previous project',async()=>{
  for(const change of ['navigation','modal','newer-request']){
    let finish;const state={navigation:1,modalGeneration:1};let dialogs=0;
    const c=vm.createContext({state,api:()=>new Promise(resolve=>finish=resolve),modal:()=>dialogs++});
    vm.runInContext(open,c);const pending=c.openThumbnail({id:'p'});
    if(change==='navigation')state.navigation++;
    if(change==='modal')state.modalGeneration++;
    if(change==='newer-request')state.thumbnailOpenRequest++;
    finish({title:'Old result'});await pending;assert.equal(dialogs,0);
  }
});

test('preview generation completion leaves a newer preview dialog open',async()=>{
  let finish,closed=0;
  const state={modalGeneration:1},backdrop={hidden:false,dataset:{thumbnailProject:'p'},classList:{contains:()=>true}};
  const c=vm.createContext({state,thumbnailSources:new Map(),thumbnailRuns:new Map(),
    $:id=>id==='modal-backdrop'?backdrop:null,api:()=>new Promise(resolve=>finish=resolve),
    closeModal:()=>closed++,showThumbnailState(){},markThumbnailCard(){},pollThumbnail(){},status(){}});
  vm.runInContext(generation,c);const pending=c.generateThumbnail({id:'p',name:'Episode'},'claude','Wishes');
  state.modalGeneration++;finish({job:{status:'running'}});await pending;
  assert.equal(closed,0);assert.equal(c.thumbnailRuns.get('p').status,'running');
});
