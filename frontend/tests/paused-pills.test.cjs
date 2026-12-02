const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../paused-pill.js'),'utf8');
// a DOM just large enough for the two pills: elements keep their children, dataset, hidden flag and click listener
function element(){
 const node={children:[],dataset:{},hidden:false,listeners:{},_html:'',
  set innerHTML(html){this._html=html;this.children=[];
   if(html.includes('paused-pill-text')){const label=element();label.className='paused-pill-text';const button=element();button.tag='button';this.children.push(label,button);}},
  get innerHTML(){return this._html;},
  append(...items){this.children.push(...items);},
  addEventListener(name,handler){this.listeners[name]=handler;},
  querySelector(selector){
   const kind=/data-kind="(\w+)"/.exec(selector)?.[1];
   for(const child of this.children){
    if(kind&&child.dataset.kind===kind)return child;
    if(selector==='button'&&child.tag==='button')return child;
    if(selector==='.paused-pill-text'&&child.className==='paused-pill-text')return child;
    const deeper=child.querySelector(selector);if(deeper)return deeper;
   }
   return null;
  }};
 return node;
}
function fixture(answer){
 let holder=null;const calls=[],notes=[];
 const bottom={before(node){holder=node;}};
 const context={window:{},setInterval(){},
  document:{hidden:false,createElement:()=>element(),addEventListener(){},querySelector:selector=>selector.includes('sidebar-bottom')?bottom:null},
  api:async(path,method)=>{calls.push([method||'GET',path]);return path==='/api/paused-projects'?answer:{started:[],errors:answer.failures||[]};},
  status:(text,bad)=>notes.push([text,!!bad]),refreshProjects(){calls.push(['refresh','projects']);},pollOverviewExports(){calls.push(['refresh','exports']);}};
 vm.createContext(context);vm.runInContext(source,context);
 return {context,calls,notes,get holder(){return holder;},pill:kind=>holder.querySelector(`[data-kind="${kind}"]`)};
}
test('each pill shows only while it has something to continue and says how many',async()=>{
 const f=fixture({projects:[],exports:[]});await f.context.window.refreshPausedPill();
 assert.equal(f.holder.hidden,true);
 const g=fixture({projects:[{name:'А'},{name:'Б'},{name:'В'},{name:'Г'}],exports:[{name:'Фільм',progress:40.4}]});await g.context.window.refreshPausedPill();
 assert.equal(g.holder.hidden,false);
 assert.equal(g.pill('projects').querySelector('.paused-pill-text').textContent,'4 проєкти на паузі');
 assert.equal(g.pill('exports').querySelector('.paused-pill-text').textContent,'1 експорт зупинився');
 assert.equal(g.pill('exports').title,'Фільм · 40%');
 const h=fixture({projects:[],exports:[{name:'1'},{name:'2'},{name:'3'},{name:'4'},{name:'5'}]});await h.context.window.refreshPausedPill();
 assert.equal(h.pill('projects').hidden,true);assert.equal(h.holder.hidden,false);
 assert.equal(h.pill('exports').querySelector('.paused-pill-text').textContent,'5 експортів зупинилося');
});
test('the round play of the exports pill starts them all again and says what could not start',async()=>{
 const f=fixture({projects:[],exports:[{name:'А'},{name:'Б'}],failures:['Б: Немає озвучки']});await f.context.window.refreshPausedPill();
 await f.pill('exports').querySelector('button').listeners.click();
 assert.ok(f.calls.some(call=>call[0]==='POST'&&call[1]==='/api/stopped-exports/resume'));
 assert.ok(!f.calls.some(call=>call[1]==='/api/paused-projects/resume'));   // the other pill's play is its own
 assert.deepEqual(f.notes,[['Б: Немає озвучки',true]]);
 assert.ok(f.calls.some(call=>call[0]==='refresh'&&call[1]==='exports'));   // the cards show «Експорт у черзі» at once
});
