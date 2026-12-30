import vue from "@vitejs/plugin-vue";
import assert from "node:assert/strict";
import { after, test } from "node:test";
import { createServer } from "vite";

// 用项目已有的 Vite 加载 TypeScript；不启动 HTTP 服务或真实棋局。
const vite = await createServer({
  configFile: false,plugins:[vue()],
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  optimizeDeps: { noDiscovery: true },
});
const { trimTrend, acceptPoint, curvePoints, scoreParts } = await vite.ssrLoadModule("/src/analysis-view.ts");
const { keyMoves, keyMoveChange } = await vite.ssrLoadModule("/src/key-moves.ts");
const { bus } = await vite.ssrLoadModule("/src/api.ts");
const { parseScale } = await vite.ssrLoadModule("/src/board-scale.ts");
const { winrateChange, hintBackground } = await vite.ssrLoadModule("/src/hint-style.ts");
const { assessMove, topPick } = await vite.ssrLoadModule("/src/move-grade.ts");
const { carryReviewHints, streamPositionHints } = await vite.ssrLoadModule("/src/hint-history.ts");
const { reviewQuickHint } = await vite.ssrLoadModule("/src/review-quick.ts");
const { defaultAiStyle, difficultyDetails, difficultyLabel, difficultySummary } =
  await vite.ssrLoadModule("/src/difficulty.ts");
const { modelLabel, analysisSource } = await vite.ssrLoadModule("/src/model-label.ts");
const { boards, pieces, parseKit, presets, signals, signalFill } = await vite.ssrLoadModule("/src/kit.ts");
const { hintWeight } = await vite.ssrLoadModule("/src/hint-style.ts");
after(() => vite.close());

test("棋盘显示偏好只接受范围内的整数档位，缺失或损坏时使用自适应", () => {
  for (let level = -8; level <= 2; level++) assert.equal(parseScale(String(level)), level);
  for (const invalid of [null, "", "-9", "3", "0.5", "NaN", "large", "Infinity"]) {
    assert.equal(parseScale(invalid), 0);
  }
});

test("关键手按严重程度精选，精选和全部按手数升序，缺失数据不出题", async () => {
  const { readFile } = await import("node:fs/promises");
  const sample = JSON.parse(await readFile(new URL("./fixtures/keys.json", import.meta.url), "utf8"));
  const record = { file: "sample.sgf", size: 19, record_version: "v",
    moves: sample.moves.map((point, i) => ({ color: 1 + i % 2, point })) };
  const data = { file: record.file, record_version: "v", perspective:"black", pick_version:2,
    model:"test", backend:"eigen", visits:160, positions: [] };
  for (const c of sample.cases) {
    const sign = c.side === 1 ? 1 : -1;
    const wr = percent => c.side === 1 ? percent/100 : 1-percent/100;
    data.positions[c.n-1] = { n:c.n-1, ...estimate(.5,0),
      best: { point:c.top[0][0], ...estimate(wr(c.best), sign*c.loss) } };
    data.positions[c.n] = { n:c.n, ...estimate(wr(c.actual),0) };
  }
  const numbers = (side, all = false, analysis = data) => keyMoves(record, analysis, side, all).map(m => m.n);
  assert.deepEqual(numbers(1), [9, 35, 59]);
  assert.deepEqual(numbers(2), [14, 22, 44]);
  assert.deepEqual(numbers(0), [14, 22, 35]);
  assert.deepEqual(numbers(0, true), [9, 14, 22, 35, 44, 59]);
  assert.deepEqual(numbers(0, false, { ...data, positions: data.positions.slice(0, 23) }), [9, 14, 22]);
  assert.deepEqual(keyMoves(record,{...data,pick_version:1},1), []);
  for (const field of ["model", "backend"]) {
    for (const bad of [123, true, {}, "  ", null]) {
      assert.deepEqual(keyMoves(record, { ...data, [field]: bad }, 0, true), []);
    }
  }
  data.positions[34].best.point = data.positions[58].best.point;
  assert.deepEqual(numbers(1), [9, 35]);
  assert.deepEqual(numbers(1, true), [9, 35, 59]);
  data.positions[34].best = null;
  assert.equal(keyMoves(record,data,1,true).length,2);
  data.positions[34].best = { ...estimate(.9, 9) };
  assert.equal(keyMoves(record,data,1,true).length,2);
  for (const point of [-1, 361, 1.5, "0", false]) {
    data.positions[34].best.point = point;
    assert.equal(keyMoves(record,data,1,true).length,2);
  }
  for (const point of [0, null]) {
    data.positions[34].best.point = point;
    assert.equal(keyMoves(record,data,1,true).length,3);
  }
});

test("关键手胜率变化按落子前后计算，与一选损失分开，未知估值不伪造变化", () => {
  const item = { before: estimate(.55, 1), after: estimate(.52, 3), color: 2 };
  assert.equal(keyMoveChange(item), "+3.0");
  assert.equal(keyMoveChange({ ...item, color: 1 }), "−3.0");
  assert.equal(keyMoveChange(item, estimate(.40, -1)), "+15.0");
  assert.equal(keyMoveChange(item, estimate(.5503, 1)), "0.0");
  for (const choice of [null, estimate(null, 0), estimate(1.1, 1), estimate(.4, null)]) {
    assert.equal(keyMoveChange(item, choice), null);
  }
});

test("趋势只沿真实前缀保留，空缺不连线，同手数重下区分停着和零点", () => {
  const state = (...points) => ({ id: "a", size: 9, komi: 7.5, to_play: points.length % 2 + 1,
    moves: points.map((point, i) => ({ point, color: i % 2 + 1 })) });
  const hist = [0, 2, 3].map(n => ({ n, wr: 0.3, lead: -1, visits: 400, source: "hint" }));
  assert.deepEqual(curvePoints(hist, 4).map(p => [p.x, p.join]), [[0, false], [.5, false], [.75, true]]);
  assert.deepEqual(trimTrend(hist, state(1,0,2), state(1,null,2)), [hist[0]]);
  assert.deepEqual(trimTrend(hist, state(1,0,2), state(1,0)), hist.slice(0,2));
  assert.deepEqual(trimTrend(hist, state(1,0,2), {...state(1,0,2), id: "b"}), []);
  assert.equal(acceptPoint(hist, { ...hist[2], visits: 30, source: "territory" }), false);
  assert.equal(acceptPoint(hist, { ...hist[2], visits: 500, lead: 2 }), true);
  assert.equal(hist[2].lead, 2);
});

test("白方总分已含贴目，半目胜差保留原始目数", () => {
  assert.deepEqual(scoreParts({ black_area:184, white_area:184.5, margin:0.5 }, 7.5),
    { b:184, w:177, komi:7.5, total:184.5, margin:0.5 });
});

test("人类棋风默认按安装状态选择，兼容旧服务并区分两种 10K", () => {
  const status = {
    human_sl: { installed: true, model: "human.bin.gz" },
    engine: { backend: "tensorrt", model: "tf3-b11c768", gpu: true },
    difficulties: [{ id: "10k", visits: 64, cpu_visits: 64 }],
  };
  assert.equal(defaultAiStyle(status), "human");
  assert.match(difficultyDetails("10k", status, "rank"), /旧版/);
  status.default_ai_style = "human";
  assert.match(difficultyDetails("10k", status, "human"), /Human SL.*10K.*64 visits/);
  assert.match(difficultyDetails("10k", status, "rank"), /估计.*1 visit/);
  assert.notEqual(difficultyLabel("10k", "human"), difficultyLabel("10k", "rank"));
  assert.match(difficultySummary("10k", status, "human"), /10K/);
  assert.equal(defaultAiStyle({ human_sl: { installed: false } }), "rank");
  assert.equal(defaultAiStyle({ ...status, default_ai_style: "rank" }), "rank");
});


