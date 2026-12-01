const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../universal.js'),'utf8');
const context=vm.createContext({seconds:v=>Number(v)||0});
vm.runInContext(source.slice(source.indexOf('function audioTrimBounds('),source.indexOf('function addAudioTrimHandles(')),context);
const plain=value=>JSON.parse(JSON.stringify(value));
test('left trim preserves end and advances source offset',()=>{
  assert.deepEqual(plain(context.audioTrimBounds({start:4,duration:10,trim_start:2},'left',3,20)),{start:7,duration:7,trim_start:5});
  assert.deepEqual(plain(context.audioTrimBounds({start:4,duration:10,trim_start:2},'left',-5,20)),{start:2,duration:12,trim_start:0});
});
test('right trim stays within the source and keeps start fixed',()=>{
  assert.deepEqual(plain(context.audioTrimBounds({start:4,duration:10,trim_start:2},'right',20,15)),{start:4,duration:13,trim_start:2});
  assert.deepEqual(plain(context.audioTrimBounds({start:4,duration:10,trim_start:2},'right',-20,15)),{start:4,duration:.1,trim_start:2});
});
