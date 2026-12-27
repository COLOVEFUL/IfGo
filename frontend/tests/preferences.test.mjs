import assert from "node:assert/strict";
import { after, test } from "node:test";
import { createServer } from "vite";
const vite = await createServer({
  configFile: false,
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  optimizeDeps: { noDiscovery: true },
});
after(() => vite.close());
const { exportPreferences, replacePreferences } = await vite.ssrLoadModule("/src/features/storage/preferences.ts");

function memory(initial) {
  const data = new Map(Object.entries(initial));
  return { data,getItem:key=>data.get(key)??null,setItem:(key,v)=>data.set(key,v),removeItem:key=>data.delete(key) };
}
const setup={size:9,komi:6.5,time:"blitz",diff:"10k",color:1,style:"rank",black:"Alice",white:"Bob"};
const values={
  "ifgo.lang":"zh", "ifgo.kit":JSON.stringify({surface:"maple",piece:"jade",signal:"iris"}),
  "ifgo.sounds":JSON.stringify({stone:"wood",capture:"off"}), "ifgo.boardScale":"-2",
  "ifgo.recent":"5","ifgo.replies":"20",
  "ifgo.start.pvp":JSON.stringify(setup),"ifgo.start.ai":JSON.stringify({...setup,diff:"1d"}),
};
test("八类偏好在不同浏览器间往返，私有字段不迁移",()=>{
  const state=exportPreferences(memory({...values,"ifgo.review":"private","extra":"private"}));
  assert.ok(!JSON.stringify(state).includes("private"));
  const target=memory({"ifgo.lang":"en","other":"same"});
  replacePreferences(target,structuredClone(state));
  assert.deepEqual(Object.fromEntries(target.data),{...values,other:"same"});
  for(const bad of [{version:2},...["kit","start.ai","boardScale","recent","sounds","replies","lang","path"].map(k=>(
      {version:1,values:{...state.values,[k]:"wrong"}}))]) {
    assert.throws(()=>replacePreferences(target,bad));
    assert.deepEqual(Object.fromEntries(target.data),{...values,other:"same"});
  }
});
test("偏好写入中途遇到配额限制会回滚已改项目",()=>{
  const state=exportPreferences(memory(values));
  const target=memory({"ifgo.lang":"en"});
  const save=target.setItem;
  target.setItem=(k,v)=>{if(k==="ifgo.sounds")throw new Error();save(k,v);};
  assert.throws(()=>replacePreferences(target,state));
  assert.deepEqual(Object.fromEntries(target.data),{"ifgo.lang":"en"});
});

test("保存过的长姓名可迁移。快速模式拒绝不支持的段位",()=>{
  const input=memory({...values,"ifgo.start.pvp":JSON.stringify({...setup,black:"棋".repeat(5000)})});
  const state=exportPreferences(input);
  const target=memory({});
  replacePreferences(target,state);
  assert.equal(target.getItem("ifgo.start.pvp"),input.getItem("ifgo.start.pvp"));
  state.values["start.ai"]=JSON.stringify({...setup,diff:"9d"});
  assert.throws(()=>replacePreferences(target,state));
  assert.equal(target.getItem("ifgo.start.ai"),input.getItem("ifgo.start.ai"));
  state.values["start.ai"]=JSON.stringify({...setup,diff:"9d",style:"human"});
  replacePreferences(target,state);
  assert.equal(target.getItem("ifgo.start.ai"),state.values["start.ai"]);
});