test("分析来源使用可读型号和真实预算，陌生权重不暴露原始文件或路径", () => {
  for (const [file, id] of [
    ["kata1-tf3-b11c768-s12802M-d6703M.bin.gz", "TF3"],
    ["kata1-b18c384nbt.bin.gz", "B18"],
    ["g170e-b10c128.bin.gz", "B10"],
    ["lionffen_b6c64.txt.gz", "B6"],
    ["b18c384nbt-humanv0.bin.gz", "Human SL"],
  ]) {
    assert.ok(modelLabel(file).includes(id));
    assert.ok(!analysisSource(file, 800).includes(file));
  }
  assert.match(analysisSource("weights/g170e-b10c128.bin.gz", 160), /B10.*160/);
  assert.equal(modelLabel("private/tf3-backup.bin.gz"), "其他模型");
  assert.equal(modelLabel(123), "其他模型");
  assert.equal(analysisSource("unknown", -1), "模型 · 其他模型");
  assert.equal(analysisSource(undefined, 0), "");
});

test("TensorRT 与 OpenCL 显示 TF3 型号及 GPU 预算，模型文件名只用于内部", () => {
  const model = "kata1-tf3-b11c768-s12802M-d6703M.bin.gz";
  for (const backend of ["tensorrt", "opencl"]) {
    const status = {
      engine: { backend, model, gpu: true },
      difficulties: [{ id: "max", visits: 800, cpu_visits: 160 }],
    };
    const full = difficultyDetails("max", status);
    const short = difficultySummary("max", status);
    assert.ok(full.includes("tf3-b11c768"));
    assert.equal(status.engine.model, model);
    for (const text of [full, short]) {
      assert.ok(text.includes("KataGo TF3"));
      assert.ok(!text.includes(".bin.gz"));
      assert.ok(text.includes(backend));
      assert.ok(text.includes("800"));
    }
  }
});

function report(n, color, root, point = 0) {
  return {
    move_count: n, to_play: color, winrate_black: root, visits: 80, thinking: false, engine_id:"test",
    ai_visits:40, budget_visits:100, stop_reason:"visits", ownership:Array(81).fill(0),
    pass_winrate_black:null,pass_score_lead_black:null,
    score_lead_black: 2, recommend_pass: false,
    moves: [{ order: 0, point, winrate_black: Math.min(1, root + 0.01), score_lead_black: 2.5 }],
  };
}

test("先按落子方做差再取整，显示正负百分点并消除负零", () => {
  assert.equal(winrateChange(0.52, 0.551, 1), "+3.1");
  assert.equal(winrateChange(0.52, 0.551, 2), "−3.1");
  assert.equal(winrateChange(0.52, 0.5135, 2), "+0.7");
  assert.equal(winrateChange(0.52, 0.5196, 1), "0.0");
  assert.equal(winrateChange(0, 1, 2), "−100.0");
});

function estimate(winrate_black, score_lead_black) {
  return { winrate_black, score_lead_black };
}

test("推荐和整谱共用一选作基准，两项损失取较差一档且边界归入下一档", () => {
  for (const color of [1, 2]) {
    const hint = report(7, color, 0.49);
    const pick = hint.moves[0];
    const review = { n: 7, best: pick, ...estimate(0.49, 2) };
    const sign = color === 1 ? 1 : -1;
    for (const [win, points, grade] of [
      [0.99, 0.49, "good"], [1, 0, "normal"], [0, 0.5, "normal"],
      [3, 0, "slow"], [0, 1, "slow"], [8, 0.5, "doubtful"], [1, 2, "doubtful"],
      [15, 0, "bad"], [0, 5, "bad"], [-2, 7, "bad"], [16, -2, "bad"],
    ]) {
      const after = estimate(0.5 - sign * win / 100, 2.5 - sign * points);
      const result = assessMove(hint, after, 8, color);
      assert.deepEqual(result, assessMove(review, after, 8, color));
      assert.equal(result.grade, grade);
      assert.equal(result.winLoss, Math.max(0, win));
      assert.equal(result.pointLoss, Math.max(0, points));
    }
  }
});

test("黑白双方接近必胜或必败时，不能因胜率几乎不变而忽略大幅损目", () => {
  for (const color of [1, 2]) {
    const sign = color === 1 ? 1 : -1;
    for (const [win, lead] of [[0, -22], [0.0001, -18], [0.9999, 18], [1, 22]]) {
      const before = report(1, color, win);
      Object.assign(before.moves[0], estimate(win, lead));
      const after = estimate(win, lead - 6 * sign);
      const result = assessMove(before, after, 8, color);
      assert.equal(result.grade, "bad");
      assert.equal(result.byPoints, true);
      assert.equal(result.winLoss, 0);
      assert.equal(result.pointLoss, 6);
      assert.notEqual(hintBackground(result), hintBackground(assessMove(before, after, 0, color)));
    }
  }
});

test("一选按引擎排序，包含 0 点和停一手，不拼接不同候选的胜率与目差", () => {
  const before = report(7, 2, 0.49);
  before.moves.unshift({ order: 1, point: 8, ...estimate(0.45, 4.5) });
  assert.equal(topPick(before).point, 0);
  assert.equal(assessMove(before, before.moves[0], 8, 2).grade, "doubtful");
  assert.equal(assessMove(before, estimate(0.61, 10), 0, 2).grade, "preferred");
  before.recommend_pass = true;
  before.pass_winrate_black = 0.45;
  before.pass_score_lead_black = -0.5;
  const best = topPick(before);
  assert.equal(best.point, null);
  for (const position of [before, { best, ...estimate(0.49, 2) }]) {
    assert.equal(assessMove(position, best, null, 2).grade, "preferred");
    assert.equal(assessMove(position, estimate(0.45, 4.5), 0, 2).grade, "bad");
  }
});

test("旧缓存缺少一选目差时改用落子前局面，缺失估计或棋色不符时不猜评级", () => {
  const before = { ...estimate(0.5, 4), best: { point: 9, winrate_black: 0.8 } };
  const after = estimate(0.49, 2.5);
  const result = assessMove(before, after, 0, 1);
  assert.equal(result.grade, "slow");
  assert.equal(result.againstPick, false);
  assert.equal(result.winLoss, 1);
  assert.equal(assessMove(before, estimate(0.5, null), 0, 1), null);
  assert.equal(assessMove(before, estimate(NaN, 0), 0, 1), null);
  assert.equal(assessMove(report(7, 2, 0.49), after, 0, 1), null);
});

function response(data) {
  return new Response(JSON.stringify(data) + "\n");
}

function mockFetch(t, handler) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  t.after(() => { globalThis.fetch = original; });
}

test("悔棋使首报前的推荐流结束，棋盘通知尚未到达时也不报引擎故障", async t => {
  const game = { id: "undo", size: 9, komi: 7.5, status: "playing", to_play: 2,
    moves: [{ color: 1, point: 0 }] };
  const undone = { ...game, moves: [], to_play: 1 };
  const updates = [];
  let current = undone;
  let stream = "";
  mockFetch(t, async path => {
    if (path === "/api/state") return response({ game: current });
    assert.equal(path, "/api/game/hint/stream");
    return new Response(stream);
  });
  const run = position => streamPositionHints(position, position.moves.length,
    new AbortController().signal, h => updates.push(h));
  await run(game);
  current = { ...game, moves: [{ color: 1, point: 1 }] };
  await run(game); // 同手数改走也已过期
  assert.deepEqual(updates, []);
  current = undone;
  stream = JSON.stringify(report(0, 1, .55)) + "\n";
  await run(undone);
  assert.equal(updates.length, 1);
  assert.equal(updates[0].move_count, 0);
});

