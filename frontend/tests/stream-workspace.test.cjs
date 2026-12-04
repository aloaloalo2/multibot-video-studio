const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../stream-workspace.js'),'utf8');
function element(tag='div'){
  return {tag,isConnected:true,dataset:{},children:[],className:'',textContent:'',setAttribute(k,v){this[k]=v},append(item){this.children.push(item)},replaceChildren(...items){this.children=items},querySelector(selector){return selector==='.stream-cover'?this.cover:selector==='.stream-upscale-button'?this.upscale:selector==='.stream-upscale-progress'?this.progress:selector==='.stream-workspace'?this.children.find(c=>c.className==='stream-workspace'):null},set innerHTML(value){this.html=value;if(value.includes('stream-cover')){this.cover=element();this.upscale=element('button');this.progress=element()}},get innerHTML(){return this.html}};
}
async function build(data){
  const panel=element(),called=[];const ctx=vm.createContext({state:{project:{id:'p'},channel:{settings:{stream_24_7:true}}},document:{createElement:element},layers:()=>[],api:async()=>data,setTimeout:()=>1,clearTimeout:()=>{},setProjectView:view=>called.push(view),openThumbnail:project=>called.push(project.id),encodeURIComponent});
  vm.runInContext(source,ctx);ctx.renderStreamWorkspace(panel);await new Promise(resolve=>setImmediate(resolve));return {panel,ctx,called,cover:panel.children[0].cover};
}
test('stream workspace shows its thumbnail and opens the gallery',async()=>{
  const h=await build({preview:true,job:{status:'done',finished_at:3}});assert.equal(h.cover.children[0].className,'stream-cover-image');assert.match(h.cover.children[0].children[0].src,/\/cover\?v=3/);h.cover.children[0].onclick();assert.deepEqual(h.called,['thumb']);
});
test('stream workspace without a thumbnail offers creation',async()=>{
  const h=await build({preview:false});assert.equal(h.cover.children[0].textContent,'Створити прев’ю');h.cover.children[0].onclick();assert.deepEqual(h.called,['p']);
});
test('a video dropped on a stream with its music layer alone gets a layer of its own',async()=>{
  // user, 4 December 2026: «закидаю відео і не закидається» — the stream had only «Музика», and the button did nothing
  const tracks=[{id:'music-1',name:'Музика',clips:[]}],calls=[];
  const ctx=vm.createContext({state:{project:{id:'p'}},layers:()=>tracks,status:()=>{},
    uploadLocalMedia:async()=>({id:'a1',kind:'video',duration:12.5,name:'Loop.mp4'}),
    action:async(type,payload)=>{calls.push([type,payload]);if(type==='add_layer')tracks.unshift({id:'video-1',name:payload.name,clips:[]});}});
  vm.runInContext(source,ctx);
  await ctx.addStreamVideo({name:'Loop.mp4'},'p',null);
  assert.deepEqual(calls.map(c=>c[0]),['add_layer','add_clip']);
  assert.equal(calls[0][1].to_index,0);
  assert.equal(calls[1][1].layer_id,'video-1');assert.equal(calls[1][1].duration,12.5);
});
