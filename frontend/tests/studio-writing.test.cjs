const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../studio-writing.js'),'utf8');
// The blacklist is a row of tags since 4 December 2026 (Enter adds a word, × removes it), so the fixture carries a tiny
// DOM: the tag box holds the word tags and the input after them.
function element(extra={}){
  const node={className:'',dataset:{},children:[],parent:null,attributes:{},
    append(...kids){for(const kid of kids){kid.parent=this;this.children.push(kid);}},
    insertBefore(kid,ref){kid.parent=this;const at=this.children.indexOf(ref);if(at<0)this.children.push(kid);else this.children.splice(at,0,kid);},
    remove(){if(this.parent)this.parent.children.splice(this.parent.children.indexOf(this),1);this.parent=null;},
    querySelectorAll(selector){return selector==='.word-tag'?this.children.filter(kid=>kid.className==='word-tag'):[];},
    setAttribute(key,value){this.attributes[key]=value;},removeAttribute(key){delete this.attributes[key];},addEventListener(){},focus(){},...extra};
  return node;
}
function fixture(api){
  const box=element(),input=element({isConnected:true,disabled:true,value:''}),note={};box.append(input);
  const words=()=>box.querySelectorAll('.word-tag').map(tag=>tag.dataset.word);
  // document: tags are made with createElement and read back with querySelectorAll; the file also binds the sidebar
  // «+» hover (3 December 2026), absent here
  const document={getElementById:()=>null,createElement:()=>element(),
    querySelectorAll:selector=>selector==='#studio-word-blacklist-tags .word-tag'?box.querySelectorAll('.word-tag'):[]};
  const c=vm.createContext({api,document,$:id=>id==='studio-word-blacklist-input'?input:id==='studio-word-blacklist-tags'?box:note});
  vm.runInContext(source,c);return {c,input,note,box,words};
}
test('global word list loads, keeps phrases, and saves only changed values',async()=>{
  const calls=[],h=fixture(async(url,method,body)=>{calls.push({url,method,body});return {settings:{word_blacklist:body?.settings.word_blacklist??['слово','Два слова']}};});
  await h.c.fillStudioWordBlacklist();assert.equal(h.input.disabled,false);assert.deepEqual(h.words(),['слово','Два слова']);
  await h.c.saveStudioWordBlacklist();assert.equal(calls.length,1);
  for(const tag of h.box.querySelectorAll('.word-tag'))tag.remove();   // × on both saved words
  h.input.value='НОВЕ\nнове\nфраза з пробілами';await h.c.saveStudioWordBlacklist();
  assert.equal(calls.length,2);assert.equal(calls[1].method,'PATCH');assert.equal(JSON.stringify(calls[1].body.settings.word_blacklist),JSON.stringify(['НОВЕ','фраза з пробілами']));
  assert.deepEqual(h.words(),['НОВЕ','фраза з пробілами']);assert.equal(h.input.value,'');
  await h.c.saveStudioWordBlacklist();assert.equal(calls.length,2);   // unchanged again: nothing is sent
});
test('unavailable old server does not silently lose typed edits or block unrelated settings',async()=>{
  const h=fixture(async()=>({settings:{youtube_root:'/tmp'}}));await h.c.fillStudioWordBlacklist();
  assert.equal(h.input.disabled,true);assert.match(h.note.textContent,/перезапуску/);await h.c.saveStudioWordBlacklist();
});
test('a failed save retains the editable blacklist for retry',async()=>{
  const h=fixture(async()=>{throw Error('Disk full')});h.input.disabled=false;h.input.dataset.saved='[]';h.input.value='Нове слово';
  await assert.rejects(h.c.saveStudioWordBlacklist(),/Disk full/);
  assert.deepEqual(h.words(),['Нове слово']);assert.equal(h.input.dataset.saved,'[]');assert.match(h.note.textContent,/Disk full/);
});