test("当前局面的空响应、引擎明确报错和首报超时仍提示失败", async t => {
  const game = { id: "empty", size: 9, komi: 7.5, status: "playing", to_play: 1, moves: [] };
  let stream = new Response("");
  mockFetch(t, async path => {
    if (path === "/api/state") return response({ game });
    return stream;
  });
  const run = () => streamPositionHints(game, 0, new AbortController().signal, assert.fail);
  await assert.rejects(run, { code: "engine.not_ready" });
  for (const code of ["engine.not_ready", "engine.analyze_timeout"]) {
    stream = response({ error: { code, args: {} } });
    await assert.rejects(run, { code });
  }
});

test("重开推荐不让浅报覆盖一选、当前估计和下一手评级的基准", async (t) => {
  const game = { id: "repeat", size: 9, komi: 7.5, moves: [], to_play: 1 };
  let current = { ...report(0, 1, .77, 38), visits: 900 };
  mockFetch(t, async () => response(current));
  const updates = [];
  const run = () => streamPositionHints(game, game.moves.length,
    new AbortController().signal, h => updates.push(h));
  await run();
  bus.dispatchEvent(Object.assign(new Event("ws"), { detail: { type: "engine" } }));
  current = { ...report(0, 1, .30, 20), visits: 30 };
  await run();
  assert.equal(updates[1].winrate_black, .77);
  assert.equal(updates[1].moves[0].point, 38);
  game.moves.push({ color: 1, point: 38 });
  game.to_play = 2;
  current = report(1, 2, .76);
  await run();
  assert.equal(updates[2].previous.before.visits, 900);
  assert.equal(assessMove(updates[2].previous.before, current, 38, 1).grade, "preferred");
});

test("被面板拒绝的报告不写历史，真正换引擎时同局旧报告失效", async t => {
  const game = { id: "rejected", size: 9, komi: 7.5, moves: [], to_play: 1 };
  let current = { ...report(0, 1, .77), visits: 900 };
  let lookups = 0;
  mockFetch(t, async path => {
    if (path.includes("previous")) { lookups++; return response(report(0, 1, .69)); }
    return response(current);
  });
  const run = fn => streamPositionHints(game, game.moves.length, new AbortController().signal, fn);
  await run(() => true);
  bus.dispatchEvent(Object.assign(new Event("ws"), { detail: { type: "engine_restarted" } }));
  current = { ...report(0, 1, .20), visits: 30 };
  await run(h => { assert.equal(h.visits, 30); return false; });
  current = report(1, 2, .7);
  game.moves = [{ color: 1, point: null }];
  game.to_play = 2;
  let last;
  await run(h => { last = h; });
  assert.equal(lookups, 1);
  assert.equal(last.previous.before.winrate_black, .69);
});

test("复用同一前缀的最新推荐，改走后补算一次，旧服务返回当前局面时不误判", async (t) => {
  const game = { id: "test", size: 9, komi: 6.5, moves: [] };
  const requests = [];
  let current = report(0, 1, 0.52);
  let previous;
  mockFetch(t, async path => {
    requests.push(path);
    return response(path.endsWith("/stream") ? current : previous);
  });
  async function hints() {
    const updates = [];
    await streamPositionHints(game, game.moves.length, new AbortController().signal, h => updates.push(h));
    return updates.at(-1);
  }
  assert.equal((await hints()).previous, undefined);
  game.moves.push({ color: 1, point: 0 });
  current = report(1, 2, 0.55);
  assert.equal((await hints()).previous.before.winrate_black, 0.52);
  assert.deepEqual(requests, ["/api/game/hint/stream", "/api/game/hint/stream"]);
  game.moves = [{ color: 1, point: 3 }, { color: 2, point: null }];
  current = report(2, 1, 0.6);
  previous = report(1, 2, 0.49);
  const last = (await hints()).previous;
  assert.equal(last.point, null);
  assert.equal(last.before.winrate_black, 0.49);
  assert.equal(requests.at(-1), "/api/game/hint?previous=true");
  game.id = "new";
  previous = current;
  assert.equal((await hints()).previous.before, "legacy");
});

test("原谱快搜只接纳同源、同手、同轮次的有效估计和应手", async t => {
  const record = { file: "目录/棋 +&#?.sgf", size: 9, record_version: "v1", moves: [] };
  const good = { ...report(0, 2, .55), record_version: "v1" };
  good.moves[0].pv = [0, null, 80];
  let result = good;
  const urls = [];
  mockFetch(t, async path => { urls.push(path); return response(result); });
  const controller = new AbortController();
  const run = (src = record) => reviewQuickHint(src, 0, 2, controller.signal);
  for (const record_version of [undefined, "", null, " "]) {
    await assert.rejects(run({ ...record, record_version }), { code: "record.stale" });
  }
  assert.equal(urls.length, 0);
  assert.deepEqual(await run(), good);
  const url = new URL(urls[0], "http://localhost/");
  assert.equal(url.pathname, "/api/review/hint");
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    file: record.file, moves: "0", record_version: "v1",
  });
  for (const bad of [{ record_version: undefined }, { record_version: "v2" },
    { move_count: 1 }, { to_play: 1 }]) {
    result = { ...good, ...bad };
    await assert.rejects(run(), { code: "record.stale" });
  }
  const move = good.moves[0];
  for (const bad of [{ winrate_black: 1.2 }, { score_lead_black: null },
    { pass_winrate_black: -1 }, { moves: [{ ...move, point: 81 }] },
    { moves: [{ ...move, pv: [1, 2] }] }, { moves: [{ ...move, pv: [0, 81] }] },
    { moves: [{ ...move, score_lead_black: "2" }] }, { moves: null }]) {
    result = { ...good, ...bad };
    await assert.rejects(run(), { code: "review.invalid_result" });
  }
  const requests = urls.length;
  controller.abort();
  await assert.rejects(run(), { name: "AbortError" });
  assert.equal(urls.length, requests);
});

test("复盘仅请求落子前的前缀，导航后丢弃迟到的补算结果", async (t) => {
  const record = { file: "demo.sgf", size: 9, komi: 0.5, record_version: "demo-v1",
    moves: [{ color: 2, point: 0 }, { color: 1, point: 4 }] };
  const controller = new AbortController();
  const updates = [];
  const paths = [];
  mockFetch(t, async path => {
    paths.push(path);
    if (path.includes("/stream")) return response({...report(1, 1, 0.6),record_version: record.record_version});
    controller.abort();
    return response({ ...report(0, 2, 0.55), record_version: "demo-v1" });
  });
  await streamPositionHints(record, 1, controller.signal, h => updates.push(h));
  assert.deepEqual(paths, [
    "/api/review/hint/stream?file=demo.sgf&moves=1&record_version=demo-v1", "/api/review/hint?file=demo.sgf&moves=0&record_version=demo-v1",
  ]);
  assert.equal(updates.length, 1);
  assert.deepEqual(updates[0].previous, { color: 2, point: 0, before: "pending" });
});

