"""双方棋力端到端。只在隔离实例替换模型响应，保留真实 HTTP、整谱、估算和练习。"""

import asyncio
import hashlib
import json
import threading
from unittest.mock import patch

from playwright.sync_api import expect


def strength_report(ctx, url, folder, practice_cache, capture=None):
    from ifgo import main, settings
    from ifgo.katago import Analysis, KataGoEngine
    from ifgo.sgf import SgfGame

    record = folder / "strength.sgf"
    game = SgfGame(moves=[(i % 2 + 1, i) for i in range(76)])
    game.moves[0] = (1, None)
    game.moves[10] = (1, 0)
    game.black_name = "黑方棋手 Black " * 5
    game.white_name = "白方棋手 White " * 5
    raw = game.to_sgf().encode()
    record.write_bytes(raw)
    pkg = settings.PACKAGES["cpu"]
    engine = KataGoEngine(pkg.exe, pkg.model, pkg.backend)
    engine.ready = True
    engine.fingerprint = "c" * 64
    weights = folder.parent / "test-human.bin"
    weights.write_bytes(b"human")
    engine.human_model = weights
    engine.human_fingerprint = hashlib.sha256(weights.read_bytes()).hexdigest()
    points = {22: -10, 44: -6, 35: 8}
    picks = {i: {"point": 180, "winrate_black": 0.5, "score_lead_black": points.get(i,0)}
             for i in range(1,77)}
    cache = practice_cache(record,76,picks,size=19,model=pkg.model.name)
    data = json.loads(cache.read_bytes())
    data.update(fingerprint=engine.fingerprint,record_size=len(raw),
                record_mtime_ns=record.stat().st_mtime_ns)
    stored = json.dumps(data).encode()
    cache.write_bytes(stored)
    calls = []
    gate = threading.Event()
    hint_steps = [threading.Event(), threading.Event()]
    preferred = {1: None, 2: ("rank_9d",)}

    async def answer(moves, **kwargs):
        if update := kwargs.get("on_update"):
            # 由浏览器分别在待估算和估算中放行推荐，走真实的逐行推送和复盘重绘。
            for visits, step in zip((101, 202), hint_steps, strict=True):
                update(Analysis(kwargs["to_move"], .5, 0, [0.] * 361, visits=visits))
                while not step.is_set():
                    await asyncio.sleep(.01)
            return Analysis(kwargs["to_move"], .5, 0, [0.] * 361, visits=303)
        calls.append((len(moves), kwargs["human_profile"]))
        while not gate.is_set():
            await asyncio.sleep(.01)
        policy = [0.] * 362
        side = kwargs["to_move"]
        point = game.moves[len(moves)][1]
        if preferred[side] is None:
            # 前后两半给出相反信号，区间触及两端，中心落在 1K 与 1D 之间。
            target, mass = ("rank_5k", .9) if len(moves)<42 else ("rank_3d", .6)
            policy[point] = mass if kwargs["human_profile"] == target else .1
        else:
            policy[point] = .2 if kwargs["human_profile"] in preferred[side] else .1
        policy[361] = 1 - policy[point]
        return Analysis(side,.5,0,[0.]*361,human_policy=policy)

    with patch.object(main.state.engine,"engine",engine), patch.object(engine,"analyze",answer):
        ctx.request.get(url + "/api/records?meta=true&refresh=true")
        page = ctx.new_page()
        page.set_default_timeout(7000)
        page.set_viewport_size({"width":1366,"height":768})
        writes = []
        reads = []
        page.on("request", lambda req: reads.append(req.url)
                if "/api/review/strength?" in req.url and req.method == "GET" else None)
        page.on("request", lambda req: writes.append(req.post_data_json["action"])
                if req.url.endswith("/api/review/strength") and req.method=="POST" else None)
        page.goto(url,wait_until="networkidle")
        page.click("#card-records")
        page.click('[data-f="strength.sgf"]')
        expect(page.locator("#rv-analysis-status")).to_contain_text("整盘分析完成")
        page.click("#rv-end")
        page.click('#rv-keys [data-side="1"]')
        page.click("#rv-hint")
        hint = page.locator("#rv-hint-text")
        expect(hint).to_contain_text("101 /")
        entry = page.locator("#rv-strength")
        report = page.locator("#strength-report")
        board = page.locator("#rv-canvas")
        before = board.bounding_box()
        entry.press("Enter")
        expect(page.locator("#strength-title")).to_be_focused()
        black = report.locator('[data-color="1"]')
        white = report.locator('[data-color="2"]')
        expect(black).to_have_attribute("aria-pressed","true")
        action = page.locator("#strength-action")
        expect(action).to_have_text("估算双方棋力")
        expect(report).to_contain_text("37 / 38")
        expect(report.locator(".strength-hits")).to_have_text(["(0 / 37)", "(0 / 38)"])
        assert not calls and not writes
        # 第 60 手和第 61 手分属两段。尾段无题时仍可换色、返回全局。
        report.locator('[data-period="2"]').click()
        expect(report).to_contain_text("8 / 8")
        expect(report.locator(".strength-empty")).to_be_visible()
        expect(report.locator(".strength-links")).to_have_count(0)
        report.locator('[data-period="1"]').click()
        expect(report).to_contain_text("29 / 30")
        expect(page.locator("#strength-retry-1")).to_contain_text("35")
        report.locator('[data-period="0"]').click()
        expect(page.locator("#rv-label")).to_contain_text("76")
        assert not calls and not writes
        for key in ["Tab"]*12 + ["Shift+Tab"]*12:
            page.keyboard.press(key)
            assert report.evaluate("d => d.contains(document.activeElement)")
        before_hint = len(reads)
        action.focus()
        hint_steps[0].set()
        expect(hint).to_contain_text("202 /")
        expect(action).to_be_focused()
        assert before_hint >= 1 and len(reads) == before_hint and not writes
        page.keyboard.press("Enter")
        expect(action).to_contain_text("取消估算")
        action.focus()
        expect(report.locator("progress")).to_have_attribute("max","192")
        hint_steps[1].set()
        expect(hint).to_contain_text("303")
        expect(action).to_be_focused()
        expect(report.locator("progress")).to_be_visible()
        assert writes == ["start"]
        page.keyboard.press("Escape")
        expect(entry).to_be_focused()
        assert before == board.bounding_box()
        page.click("#rv-hint")
        expect(entry).to_contain_text("%")
        peer = ctx.new_page()
        peer.set_default_timeout(7000)
        peer.goto(url, wait_until="networkidle")
        peer.click("#card-records")
        peer.click('[data-f="strength.sgf"]')
        expect(peer.locator("#rv-analysis-status")).to_contain_text("整盘分析完成")
        peer.click("#rv-strength")
        expect(peer.locator("#strength-action")).to_contain_text("取消估算")
        assert len(calls)==1
        entry.click()
        expect(action).to_contain_text("取消估算")
        action.click()
        expect(page.locator("#strength-keep")).to_be_focused()
        page.keyboard.press("Escape")
        expect(action).to_be_focused()
        assert writes == ["start"]
        action.click()
        page.click("#strength-confirm")
        expect(report).to_contain_text("估算已取消")
        expect(peer.locator("#strength-report")).to_contain_text("估算已取消")
        peer.close()
        gate.set()
        action.click()
        expect(report).to_contain_text("1.0K +0.7",timeout=12000)
        expect(report).to_contain_text("4.2D")
        expect(report.locator("[data-player='1']")).to_contain_text("5.0K – 9.0D")
        expect(report).to_contain_text("本局人类棋风参考")
        feedback = report.locator(".strength-feedback")
        expect(feedback).to_have_text("估算完成")
        expect(report).not_to_contain_text("K10")
        assert writes==["start","cancel","start"],writes
        if capture:
            page.screenshot(path=str(capture / "report.png"))
        expect(report.locator(".strength-scale span")).to_have_count(14)
        expect(report.locator(".strength-board canvas")).to_be_visible()
        report.locator("#strength-phases").click()
        expect(report).to_contain_text("中盘")
        report.locator('[data-period="2"]').click()
        expect(report.locator('[data-quality="near"]')).to_contain_text("100.0%")
        expect(report.locator('[data-quality="adjusted"]')).to_contain_text("仅按局势")
        expect(report.locator(".strength-moves summary")).to_have_count(1)
        report.locator(".strength-moves summary").click()
        report.locator(".strength-steps [data-move]").first.click()
        expect(page.locator("#rv-label")).to_contain_text("61")
        entry.click()
        white.click()
        page.locator("#strength-retry-2").press("Enter")
        expect(page.locator("#practice-title")).to_contain_text("22")
        expect(page.locator("#practice-reveal")).to_be_visible()
        expect(page.locator(".practice-impact")).to_have_count(0)
        assert page.locator("#practice-canvas").bounding_box() == before
        page.click("#practice-reveal")
        expect(page.locator(".compare-list")).to_contain_text("K10")
        page.click("#study-collect")
        expect(page.locator("#study-schedule")).to_be_visible()
        page.click("#practice-next")
        expect(page.locator("#practice-title")).to_contain_text("44")
        page.keyboard.press("Escape")
        expect(page.locator("#rv-label")).to_contain_text("44")
        expect(page.locator('#rv-keys [data-side="1"]')).to_have_attribute("aria-pressed","true")
        entry.click()
        page.click("#strength-view-1")
        expect(page.locator("#rv-label")).to_contain_text("35")
        for locale in ("zh","en"):
            if locale=="en":
                page.click("#nav-lang")
            for width,height in ((1366,768),(1093,614),(390,844),(320,700)):
                page.set_viewport_size({"width":width,"height":height})
                button = entry if width>=1031 else page.locator("#rv-strength-mobile")
                button.click()
                expect(report).to_contain_text("1.0K +0.7")
                expect(report).to_contain_text("触及标尺下界和上界" if locale=="zh" else "At both scale limits")
                expect(report).to_contain_text("本局人类棋风参考" if locale=="zh" else "Human style estimate for this game")
                expect(feedback).to_have_text("估算完成" if locale == "zh" else "Estimate complete")
                assert report.locator(".strength-player span").evaluate_all(
                    "names => names.every(n => getComputedStyle(n).whiteSpace === 'nowrap')"
                )
                if capture:
                    page.screenshot(path=str(capture / f"report-{locale}-{width}.png"))
                report.locator(".strength-bottom summary").click()
                assert report.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                expect(page.locator("#strength-close")).to_be_in_viewport()
                page.keyboard.press("Escape")
                expect(button).to_be_focused()
        page.click("#nav-lang")
        page.set_viewport_size({"width":1366,"height":768})
        page.emulate_media(forced_colors="active")
        entry.click()
        expect(report).to_contain_text("1.0K +0.7")
        data["positions"][21]["best"]["score_lead_black"] = -1
        cache.write_bytes(json.dumps(data).encode())
        white.click()
        page.click("#strength-view-2")
        expect(report).to_contain_text("分析已更新")
        expect(page.locator("#rv-label")).to_contain_text("35")
        page.keyboard.press("Escape")
        entry.click()
        expect(action).to_have_text("估算双方棋力")
        white.click()
        expect(page.locator("#strength-retry-2")).to_contain_text("44")
        # 两个校准中心的区间部分重合，重开只读复用。
        preferred[1] = ("rank_5k", "rank_9d")
        preferred[2] = ("rank_5k", "rank_3d")
        # 一方完成后关闭面板，入口自行更新。另一方取消和重试不能覆盖已完成的一方。
        gate.clear()
        count = len(calls)
        page.click("#strength-only-1")
        expect(report.locator("progress")).to_have_attribute("max","96")
        page.keyboard.press("Escape")
        expect(entry).to_contain_text("%")
        gate.set()
        expect(entry).to_contain_text("已完成",timeout=12000)
        assert len(calls)-count == 96
        entry.click()
        expect(action).to_have_text("估算白方棋力")
        expect(report.locator(".strength-sides strong")).to_have_text(["约 3.4K","待估算"])
        gate.clear()
        action.click()
        expect(report.locator("progress")).to_have_attribute("max","96")
        action.click()
        page.click("#strength-confirm")
        expect(report).to_contain_text("估算已取消")
        expect(report.locator(".strength-sides strong").first).to_have_text("约 3.4K")
        count = len(calls)
        gate.set()
        action.click()
        expect(feedback).to_have_text("估算完成", timeout=12000)
        assert len(calls)-count == 96
        titles = report.locator(".strength-sides strong")
        expect(titles).to_have_text(["约 3.4K", "约 2.8D"])
        expect(report.locator('[data-player="1"]')).to_contain_text("取样 32 手")
        expect(report.locator('[data-player="1"]')).to_contain_text("范围较宽")
        report.locator(".strength-bottom summary").click()
        expect(report).to_contain_text("256 种组合")
        page.keyboard.press("Escape")
        page.click("#nav-lang")
        entry.click()
        expect(titles).to_have_text(["About 3.4K", "About 2.8D"])
        expect(feedback).to_have_text("Estimate complete")
        expect(report).to_contain_text("Wide range")
        page.set_viewport_size({"width":320,"height":700})
        assert report.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        page.set_viewport_size({"width":1366,"height":768})
        page.keyboard.press("Escape")
        page.click("#nav-lang")
        entry.click()
        expect(titles.first).to_have_text("约 3.4K")
        # 新版估值上，黑方各档完全相同，白方仍有上界结果。
        data["positions"][21]["best"]["score_lead_black"] = -2
        cache.write_bytes(json.dumps(data).encode())
        white.click()
        page.click("#strength-view-2")
        page.click("#strength-reread")
        preferred[1] = ()
        preferred[2] = ("rank_3d", "rank_9d")
        action.click()
        expect(titles).to_have_text(["区分度不足", "约 9.0D"], timeout=12000)
        expect(feedback).to_have_text("估算完成")
        expect(report.locator('[data-player="2"]')).to_contain_text("上界")
        expect(report.locator('[data-player="1"]')).to_contain_text("取样 32 手")
        cache.write_bytes(stored)
        white.click()
        page.click("#strength-view-2")
        expect(page.locator("#strength-reread")).to_be_visible()
        engine.human_model = None
        page.click("#strength-reread")
        white.click()
        expect(page.locator("#strength-retry-2")).to_contain_text("22")
        expect(page.locator("#strength-engine")).to_be_visible()
        page.click("#strength-engine")
        expect(page.locator("#engine-options")).to_be_visible()
        assert writes==["start","cancel","start","start","start","cancel","start","start"]
        assert record.read_bytes()==raw
        assert cache.read_bytes()==stored
        page.close()
        clock_in_report(ctx,url)
    print("通过：实时推荐更新不重置棋力报告、按需评估、双语宽窄窗、取消复用、原谱定位、盲练与换版保护")


