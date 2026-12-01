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