test("白先停着只补一次，换版本和重连不沿用被拒绝的估值", async t => {
  const record = { file: "white-pass.sgf", size: 9, komi: 0.5, record_version: "A",
    initial_player: 2, moves: [{ color: 2, point: null }] };
  const paths = [];
  let version = "wrong";
  mockFetch(t, async path => {
    paths.push(path);
    if (path.includes("/stream")) {
      const hint = {...report(1, 1, .45), record_version: record.record_version};
      return new Response([hint, hint].map(h => JSON.stringify(h) + "\n").join(""));
    }
    return response({ ...report(0, 2, .55), record_version: version, recommend_pass: true,
      pass_winrate_black: .45, pass_score_lead_black: 2 });
  });
  async function run() {
    const updates = [];
    await streamPositionHints(record, 1, new AbortController().signal, h => updates.push(h));
    return updates.at(-1).previous.before;
  }
  assert.equal(await run(), "stale");
  assert.equal(paths.length, 2);
  bus.dispatchEvent(Object.assign(new Event("ws"), { detail: { type: "engine" } }));
  version = "A";
  const prior = await run();
  assert.equal(prior.record_version, "A");
  assert.equal(assessMove(prior, report(1, 1, .45), null, 2).grade, "preferred");
  assert.equal((await run()).record_version, "A");
  assert.equal(paths.length, 5);
  record.record_version = "B";
  assert.equal(await run(), "stale");
  assert.equal(paths.length, 7);
  assert.match(paths.at(-1), /moves=0&record_version=B$/);
});

test("上一手补算在页面拒收后不写历史，试下也不能继承", async t => {
  const record = { file: "discard.sgf", size: 9, komi: 7.5, record_version: "V",
    moves: [{ color: 1, point: 0 }] };
  const trial = { ...record, id: "discard-trial", review_source: { file: record.file, moves: 1, version: "V" } };
  delete trial.file;
  const paths = [];
  mockFetch(t, async path => {
    paths.push(path);
    if (path.includes("/stream")) return response({...report(1, 2, .4),record_version: record.record_version});
    if (path.includes("/game/")) return response(report(0, 1, .6));
    return response({ ...report(0, 1, .71), record_version: "V" });
  });
  await streamPositionHints(record, 1, new AbortController().signal,
    h => h.previous.before === "pending");
  carryReviewHints(record, trial);
  const updates = [];
  await streamPositionHints(trial, 1, new AbortController().signal, h => updates.push(h));
  assert.equal(paths.at(-1), "/api/game/hint?previous=true");
  assert.equal(updates.at(-1).previous.before.winrate_black, .6);
});

test("从白先复盘点击一选试下，上一手沿用点击前的推荐", async (t) => {
  const record = { file: "trial.sgf", record_version: "trial-v1", size: 9, komi: 0.5, initial_player: 2, moves: [] };
  const trial = { id: "trial", size: 9, komi: 0.5, review_source: { file: record.file, moves: 0, version: record.record_version },
    moves: [{ color: 2, point: 0 }] };
  const paths = [];
  mockFetch(t, async path => {
    paths.push(path);
    return response(path.includes("review") ? {...report(0, 2, 0.52),record_version:record.record_version} : report(1, 1, 0.48));
  });
  const { signal } = new AbortController();
  await streamPositionHints(record, 0, signal, () => {});
  carryReviewHints(record, trial);
  const updates = [];
  await streamPositionHints(trial, 1, signal, h => updates.push(h));
  const { point, before } = updates[0].previous;
  assert.equal(assessMove(before, updates[0], point, 2).grade, "preferred");
  assert.equal(before.winrate_black, 0.52);
  assert.equal(paths.length, 2);
});

for (const phase of ["首报前", "补算中"]) {
  test(`订阅后${phase}整谱一选就绪，快搜不抢评级也不留在历史`, async t => {
    const record = { file: phase + ".sgf", record_version: "same", size: 9, komi: 6.5,
      moves: [{ color: 1, point: 30 }, { color: 2, point: 40 }], analysis: null };
    const basis = { n: 0, ...estimate(.81, 5), best: { point: 30, ...estimate(.82, 6) } };
    const full = { file: record.file, record_version: "same", positions: [basis] };
    let current = null;
    let calls = 0;
    let first = true;
    mockFetch(t, async path => {
      if (path.includes("/stream")) {
        if (first && phase === "首报前") current = full;
        return response({...report(1, 2, .50),record_version:record.record_version});
      }
      calls++;
      if (first) current = full;
      return response({ ...report(0, 1, .17), record_version: "same" });
    });
    const run = async () => {
      const updates = [];
      await streamPositionHints(record, 1, new AbortController().signal,
        h => updates.push(h), () => current);
      return updates.at(-1);
    };
    const last = await run();
    const before = last.previous.before;
    assert.equal(before, basis);
    assert.equal(winrateChange(before.winrate_black, last.winrate_black, 1), "−31.0");
    assert.equal(assessMove(before, last, 30, 1).grade, "preferred");
    const expected = phase === "首报前" ? 0 : 1;
    assert.equal(calls, expected);
    first = false;
    current = null;
    // 移除整谱后必须重新请求，不能从历史找回之前被整谱取代的补算。
    assert.equal((await run()).previous.before.winrate_black, .17);
    assert.equal(calls, expected + 1);
    current = full;
    assert.equal((await run()).previous.before, basis);
  });
}

test("整谱已有完整一选时直接复用，不额外发起低预算快搜", async (t) => {
  const before = { n: 0, ...estimate(0.9999, 22), best: { point: null, ...estimate(0.9999, 25) } };
  const record = { file: "cached.sgf", record_version:"cache", size: 9, komi: 0.5, moves: [{ color: 1, point: 0 }],
    analysis: { positions: [before] } };
  const paths = [];
  mockFetch(t, async path => {
    paths.push(path);
    return response({ ...report(1, 2, 0.9999), record_version:"cache",score_lead_black: 19 });
  });
  const updates = [];
  await streamPositionHints(record, 1, new AbortController().signal, h => updates.push(h));
  assert.deepEqual(paths, ["/api/review/hint/stream?file=cached.sgf&moves=1&record_version=cache"]);
  const current = updates[0];
  assert.equal(current.previous.before, before);
  assert.equal(assessMove(before, current, 0, 1).grade, "bad");
});


test("棋具偏好容错、分项选择与双损失色阶", () => {
  for (const raw of [null, "null", "{}", "bad", '{"piece":"__proto__","surface":false}']) {
    assert.deepEqual(parseKit(raw), presets[0]);
  }
  for (const p of presets) assert.deepEqual(parseKit(JSON.stringify(p)), p);
  assert.deepEqual(signals, ["blue", "pine", "iris", "ink"]);
  assert.equal(boards.length * pieces.length * signals.length, 64);
  assert.deepEqual(parseKit('{"piece":"glass","signal":"unknown"}'),
    { surface:"kaya", piece:"glass", signal:"blue" });
  const weight = (winLoss, pointLoss) => hintWeight({winLoss, pointLoss});
  assert.equal(weight(3, 1), 0);
  assert.equal(weight(14, 2), 0.5);
  assert.equal(weight(2, 4), 0.5);
  assert.equal(weight(25, 1), 1);
  assert.equal(weight(0, 10), 1);
  for (const style of signals) assert.doesNotMatch(signalFill(style, 1), /rgba/);
});

test("原绿只迁移一次，保留自定义盘材和棋子，其他偏好不改写", () => {
  const saved = [];
  const write = value => saved.push(value);
  const mapped = { surface: "slate", piece: "glass", signal: "pine" };
  assert.deepEqual(parseKit('{"surface":"slate","piece":"glass","signal":"old"}', write), mapped);
  for (const surface of boards) for (const piece of pieces) for (const signal of signals) {
    const kit = { surface, piece, signal };
    assert.deepEqual(parseKit(JSON.stringify(kit), write), kit);
  }
  assert.deepEqual(saved, [mapped]);
});

