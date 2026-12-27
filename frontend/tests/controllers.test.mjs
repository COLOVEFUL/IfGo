import assert from "node:assert/strict";
import { after, test } from "node:test";
import { createServer } from "vite";
const vite = await createServer({
  configFile: false,
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  optimizeDeps: { noDiscovery: true },
});
after(() => vite.close());
const load = name => vite.ssrLoadModule("/src/features/" + name + ".ts");
const { ReviewFlow } = await load("review/flow");
const { createRecordLoader } = await load("review/record-loader");
const { createCursor, readCursor } = await load("review/cursor");
const { createTakeover } = await load("review/takeover");
const { createAnalysisController } = await load("review/analysis-controller");
const { createHintController } = await load("review/hint-controller");
const { createPlayCommands } = await load("play/commands");
const { createLibrary } = await load("desk/library");

const none = () => {};
const yes = () => true;
const record = file => ({file, record_version:"v", moves:[], size:9});
const ports = {
  missingFiles:new Set(), visible: yes, beforeLoad:none, clearPanel:none, clearBoard:none,
  cancelSubscription:none, updateButtons:none, loadedEvent:none, reapplyReview:none,
  startAnalysis:none, render:none, viewOwner:()=>yes, toast:assert.fail, errText:String,
};

test("两份复盘独立，旧详情、接管确认和分析命令都不能跨加载", async () => {
  const flow = new ReviewFlow();
  const waiting = Promise.withResolvers();
  const { load, invalidateReads } = createRecordLoader(flow, {
    ...ports, api: url => url.endsWith("old") ? waiting.promise : Promise.resolve(record("new")),
  });
  const old = load("old");
  await load("new", 42, "wrong");
  waiting.resolve(record("old"));
  await old;
  assert.equal(flow.detail.file,"new");
  assert.equal(flow.curIdx,0);
  assert.equal(new ReviewFlow().detail,null);
  const action = Promise.withResolvers();
  const take = createTakeover(flow, {...ports, protect:()=>action.promise, command:assert.fail});
  const next = take.doTakeover(0);
  const analysis = createAnalysisController(flow, {...ports, command:()=>action.promise});
  const task = analysis.startAnalysis();
  invalidateReads();
  action.resolve({kind:"idle",status:"paused"});
  await Promise.all([next,task]);
  assert.equal(flow.takeoverPending,false);
  assert.equal(flow.pendingControl,null);
  assert.notEqual(flow.queueState,"paused");
});

test("保存游标合并到最后一手，旧版位置归零，退出中不写", () => {
  let ended = false;
  const sent = [];
  const c = createCursor(x=>sent.push(x),()=>ended);
  c.schedule("a","v",2);
  c.schedule("a","v",0);
  c.flushCursor();
  c.schedule("b","v",9);
  ended=true;
  c.flushCursor();
  assert.deepEqual(sent,[{file:"a",record_version:"v",moves:0}]);
  assert.equal(readCursor(null,0,()=>JSON.stringify({file:"a",black:"a",white:"b",moves:3,total:8})).moves,0);
});

test("推荐订阅在离页后丢弃迟到报告", async () => {
  const deferred = Promise.withResolvers();
  const flow = new ReviewFlow();
  flow.detail = record("a");
  const hints = createHintController(flow, {
    ...ports, enabled:yes, async streamPositionHints(d,n,signal,accept) {
      await deferred.promise;
      assert.ok(signal.aborted);
      assert.equal(accept({move_count:0}),false);
    },
  });
  const first = hints.fetchHint();
  hints.cancelSubscription();
  deferred.resolve();
  await first;
  assert.equal(flow.hintData,null);
});

test("同一轮悔棋只发一次，已取消的列表不回写", async () => {
  const deferred = Promise.withResolvers();
  let calls=0;
  const play = createPlayCommands({...ports, revisionOf:()=>"v",
    gameNow:()=>({status:"playing",moves:[{}]}), command:()=>{calls++;return deferred.promise;}});
  const desk = {};
  const list = createLibrary({desk,page:()=>0,pageSize:30,owner:()=>yes,api:()=>deferred.promise});
  const jobs=[play.doUndo(),play.doUndo(),list.listLibrary(0,false)];
  list.stopList();
  deferred.resolve({ok:true});
  await Promise.all(jobs);
  assert.equal(calls,1);
  assert.deepEqual(desk,{});
});

test("换谱失败重绘原详情并恢复订阅，不写游标", async () => {
  const flow = new ReviewFlow();
  flow.detail = record("alpha");
  let restores = 0;
  class Fault extends Error {}
  const { load } = createRecordLoader(flow, {
    ...ports, ApiError: Fault, api: async () => { throw new Fault("503"); },
    toast: none, reapplyReview: assert.fail, startAnalysis: assert.fail,
    restoreView() {
      assert.equal(flow.loading, false);
      assert.equal(flow.detail.file, "alpha");
      restores++;
    },
  });
  await load("beta");
  assert.equal(restores, 1);
});

test("只导入推荐标签不访问棋具存储", async () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  let accesses = 0;
  Object.defineProperty(globalThis,"localStorage",{configurable:true,get() { accesses++; return {}; }});
  try {
    const { fillPreview } = await load("hints/display");
    assert.equal(accesses,0);
    const frozen = { move_count:3, played:{ n:4, winrate_black:null } };
    fillPreview(frozen,{ move_count:4, played:{ n:4, winrate_black:.4 } });
    assert.equal(frozen.played.winrate_black,null);
  } finally {
    if (original) Object.defineProperty(globalThis,"localStorage",original);
    else delete globalThis.localStorage;
  }
});

test("换谱失败核对未取得身份的等待态，快照失败仍可重试", async () => {
  for (const mode of ["idle","error"]) {
    const flow = new ReviewFlow();
    flow.detail = record("alpha");
    flow.reviewRunning = true;
    flow.queueState = "running";
    const analysis = createAnalysisController(flow,{
      ...ports, toast:none, api:async url => {
        if (mode==="error") throw new Error("503");
        return url.includes("/snapshot") ? {kind:"idle",status:"paused"} : record("alpha");
      },
    });
    await analysis.syncReview(true);
    assert.equal(flow.reviewRunning,false);
    assert.equal(flow.reviewFailed,mode==="error");
  }
});

test("同谱跳手后迟到的接管错误不再弹出", async () => {
  const flow = new ReviewFlow();
  flow.detail = record("alpha");
  const waiting=Promise.withResolvers();
  const take=createTakeover(flow,{...ports,protect:async()=>({}),command:()=>waiting.promise});
  const call=take.doTakeover(0);
  await Promise.resolve();
  flow.curIdx++;
  waiting.reject(new Error("409"));
  await call;
});

test("换谱读取失败时不能恢复已经退出的引擎归属", async () => {
  const flow = new ReviewFlow();
  flow.detail=record("old");
  flow.liveOwnership=[1,-1];
  const pending=Promise.withResolvers();
  class Fault extends Error {}
  let renders=0;
  const loader=createRecordLoader(flow, {
    ...ports,ApiError:Fault,api:()=>pending.promise,toast:none,
    restoreView() {
      renders++;
      assert.equal(flow.liveOwnership,null);
      assert.equal(flow.detail.file,"old");
    },
  });
  const request=loader.load("new");
  assert.equal(flow.loading,true);
  flow.invalidateEngine();
  pending.reject(new Fault("503"));
  await request;
  assert.equal(renders,1);
});