def clock_in_report(ctx, url):
    view = ctx.request.get(url + "/api/state").json()
    game = view["game"]
    assert game and not game["takeover"]
    game.update(to_play=2,status="playing")
    game["clocks"]["2"].update(unlimited=False,display=85,in_byo=False)
    page = ctx.new_page()
    sockets = []
    posts = []
    page.set_default_timeout(7000)
    page.route_web_socket("**/ws",lambda ws:sockets.append(ws))
    page.route("**/api/state",lambda route:route.fulfill(json=view))
    page.route("**/api/review/analyze",lambda route:route.fulfill(json={
        "kind":"job","job":{"file":"strength.sgf","record_version":version,
        "job_id":"controlled","seq":1,"status":"done","total":77,"progress":77}}))
    version = ctx.request.get(url+"/api/records/strength.sgf").json()["record_version"]
    page.goto(url,wait_until="networkidle")

    def state():
        view["state_seq"]+=1
        sockets[-1].send(json.dumps({"type":"state","game":game,"session":view["session"],
            "instance_id":view["instance_id"],"state_seq":view["state_seq"]}))

    state()
    page.click("#card-records")
    page.click('[data-f="strength.sgf"]')
    page.click("#rv-strength")
    clock = page.locator("#strength-report .study-clock")
    expect(clock).to_contain_text("白 01:25")
    game["clocks"]["2"].update(display=9,in_byo=True,byo_periods=2)
    state()
    expect(clock).to_contain_text("读秒 9 秒 × 2")
    page.set_viewport_size({"width":320,"height":700})
    page.locator("#strength-report").evaluate("e=>e.scrollTop=e.scrollHeight")
    expect(clock).to_be_in_viewport(ratio=1)
    sockets[0].close()
    expect(clock).to_contain_text("正在核对棋钟")
    titles = page.locator("#strength-report .strength-sides strong")
    expect(titles).to_have_text(["正在核对…"] * 2)
    expect(clock.get_by_role("button")).to_have_count(0)
    for _ in range(125):
        if len(sockets)>1:
            break
        page.wait_for_timeout(40)
    assert len(sockets)==2
    state()
    expect(clock).to_contain_text("读秒 9 秒 × 2")
    page.on("request",lambda req:posts.append(req.url) if req.method=="POST" else None)
    clock.get_by_role("button").press("Enter")
    expect(page.locator("#screen-play.active")).to_be_visible()
    assert not [p for p in posts if "/game/" in p or "/strength" in p]
    # 无正式棋的页面断线时仅核对棋力，不显示无关的棋钟。
    page.set_viewport_size({"width":1366,"height":768})
    game = view["game"] = None
    state()
    page.click("#nav-review")
    page.click("#rv-strength")
    expect(clock).to_have_count(0)
    expect(titles).to_have_count(2)
    sockets[-1].close()
    expect(titles).to_have_text(["正在核对…"] * 2)
    expect(clock).to_have_count(0)
    page.close()