test("原谱推荐拒绝错版本、缺版本、错手数和错色报告", async t => {
  const record = {file:"同名.sgf",record_version:"live",size:9,komi:6.5,moves:[]};
  let data;
  mockFetch(t, async () => response(data));
  for(const patch of [{record_version:undefined},{record_version:"wrong"},{move_count:1},{to_play:2}]){
    data = {...report(0,1,.71),record_version:"live",...patch};
    await assert.rejects(streamPositionHints(record,0,new AbortController().signal,
      ()=>assert.fail("过期报告")),{code:"record.stale"});
  }
});

test("实际引擎回落即使漏收 WS 也不沿用旧深报告",async t=>{
  const source={id:"engine-swap",size:9,komi:7.5,moves:[],to_play:1};
  let frame={...report(0,1,.77),engine_id:"gpu",visits:900,ownership:Array(81).fill(.5)};
  mockFetch(t,async()=>response(frame));
  const updates=[];
  const run=()=>streamPositionHints(source,0,new AbortController().signal,h=>updates.push(h));
  await run();
  frame={...report(0,1,.2),engine_id:"cpu",visits:80,ownership:Array(81).fill(-.5)};
  await run();
  assert.equal(updates[1].visits,80);
  assert.equal(updates[1].winrate_black,.2);
  assert.equal(updates[1].ownership[0],-.5);
  assert.ok(!updates[1].retained);
});

for (const reason of ["record.stale","engine.exited","mixed"]) {
  test("流失效时取消上一手，迟到结果不回写 " + reason, async t => {
    const record={file:reason+".sgf",record_version:"one",size:9,komi:6.5,moves:[{color:1,point:30}]};
    const frame={...report(1,2,.55),record_version:"one",engine_id:"E1",thinking:true,stop_reason:null};
    const last=reason==="mixed"?{...frame,engine_id:"E2"}:{error:{code:reason,args:{}}};
    let resolve, priorSignal;
    mockFetch(t,async (url,init)=>{
      if (url.includes("/stream")) return new Response([frame,last].map(d=>JSON.stringify(d)+"\n").join(""));
      priorSignal=init.signal;
      return new Promise(done=>{resolve=done;});
    });
    const updates=[];
    await assert.rejects(streamPositionHints(record,1,new AbortController().signal,h=>updates.push(h)),
      {code:reason==="mixed"?"engine.exited":reason});
    assert.ok(priorSignal.aborted);
    resolve(response({...report(0,1,.85),record_version:"one"}));
    await new Promise(done=>setImmediate(done));
    assert.equal(updates.length,1);
  });
}

test("传输检查拒绝不完整身份、过期类型和坏估值，保留零与停着", async () => {
  const g = await vite.ssrLoadModule("/src/generated/guards.ts");
  const event = {type:"clocks",instance_id:"server",state_seq:0,revision:"v",clocks:{},to_play:2,status:"playing"};
  assert.ok(g.WsEvent(event));
  for(const bad of [{revision:" "},{instance_id:null},{state_seq:-1},{type:"unknown"}]) {
    assert.ok(!g.WsEvent({...event,...bad}));
  }
  const h=report(0,1,0);
  assert.ok(g.HintFrame(h));
  for (const bad of [{winrate_black:1.1},{score_lead_black:null},{ownership:[Infinity]},{moves:[{...h.moves[0],point:-1}]}]){
    assert.ok(!g.HintFrame({...h,...bad}));
  }
  for(const point of [0,null]) assert.ok(g.VariationFrame({done:true,moves:[{color:1,point,captured:[]}]}));
});

test("畸形对局报告无法进入推荐历史", async t => {
  const game={size:9,komi:7.5,id:"fail",moves:[],to_play:1};
  let reply;
  mockFetch(t,async()=>response(reply));
  for(const patch of [{engine_id:undefined},{engine_id:" "},{engine_id:null},{score_lead_black:null},{moves:[{...report(0,1,0).moves[0],point:81}]},
      {winrate_black:5},{ownership:[0]},{thinking:true}]){
    reply={...report(0,1,.5),...patch};
    await assert.rejects(streamPositionHints(game,0,new AbortController().signal,()=>assert.fail()),{code:"review.invalid_result"});
  }
});

test("逐行接口和普通请求对 422 与结构化错误使用同一分类",async t=>{
  const {api,readAnalysis}=await vite.ssrLoadModule("/src/api.ts");
  let detail;
  mockFetch(t,async()=>Response.json({detail},{status:Array.isArray(detail)?422:409}));
  for (const run of [()=>api("/api/state"),()=>readAnalysis("/api/game/hint/stream",{}).next()]) {
    detail=[{msg:"Field required",loc:["body","revision"]}];
    await assert.rejects(run(),{message:"422"});
    detail={code:"game.stale",args:{}};
    await assert.rejects(run(),{code:"game.stale"});
  }
});

test("双方报告按各自可评实战为分母，点 0、停着与缺失一选分开", async () => {
  const {performanceFor} = await vite.ssrLoadModule("/src/features/review/performance.ts");
  const moves = [null,null,null,0,null,2,null,3].map((point,i)=>({point,color:1+i%2}));
  const positions = Array.from({length:9},(_,n)=>({n,...estimate(.5,1),best:null}));
  const record = {file:"a",record_version:"v",size:19,moves,
    analysis:{file:"a",record_version:"v",perspective:"black",pick_version:2,fingerprint:"f",
      model:"test",backend:"eigen",visits:160,positions}};
  positions[3].best = {point:0,...estimate(.5,-2)};
  positions[5].best = {point:1,...estimate(.5,-2)};
  const white = performanceFor(record,2);
  assert.deepEqual([white.total,white.rated,white.hits,white.rate,white.average,white.first.n],
    [4,2,1,50,1.5,6]);
  assert.equal(performanceFor(record,1).average,null);
  positions[7].best = {point:1,...estimate(.5,-6)};
  assert.equal(keyMoves(record,record.analysis,2).length,1);
  const next = performanceFor(record,2);
  assert.deepEqual(next.questions.map(m=>m.n),[6,8]);
  assert.equal(next.first.n,8);
  positions[5].best.point=null;
  assert.equal(performanceFor(record,2).rated,3);
  record.analysis.fingerprint=null;
  assert.equal(performanceFor(record,2),null);
});

test("双方估算只接受新版同谱同轮、按色有序且样本完整的参考区间", async () => {
  const { matchesReport } = await vite.ssrLoadModule("/src/features/review/useStrength.ts");
  const record = {file:"a",record_version:"v",analysis_revision:"c"};
  const snap={...record,scale:"human-profile-v5",model_key:"f".repeat(64),scope:"both",job_id:"j",basis:"b",completed:192,total:192,state:"done",
    sides:[1,2].map(color=>({color,eligible:33,sampled:32,status:"estimated",rating:{low:2,center:4.1,high:6}}))};
  assert.ok(matchesReport(snap,record));
  const withBlack = patch => ({...snap,sides:[{...snap.sides[0],...patch},snap.sides[1]]});
  assert.ok(matchesReport(withBlack({rating:{low:0,center:1,high:5}}),record));
  assert.ok(matchesReport(withBlack({rating:null,status:"indistinct"}),record));
  assert.ok(!matchesReport({...withBlack({rating:null,status:"too_short",sampled:0,eligible:16}),
    scope:"white",total:96,completed:96},record));
  assert.ok(matchesReport({...withBlack({rating:null,status:"too_short",sampled:0,eligible:11}),
    scope:"white",total:96,completed:96},record));
  for(const patch of [{job_id:null},{basis:null},{completed:639},{state:"running"},
    {scale:"human-profile-v1"},{scale:"human-profile-v4"},{model_key:null},{total:96,completed:96},
    {analysis_revision:"old"},{record_version:"old"},{file:"x"},{sides:[]},
    {sides:[...snap.sides].reverse()}]) assert.equal(matchesReport({...snap,...patch},record),false);
  for(const patch of [{sampled:31},{eligible:3},{ranks:["9d"]},{rating:{low:3,center:2,high:4}},{rating:{low:3,center:3,high:3}},
    {rating:{low:0,center:3,high:14}},{rating:{low:0,center:NaN,high:7}},{rating:null},{status:"indistinct"},
    {status:"indistinct",rating:null,sampled:31},{status:"pending",rating:null}])
    assert.equal(matchesReport(withBlack(patch),record),false);
});

test("整级整段保留尾零，跨级段连续且不造零级，非法值不展示",async()=>{
  const {rank,rankRange}=await vite.ssrLoadModule("/src/features/review/rank.ts");
  assert.deepEqual([0,1.1,3.99,4,4.1,4.9,5,5.9,13,14,NaN].map(rank),
    ["5.0K","3.9K","1.0K","1.0K","1.0K +0.1","1.0K +0.9","1.0D","1.9D","9.0D","—","—"]);
  assert.equal(rankRange({low:3.1,high:6.2}),"1.9K – 2.2D");
  assert.equal(new Set(Array.from({length:131},(_,i)=>rank(i/10))).size,131);
});

test("阶段独立分母、双指标和先验完整性按方计算，不用手后胜率筛样",async()=>{
  const {performanceReport}=await vite.ssrLoadModule("/src/features/review/performance.ts");
  const moves=Array.from({length:151},(_,i)=>({color:1+i%2,point:1}));
  const positions=Array.from({length:152},(_,n)=>({n,winrate_black:.5,score_lead_black:0,
    best_prior:1,best:{point:1,winrate_black:.5,score_lead_black:0}}));
  const record={file:"p",record_version:"r",size:19,moves,analysis:{file:"p",record_version:"r",
    perspective:"black",pick_version:2,backend:"eigen",model:"m",visits:160,fingerprint:"f",positions}};
  positions[0].winrate_black=.2;
  positions[0].best={point:0,winrate_black:.75,score_lead_black:8};
  positions[0].best_prior=.5;
  positions[2].winrate_black=.8;
  positions[2].best={point:0,winrate_black:.509,score_lead_black:.49};
  positions[1].best={point:0,winrate_black:.5,score_lead_black:-5};
  for(let i=4;i<60;i++) moves[i].point=null;
  const parts=performanceReport(record,true);
  assert.deepEqual(parts.map(p=>[p.start,p.end]),[[1,151],[1,60],[61,150],[151,151]]);
  const [black,white]=parts[1].sides;
  assert.deepEqual([black.rated,black.hits,black.quality.near,black.quality.severe,black.quality.handled,black.quality.critical],[2,0,1,1,1,2]);
  assert.equal(black.average,4.245);
  assert.equal(black.quality.win,12.95);
  assert.ok(Math.abs(black.quality.points-(5*.75+.49)/1.75)<1e-7);
  assert.ok(Math.abs(black.quality.adjustedWin-(15*.75+.9)/1.75)<1e-7);
  assert.equal(white.quality.severe,1);
  assert.equal(white.quality.win,15);
  assert.equal(parts[3].sides[1].quality,undefined);
  delete positions[2].best_prior;
  const quality=performanceReport(record,true)[1].sides[0].quality;
  assert.equal(quality.prior,false);
  assert.ok(Math.abs(quality.points-2.745)<1e-7);
});

test("棋力按原始手号划分，停着和缺失一选仍占手号，尾段与题面独立", async () => {
  const {performanceReport,initialSide,comparison} = await vite.ssrLoadModule("/src/features/review/performance.ts");
  const moves = Array.from({length:181},(_,i)=>({color:i%2+1,point:i}));
  moves[59].point=null;
  const positions = Array.from({length:182},(_,n)=>({n,...estimate(.5,0),best:
    n>=180 ? null : {point:200,...estimate(.5,n<60 ? 1 : n<120 ? 2 : 5)}}));
  const record = {file:"a",record_version:"v",size:19,moves,
    analysis:{file:"a",record_version:"v",perspective:"black",pick_version:2,fingerprint:"f",
      model:"test",backend:"eigen",visits:160,positions}};
  const parts=performanceReport(record);
  assert.deepEqual(parts.map(p=>[p.start,p.end]),[[1,181],[1,60],[61,120],[121,180],[181,181]]);
  assert.deepEqual(parts.map(p=>p.sides[1].rated),[89,29,30,30,0]);
  assert.equal(parts[1].sides[1].total,30);
  assert.equal(parts[2].sides[0].first.n,61);
  assert.equal(parts[3].sides[0].first.n,121);
  assert.equal(parts[0].sides[0].first.n,121);
  assert.equal(parts[4].sides[0].total,1);
  assert.equal(parts[4].sides[0].rate,null);
  assert.equal(parts[4].sides[0].first,undefined);
  assert.equal(parts[0].sides[1].questions.length,0);
  assert.deepEqual(comparison(parts,1),{index:3,rate:0,from:2,to:5});
  assert.equal(comparison(parts,2),undefined);
  assert.equal(initialSide(record,2,parts[0]),2);
  assert.equal(initialSide({...record,player_color:2},1,parts[0]),2);
  assert.equal(initialSide(record,0,parts[0]),1);
  assert.equal(performanceReport({...record,size:13}).length,1);
  const short={...record,moves:moves.slice(0,60),analysis:{...record.analysis,positions:positions.slice(0,61)}};
  assert.equal(performanceReport(short).length,1);
});

test("棋力进度只按已核实的任务及连续序号合并，未完成的一方不能提前带档",async()=>{
  const {mergeProgress,matchesReport}=await vite.ssrLoadModule("/src/features/review/useStrength.ts");
  const r={file:"a",record_version:"v",analysis_revision:"a"};
  const e={...r,type:"strength_progress",scale:"human-profile-v5",model_key:"f".repeat(64),basis:"test",job_id:"j",
    scope:"white",seq:3,completed:70,total:96,state:"running",eta:50};
  const snap={...e,seq:2,completed:40,sides:[
    {color:1,eligible:34,sampled:32,status:"estimated",rating:{low:6,center:7,high:8}},
    {color:2,eligible:33,sampled:2,status:"pending",rating:null}]};
  assert.ok(matchesReport(snap,r));
  const merged=mergeProgress(snap,e,r);
  assert.equal(merged.completed,70);
  assert.equal(merged.sides[1].sampled,23);
  assert.deepEqual(merged.sides[0],snap.sides[0]);
  assert.equal(mergeProgress(snap,{...e,seq:2},r),"ignore");
  assert.equal(mergeProgress(snap,{...e,file:"other"},r),"ignore");
  for(const patch of [{seq:4},{job_id:"x"},{basis:"x"},{state:"done"},{scope:"black"},{completed:500}])
    assert.equal(mergeProgress(snap,{...e,...patch},r),"refresh");
  assert.equal(matchesReport({...snap,scope:"black"},r),false);
  assert.equal(matchesReport({...snap,sides:[snap.sides[0],{...snap.sides[1],rating:{low:3,center:5,high:7}}]},r),false);
});

test("短练只选最早三道启用到期题，题面切换和小结独立", async () => {
  const { dueBatch, sameTicket, totals } = await vite.ssrLoadModule("/src/features/study/batch.ts");
  const cards = Array.from({length:8},(_,i)=>({active:true, archived:false, edition:String(i), exercise:i, revision:0, due:9-i}));
  for(const n of [0,1,3,8]) assert.equal(dueBatch(cards.slice(0,n),10).length, Math.min(3,n));
  assert.deepEqual(dueBatch(cards, 4).map(c=>c.due),[2,3,4]);
  for(const diff of [{active:false},{archived:true},{edition:"x"},{revision:1},{due:11}])
    assert.equal(sameTicket(cards[0], {...cards[0],...diff}),false);
  assert.deepEqual(totals(["answered","skipped","pending"]),{answered:2,pending:1,skipped:1,revealed:0});
});

test("先练校验完整缓存的最低预算、来源字段和当前前缀", async () => {
  const { firstState } = await vite.ssrLoadModule("/src/features/review/practice-entry.ts");
  const cache = { file:"x", record_version:"v", backend:"eigen", model:"b10", fingerprint:"f",
    visits:320, positions:[{},{},{}], pick_version:2 };
  const detail = {file:"x",record_version:"v",analysis_revision:"a",player_color:2,moves:[{},{}]};
  const job={fingerprint:"f",job_id:"j",backend:"eigen",model:"b10",visits:160};
  const selection = {file:"x",loading:false};
  const seen = [];
  for(const item of [cache,{...cache,fingerprint:" "},{...cache,model:""},{...cache,visits:64}]) {
    const state=firstState({detail:{...detail,analysis:item},analysis:item,reviewRunning:item!==cache,
      activeJob:{...job,status:item===cache?"done":"running"},publishedJob:"j"},selection,
      (side,tentative)=>{seen.push([side,tentative]);return true});
    if (item!==cache) assert.ok(state.running && !state.empty);
  }
  const partial = {...cache, positions:[{},{}]};
  firstState({detail,analysis:partial,activeJob:{...job,progress:2},reviewRunning:true},selection,
    (side,tentative)=>{seen.push([side,tentative]);return true});
  assert.deepEqual(seen,[[2,false],[2,true]]);
});

test("近况逐盘等权，排除重复、缺日期和异源，按时间保留十盘", async () => {
  const { compareRecent, distribution } = await vite.ssrLoadModule("/src/features/review/recent.ts");
  const games = Array.from({length:12}, (_,i) => {
    const file = "g"+i;
    const record = { file, date:"2026-01-"+String(i+1).padStart(2,"0"), record_version:"v", analysis_revision:"a",
      size:19, komi:7.5, initial_stones:[], initial_player:1, conditions:{stated_komi:true,rule:"Chinese",main:"300",overtime:"30x3",handicap:0},
      moves:Array.from({length:120},(_,n)=>({point:(n+i)%361,color:1+n%2})),
      analysis:{file,record_version:"v",fingerprint:"f",perspective:"black",model:"m",backend:"eigen",visits:160,pick_version:2,
        positions:Array.from({length:121},(_,n)=>({n,winrate_black:.5,score_lead_black:0,best:{point:300,winrate_black:.7,score_lead_black:i}}))}};
    return {file,version:"v",record,opponent:"human",mode:"ordinary",side:1,rank:""};
  });
  const {sets,excluded}=compareRecent([...games,games[0]]);
  assert.equal(sets[0].rows.length,10);
  assert.deepEqual(sets[0].rows[0].windows,[11,11]);
  assert.deepEqual(sets[0].summary, {median:6.5,low:4.25,high:8.75});
  assert.equal(sets[0].older.median,4);
  assert.equal(sets[0].newer.median,9);
  assert.deepEqual(excluded.map(e=>e.reason),["duplicate","older","older"]);
  assert.equal(distribution([1,2,3,4]),null);
  games[0].record.date="2026-02-30"; games[1].side=undefined;
  games[2].record.analysis.visits=800;
  games[3].record.conditions.main="1800";
  games[4].record.analysis_revision=null;
  games[6].mode="teaching"; games[7].record.conditions.stated_komi=false;
  const grouped=compareRecent(games);
  assert.equal(grouped.sets.length,4);
  assert.deepEqual(grouped.excluded.map(e=>e.reason),["date","unconfirmed","unverified","unknown"]);
});

test("先练中断后可重试，终态加载期间不误报",async()=>{
  const { firstState }=await vite.ssrLoadModule("/src/features/review/practice-entry.ts");
  const prompt=flow=>firstState({detail:{file:"x",moves:[{}]},...flow},{file:"x",side:1},()=>false);
  assert.equal(prompt({}).failed,true);
  assert.equal(prompt({activeJob:{status:"done"},publishing:1}).failed,false);
  assert.equal(prompt({activeJob:{status:"done"},publishFailed:true}).failed,true);
});

test("引擎意外退出无附加信息时不显示占位符", async () => {
  const { errPayloadText } = await vite.ssrLoadModule("/src/i18n.ts");
  const error = args => errPayloadText({code:"engine.exited",args});
  assert.doesNotMatch(error({}),/[{}]/);
  assert.doesNotMatch(error({code:1}),/[{}]/);
  assert.match(error({code:1,tail:"demo"}),/demo/);
});

test("先练在切换实例或任务空闲后不使用尚待重核的旧完整缓存", async () => {
  const { firstState } = await vite.ssrLoadModule("/src/features/review/practice-entry.ts");
  const analysis = { file:"f", record_version:"x", positions:[{},{}], backend:"eigen",
    visits:160, fingerprint:"a", model:"B10", pick_version:2 };
  const detail = { file:"f", record_version:"x", analysis_revision:"y", analysis, moves:[{}] };
  const state = firstState({ detail, analysis, activeJob:null, reviewRunning:false },
    {file:"f", side:1, loading:false}, () => assert.fail("不能提前出题"));
  assert.equal(state.failed, true);
});

test("难度反馈按棋风、路数隔离，跳过缺档，边界不越级",async()=>{
  const {vote,suggestion}=await vite.ssrLoadModule("/src/features/desk/advice.ts");
  const s={mode:"ai",status:"ended",size:9,difficulty:"10k",ai_style:"rank",takeover:false};
  const options=["15k","10k","5k","max"];
  vote(s,"m","hard");
  assert.equal(suggestion(9,"rank",options,"m").id,"15k");
  assert.equal(suggestion(13,"rank",options,"m"),undefined);
  assert.equal(suggestion(9,"human",options,"m"),undefined);
  vote(s,"m","easy");
  assert.deepEqual(suggestion(9,"rank",["10k","max"],"n"),{id:"max",verdict:"easy",changed:true});
  vote({...s,difficulty:"max"},"m","easy");
  assert.equal(suggestion(9,"rank",options,"m").id,"max");
  vote({...s,difficulty:"max",ai_style:"human"},"m","right");
  assert.equal(suggestion(9,"human",["max"],"m").id,"max");
  vote({...s,takeover:true},"m","hard");
  assert.equal(suggestion(9,"rank",options,"m").id,"max");
});

test("七日回顾跨本地午夜、版本、先揭晓和归档边界",async()=>{
  const {recap}=await vite.ssrLoadModule("/src/features/study/week.ts");
  const now=+new Date(2026,3,19,10)/1000;
  const cards=[{active:true,edition:"a"},{active:false,edition:"b"},{active:true,edition:"c",archived:true}];
  const row=(d,loss=2,edition="a")=>({at:now-d*86400,grade:loss===null?null:loss?"bad":"good",loss,edition});
  const log=[row(7),row(6),row(5,null),row(5,0),row(3,2,"b"),row(4,2,"c")];
  assert.equal(recap(cards,log,now).length,1);
  assert.equal(recap(cards,log,now)[0].state,"week.recent");
  assert.equal(recap(cards,[...log,row(1)],now)[0].state,"week.repeat");
  const revised=recap(cards,[...log,row(1),row(0,0)],now)[0];
  assert.equal(revised.samples.length,3);
  assert.equal(revised.state,"week.improved");
});

test("七日窗口包含第七天，在午夜滚动排除",async()=>{
  const {recap}=await vite.ssrLoadModule("/src/features/study/week.ts");
  const cards=[{active:true,edition:"a"}];
  const log=[23,28].map(d=>({at:+new Date(2026,11,d,11)/1000,loss:3,grade:"bad",edition:"a"}));
  const at=+new Date(2026,11,30)/1000;
  assert.equal(recap(cards,log,at-1)[0].state,"week.repeat");
  assert.equal(recap(cards,log,at+1)[0].samples.length,1);
});

test("分方进度在一方取满 16 手后继续计另一方",async()=>{
  const {matchesReport,mergeProgress}=await vite.ssrLoadModule("/src/features/review/useStrength.ts");
  const r={file:"a",record_version:"v",analysis_revision:"x"};
  const e={...r,type:"strength_progress",scale:"human-profile-v5",model_key:"f".repeat(64),basis:"b",job_id:"j",
    scope:"both",seq:2,completed:38*3,total:40*3,state:"running",eta:null};
  const prior={...e,seq:1,completed:0,sides:[16,24].map((eligible,i)=>({
    color:i+1,eligible,sampled:0,extra:i?0:2,status:"pending",rating:null}))};
  assert.equal(matchesReport(prior,r),true);
  assert.equal(matchesReport({...prior,scale:"human-profile-v3"},r),false);
  assert.deepEqual(mergeProgress(prior,e,r).sides.map(s=>s.sampled),[16,22]);
});

test("本地成功储存反馈后另一页面的更新优先",async()=>{
  const {vote,suggestion}=await vite.ssrLoadModule("/src/features/desk/advice.ts");
  const prior=Object.getOwnPropertyDescriptor(globalThis,"localStorage");
  const row={mode:"ai",status:"ended",size:19,difficulty:"10k",ai_style:"rank",takeover:false};
  let state;
  try {
    Object.defineProperty(globalThis,"localStorage",{configurable:true,value:{
      getItem:()=>state,setItem:(_,v)=>state=v}});
    assert.equal(vote(row,"m","easy"),true);
    state=JSON.stringify({...JSON.parse(state),verdict:"hard"});
    assert.equal(suggestion(19,"rank",["15k","10k","5k"],"m").id,"15k");
  } finally {
    if (prior) Object.defineProperty(globalThis,"localStorage",prior);
    else delete globalThis.localStorage;
  }
});

test("个人百分位按日期排除本局和同日、同分不胜、最多二十局",async()=>{
  const {percentile}=await vite.ssrLoadModule("/src/features/growth/patterns.ts");
  const games=Array.from({length:24},(_,i)=>({record:{date:"2026-11-"+String(i+1).padStart(2,"0"),file:String(i)},loss:i%2?2:1}));
  assert.equal(percentile(games,games[4]),undefined);
  assert.equal(percentile(games,games[5]).better,0);
  const focus={...games[23],loss:1};
  const out=percentile([...games,focus],focus);
  assert.equal(out.n,20);
  assert.equal(out.percent,50);
  assert.equal(out.earlier[0].record.file,"22");
  assert.equal(out.earlier[19].record.file,"3");
  assert.equal(percentile(games.map(g=>({...g,loss:(.1+.2)/2})),{...focus,loss:.15}).better,0);
  assert.equal(percentile(games.map(g=>({...g,loss:.15000001})),{...focus,loss:.15}).percent,100);
});

test("专项诊断按本人问题手号分段，首尾阈值为一目",async()=>{
  const {diagnose}=await vite.ssrLoadModule("/src/features/growth/patterns.ts");
  const rows=Array.from({length:5},(_,i)=>{
    const record={file:"e"+i,record_version:"v",size:19,
      moves:Array.from({length:122},(_,n)=>({point:n,color:1+n%2}))};
    record.analysis={file:record.file,record_version:"v",model:"m",backend:"eigen",visits:160,pick_version:2,
      perspective:"black",fingerprint:"f",positions:Array.from({length:123},(_,n)=>({n,
        winrate_black:.5,score_lead_black:0,best:{point:300,winrate_black:.5,
          score_lead_black:i<2 && [59,65,121].includes(n)?-4:0}}))};
    return {record,side:2,windows:[.5,1.5]};
  });
  assert.deepEqual(diagnose(rows.slice(0,4)),[]);
  assert.deepEqual(diagnose(rows).filter(g=>g.key!=="closing").map(g=>g.cases[0].move.n),[60,66,122]);
  assert.equal(diagnose(rows).find(g=>g.key==="closing").cases.length,2);
  rows[0].windows=[.5,1.499];
  assert.equal(diagnose(rows).some(g=>g.key==="closing"),false);
});

test("长期棋力保留未舍入中位数，缺口、同日交界和不同模型不能合并",async()=>{
  const {summary}=await vite.ssrLoadModule("/src/features/growth/levels.ts");
  const list=Array.from({length:15},(_,i)=>({
    row:{record:{date:"2026-12-"+(31-i)}},
    calibrated:{center:8.37-i*.21,model:"h3",moves:32},
    quick:{center:4.3,model:"fast",moves:60}
  }));
  for(const n of [0,4,5,9,10,14,15]) {
    const stats=summary(list.slice(0,n),"calibrated");
    assert.equal(!!stats.five.stats,n>=5);
    assert.equal(!!stats.fifteen.stats,n===15);
    assert.equal(stats.change!==null,n>=10);
  }
  const all=summary(list,"calibrated");
  assert.ok(Math.abs(all.change-1.05)<1e-8);
  assert.ok(Math.abs(all.five.stats.median-7.95)<1e-8);
  assert.ok(Math.abs(all.fifteen.stats.low-6.165)<1e-8);
  assert.ok(Math.abs(all.fifteen.stats.high-7.635)<1e-8);
  assert.equal(summary(list,"quick").change,0);
  list[5].row.record.date=list[4].row.record.date;
  assert.equal(summary(list,"calibrated").change,null);
  list[5].row.record.date="2026-12-26";
  for(const item of list.slice(5)) item.calibrated.model="another";
  const changed=summary(list,"calibrated");
  assert.ok(changed.five.stats && changed.fifteen.mixed);
  assert.equal(changed.change,null);
  delete list[2].calibrated;
  assert.equal(summary(list,"calibrated").five.stats,null);
  assert.equal(summary(list,"quick").fifteen.stats.median,4.3);
});


test("单手和单盘英文数量、棋谱库与复盘入口文案",async()=>{
  const {lang,setLang,t}=await vite.ssrLoadModule("/src/i18n.ts");
  const saved=globalThis.document, old=lang();
  globalThis.document={documentElement:{}};
  try {
    setLang("en");
    for(const key of ["strength.too_short","recent.loss","growth.add","growth.consent",
      "growth.how","strength.inspect","strength.skip","level.source","level.change"]) {
      const label=t(key,{n:1,delta:"+1.0",side:"White",before:"2.0D",x:"0.5"});
      assert.ok(label.includes("1") && !label.includes("{"),label);
      assert.doesNotMatch(label,/\b1(?:\.0)? (?:eligible |rated |eligible selected )?(?:games|moves|ranks|passes)\b/);
    }
    for (const l of ["en","zh"]) {
      setLang(l);
      assert.ok(t("growth.empty",{title:t("recent.title")}).includes(t("recent.title")));
      assert.ok(t("level.humanInfo",{title:t("strength.title")}).includes(t("strength.title")));
    }
  } finally {
    setLang(old);
    if (saved===undefined) delete globalThis.document;
    else globalThis.document=saved;
  }
});
