"""P0 练习与复练。调用方提供临时服务、测试棋局和题库。"""

import asyncio
import copy
import json
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect


def study_clock(ctx, url):
    view = ctx.request.get(url + "/api/state").json()
    game = view["game"]
    assert game["size"] == 9 and not game["takeover"]
    page = ctx.new_page()
    sockets, posts = [], []
    page.route_web_socket("**/ws", lambda ws: sockets.append(ws))
    page.route("**/api/state", lambda route: route.fulfill(json=view))
    page.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)
    page.goto(url, wait_until="networkidle")
    page.set_default_timeout(6000)

    def send(current):
        view["state_seq"] += 1
        sockets[-1].send(json.dumps({
            "type": "state", "game": current, "session": view["session"],
            "instance_id": view["instance_id"], "state_seq": view["state_seq"],
        }))

    game.update(mode="ai", ai_color=2, human_color=1, ai_thinking=True, to_play=2)
    game["clocks"]["2"].update(unlimited=False, display=92, in_byo=False)
    send(game)
    page.click("#card-study")
    clock = page.locator(".study-clock")
    button = page.locator("#study-back-game")
    expect(clock).to_contain_text("白 01:32")
    page.click("#study-all")
    page.click(".study-start")
    for button_id in ("#study-pass", "#study-reveal"):
        assert page.locator(button_id).bounding_box()["height"] >= 40
    game.update(ai_thinking=False, to_play=1)
    game["clocks"]["1"].update(unlimited=False, display=8, in_byo=True, byo_periods=2)
    send(game)
    expect(clock).to_contain_text("黑 读秒 8 秒 × 2")
    expect(page.locator("#study-board")).to_be_focused()
    page.click("#study-list")
    page.click(".study-history")
    page.set_viewport_size({"width": 320, "height": 700})
    page.locator(".study-scroll").evaluate("el => el.scrollTop = el.scrollHeight")
    expect(button).to_be_in_viewport(ratio=1)
    assert button.bounding_box()["height"] >= 44
    expect(clock).to_be_in_viewport(ratio=1)
    sockets[0].close()
    expect(clock).to_contain_text("正在核对棋钟")
    expect(button).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#formal .resume-time")).to_have_text("正在核对棋钟…")
    page.click("#card-study")
    expect(clock).to_contain_text("正在核对棋钟")
    deadline = time.monotonic() + 5
    while len(sockets) < 2 and time.monotonic() < deadline:
        page.wait_for_timeout(40)
    assert len(sockets) == 2
    expect(clock).to_contain_text("正在核对棋钟")
    game["clocks"]["1"]["display"] = 6
    send(game)
    expect(clock).to_contain_text("读秒 6 秒 × 2")
    expect(page.locator("#formal .resume-time")).to_contain_text("黑 6 读秒 ×2")
    view["session"]["paused"] = {
        **{k: game[k] for k in ("id", "mode", "names", "size", "to_play", "status")},
        "move_count": len(game["moves"]), "saved_at": "2026-12-27T09:00:00Z",
    }
    send(None)
    expect(clock).to_contain_text("已暂离")
    expect(button).to_have_count(0)
    view["session"]["paused"] = None
    game["clocks"]["1"]["unlimited"] = True
    send(game)
    expect(clock).to_contain_text("不限时")
    game.update(takeover=True)
    send(game)
    expect(clock).to_have_count(0)
    game.update(takeover=False, status="ended")
    send(game)
    expect(clock).to_contain_text("已结束")
    expect(button).to_have_count(0)
    game.update(status="scoring")
    send(game)
    expect(clock).to_contain_text("已停表")
    button.press("Enter")
    expect(page.locator("#dlg-continue")).to_be_visible()
    expect(page.locator("#screen-play.active")).to_be_visible()
    assert not posts, posts
    page.close()
    print("通过：复练期间 AI 轮转、读秒、窄窗滚动、断线、暂离、试下和返回点目无写请求")


def move_feedback(ctx, url, folder, practice_cache):
    # 固定白 48 的产品样例。复练的历史首行特意放另一页的选择。
    record = folder / "feedback.sgf"
    record.write_bytes((Path(__file__).parent / "fixtures/sample.sgf").read_bytes())
    best = {"point": 34, "winrate_black": .927, "score_lead_black": 10}
    cache = practice_cache(record, 60, {48: best}, rates={47: .944, 48: .974}, size=19)
    data = json.loads(cache.read_bytes())
    data["positions"][48]["score_lead_black"] = 16.5
    data["fingerprint"] = "a" * 64
    cache.write_text(json.dumps(data))
    ctx.request.get(url + "/api/records?refresh=true&meta=true")
    page = ctx.new_page()
    page.set_default_timeout(6000)
    page.route("**/api/review/analyze", lambda r: r.fulfill(json={"kind":"idle", "status":"paused"}))
    page.goto(url, wait_until="networkidle")
    page.click("#card-records")
    page.click('[data-f="feedback.sgf"]')
    page.click('.key-list [data-n="48"]')
    board = page.locator("#practice-canvas")
    box = board.bounding_box()
    impact = page.locator(".practice-impact")
    expect(impact).to_have_count(0)
    mine = {"score_lead_black": 13.9, "winrate_black": .967}

    def grade(route):
        point = route.request.post_data_json["point"]
        route.fulfill(json={"move": {"color": 2, "point": point, "captured": []},
                            "estimate": mine if point == 180 else best_good})

    best_good = {"score_lead_black":10.1, "winrate_black":.928}
    page.route("**/api/review/practice", grade, times=2)
    board.click()
    for value in ("K10", "Q18", "3.9"):
        expect(impact).to_contain_text(value)
    expect(impact.locator("strong")).not_to_contain_text("6.5")
    expect(page.locator(".impact-played")).to_contain_text("S12")
    expect(page.locator(".compare-list")).to_contain_text("S12")
    expect(page.locator(".compare-list")).to_contain_text("6.5")
    expect(page.locator(".compare-list .key-delta").first).to_contain_text("−2.3")
    assert board.bounding_box() == box
    page.set_viewport_size({"width":390, "height":844})
    expect(impact).to_be_in_viewport(ratio=1)
    page.click("#practice-reset")
    page.click("#practice-pass")
    expect(impact).to_contain_text("也是好选择")
    expect(impact).to_contain_text("停一手")
    page.click("#practice-reset")
    page.click("#practice-pass")
    reason = page.locator("#practice-unscored")
    expect(reason).to_contain_text("请返回原谱重新选题")
    expect(reason).to_be_in_viewport(ratio=1)
    page.click("#practice-pair")
    expect(page.locator("#pair-close")).to_be_visible()
    page.keyboard.press("Escape")
    expect(reason).to_be_in_viewport(ratio=1)
    page.set_viewport_size({"width": 1093, "height": 614})
    expect(reason).to_be_in_viewport(ratio=1)
    page.set_viewport_size({"width": 390, "height": 844})
    page.click("#practice-reset")
    expect(reason).to_have_count(0)
    page.locator("#practice-reveal").press("Enter")
    expect(page.locator("#practice-title")).to_be_focused()
    expect(impact).to_contain_text("S12")
    expect(page.locator(".compare-list")).not_to_contain_text("我的选择")
    page.route("**/api/study/exercises", lambda route: route.abort(), times=1)
    page.click("#study-collect")
    expect(page.locator("#practice-body [role=alert]")).to_be_visible()
    expect(page.locator("#study-schedule")).to_have_count(0)
    with page.expect_response("**/api/study/exercises") as saved:
        page.click("#study-collect")
    card = saved.value.json()
    assert card["n"] == 48
    assert card["due"] == card["created"] + 86400
    assert page.locator("#study-collect").bounding_box()["height"] >= 44
    expect(page.locator("#study-schedule")).to_contain_text(
        datetime.fromtimestamp(card["due"]).strftime("%H:%M:%S")
    )
    page.click("#practice-reset")
    page.click("#practice-reveal")
    with page.expect_response("**/api/study/exercises") as repeated:
        page.click("#study-collect")
    assert repeated.value.json() == card
    page.click("#practice-back")
    page.click("#rv-back")
    page.click("#card-study")
    page.click("#study-all")
    row = page.locator(".study-row").filter(has_text="第 48 手")
    row.locator(".study-start").click()
    history = ctx.request.get(url+"/api/study/history?edition="+card["edition"]).json()

    def attempt(route):
        req = route.request.post_data_json
        assert req["point"] == 180
        own = dict(req, at=card["created"], status="scored", grade="doubtful", loss=3.9, estimate=mine)
        other = dict(req, at=card["created"], request_id="b"*32, point=0, status="unscored")
        route.fulfill(json={**history, "history":[other, own]})

    page.route("**/api/study/attempts", attempt, times=1)
    page.locator("#study-board").press("Enter")
    expect(impact).to_contain_text("K10")
    expect(impact).to_contain_text("3.9")
    expect(impact).to_be_in_viewport(ratio=1)
    expect(page.locator("#study-again")).to_be_in_viewport(ratio=1)
    expect(page.locator(".study-attempt").first).to_contain_text("A19")
    page.route("**/api/study/retry", lambda r:r.abort(), times=1)
    page.locator(".study-attempt button").click()
    expect(page.locator(".study-error")).to_be_visible()
    expect(impact).not_to_contain_text("K10")
    page.click("#study-again")
    expect(impact).to_have_count(0)
    page.click("#study-reveal")
    expect(page.locator(".compare-list")).not_to_contain_text("我的选择")
    page.close()
    english = ctx.browser.new_context(locale="en-US", viewport={"width":390,"height":844})
    try:
        page = english.new_page()
        page.set_default_timeout(6000)
        page.route("**/api/review/analyze", lambda r: r.fulfill(json={"kind":"idle","status":"paused"}))
        page.goto(url, wait_until="networkidle")
        page.click("#card-records")
        page.click('[data-f="feedback.sgf"]')
        page.click('[data-tab="keys"]')
        page.click('.key-list [data-n="48"]')
        page.click("#practice-pass")
        expect(page.locator("#practice-unscored")).to_be_in_viewport(ratio=1)
        page.click("#study-collect")
        expect(page.locator("#study-collect")).to_contain_text("Home → Practice library")
        expect(page.locator("#study-schedule")).to_contain_text("Due")
        assert page.locator(".practice-dialog").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    finally:
        english.close()
    print("通过：白 48 实战与重下损目、胜率变化、好手、直接揭晓、跨页作答和补评失败")


def delayed_archive(a, peer, url):
    # 先在服务端归档，延迟甲收到的写响应。乙移回题库并让甲先读回新版本。
    held, writes = [], []

    def delay(route):
        held.append((route, route.fetch()))

    a.route("**/api/study/manage", delay, times=1)
    a.on("request", lambda req: writes.append(req.url) if req.method == "POST" else None)
    a.locator(".study-row").get_by_role("button", name="归档", exact=True).click()
    expect(a.locator(".study-start")).to_be_disabled()
    peer.goto(url, wait_until="networkidle")
    peer.click("#card-study")
    peer.get_by_role("button", name="已归档", exact=True).click()
    expect(peer.locator(".study-row")).to_have_count(1)
    assert len(held) == 1
    route, response = held[0]
    archived = next(c for c in response.json()["cards"] if c["archived"])
    with a.expect_response("**/api/study/cards") as restored:
        peer.get_by_role("button", name="移回题库").click()
    current = next(c for c in restored.value.json()["cards"] if c["edition"] == archived["edition"])
    assert not current["archived"] and current["revision"] > archived["revision"]
    with a.expect_response("**/api/study/cards"):
        route.fulfill(response=response)
    expect(a.locator(".study-start")).to_be_enabled()
    peer.click("#study-due")
    for page in (a, peer):
        expect(page.locator("#study-due")).to_contain_text("1")
        expect(page.locator(".study-start")).to_have_count(1)
    assert writes == [url + "/api/study/manage"]
    peer.close()


def study_schedule(ctx, url):
    from ifgo.study import store

    p = ctx.new_page()
    p.set_default_timeout(6000)
    p.goto(url, wait_until="networkidle")
    p.route("**/api/study/cards", lambda r: r.abort(), times=1)
    p.click("#card-study")
    expect(p.locator("#study-refresh")).to_be_visible()
    expect(p.locator(".study-empty, #study-due")).to_have_count(0)
    p.route("**/api/study/cards", lambda r: r.fulfill(json={"cards": [], "now": 1}), times=1)
    p.click("#study-refresh")
    p.click("#study-review")
    expect(p.locator("#lib-home")).to_be_visible()
    p.close()

    cards = ctx.request.get(url + "/api/study/cards").json()["cards"]
    due = min(c["due"] for c in cards)
    assert sum(c["due"] <= due for c in cards) == 1
    utc = datetime.fromtimestamp(due, UTC)
    first = ctx.browser.new_context(locale="zh-CN", timezone_id="Asia/Shanghai")
    other = ctx.browser.new_context(locale="en-US", timezone_id="UTC", viewport={"width":390,"height":844})
    try:
        # 只控制独立实例的题库服务时间，不改变系统或后台棋钟。
        with patch.object(store, "now", return_value=due-43200) as clock:
            a, b = first.new_page(), other.new_page()
            for page in (a, b):
                page.set_default_timeout(6000)
                page.goto(url, wait_until="networkidle")
                page.click("#card-study")
                expect(page.locator("#study-early")).to_be_visible()
            expect(a.locator(".study-empty")).to_contain_text("暂无到期题")
            expect(a.locator(".study-empty")).to_contain_text((utc+timedelta(hours=8)).strftime("%H:%M:%S"))
            expect(b.locator(".study-empty")).to_contain_text(utc.strftime("%H:%M:%S"))
            b.click("#study-early")
            expect(b.locator(".study-early-note")).to_contain_text("may change")
            b.close()
            clock.return_value = due - 1
            a.click("#dlg-close")
            a.click("#card-study")
            expect(a.locator("#study-due")).to_contain_text("0")
            expect(a.locator(".study-empty")).not_to_contain_text("已练完")
            clock.return_value = due
            expect(a.locator("#study-due")).to_contain_text("1")
            delayed_archive(a, first.new_page(), url)
            a.click(".study-start")
            # 白 48 实战 S12，直接使用已冻结的估值。
            board = a.locator("#study-board")
            width = board.bounding_box()["width"]
            board.click(position={"x":width*.895, "y":width*.4})
            expect(a.locator(".practice-impact")).to_contain_text("6.5")
            a.click("#study-list")
            expect(a.locator(".study-empty")).to_contain_text("本轮已练完")
            a.click("#dlg-close")
            a.click("#card-study")
            expect(a.locator(".study-empty")).to_contain_text("暂无到期题")
            # 同源页面归档后，仅重读目录，不发送任何练习或对局命令。
            peer = first.new_page()
            peer.goto(url,wait_until="networkidle")
            peer.click("#card-study")
            peer.click("#study-all")
            for count in range(len(cards),0,-1):
                peer.locator(".study-row").first.get_by_role("button", name="归档", exact=True).click()
                expect(peer.locator(".study-row")).to_have_count(count-1)
            expect(a.locator("#study-show-archived")).to_be_visible()
            a.click("#study-show-archived")
            expect(a.locator(".study-row")).to_have_count(len(cards))
            a.locator(".study-row").first.get_by_role("button", name="移回题库").click()
            expect(peer.locator(".study-row")).to_have_count(1)
    finally:
        first.close()
        other.close()
    print("通过：读取失败重试、空库、两个时区、到期秒、归档反序回包、真实完成与两页归档恢复")


def score_after_due(ctx, url):
    """提前作答跨秒返回或日后补评都可更新排期，但不能冒充到期后的新作答。"""
    from ifgo.study import service, store

    active = [c for c in ctx.request.get(url + "/api/study/cards").json()["cards"]
              if c["active"] and not c["archived"]]
    assert len(active) == 1
    due = active[0]["due"]
    p = ctx.new_page()
    p.set_default_timeout(6000)
    p.goto(url, wait_until="networkidle")
    started, release = threading.Event(), threading.Event()

    async def delayed(item, snap):
        started.set()
        assert await asyncio.to_thread(release.wait, 10)
        return snap.after

    def check_early(at, advanced_at):
        expect(p.locator("#study-again")).to_be_enabled()
        history = ctx.request.get(url + "/api/study/history?edition=" + active[0]["edition"]).json()
        attempt = history["history"][0]
        assert attempt["at"] == at and attempt["advanced_at"] == advanced_at and attempt["advanced"]
        p.click("#study-list")
        p.click("#study-due")
        expect(p.locator(".study-empty")).to_contain_text("暂无到期题")
        expect(p.locator(".study-empty")).not_to_contain_text("已练完")
        p.click("#dlg-close")
        return history["card"]["due"]

    try:
        with patch.object(store, "now", return_value=due-1) as clock:
            with patch.object(service, "estimate_move", delayed):
                p.click("#card-study")
                p.click("#study-early")
                p.click(".study-start")
                p.click("#study-pass")
                assert started.wait(5)
                clock.return_value = due
                # 等待目录确认到期才放行真实写库的第二阶段。
                expect(p.locator(".study-aside")).not_to_contain_text("提前练习")
                release.set()
                due = check_early(due-1, due)
            clock.return_value = due-43200
            with patch.object(service, "estimate_move", return_value=None):
                p.click("#card-study")
                p.click("#study-early")
                p.click(".study-start")
                p.click("#study-pass")
                expect(p.locator("#study-retry")).to_be_visible()
                p.click("#dlg-close")
            clock.return_value = due
            p.click("#card-study")
            p.click(".study-history")
            with patch.object(service, "estimate_move", delayed):
                p.locator(".study-attempt").first.get_by_role("button", name="补评").click()
                expect(p.locator(".practice-impact")).to_contain_text("我的选择")
                check_early(due-43200, due)
    finally:
        release.set()
        p.close()
    print("通过：提前作答跨秒评分和到期后补评旧记录不计本轮完成")


def collection_updates(ctx, url):
    """收藏成功回包落后于另一页的归档。保持同一道题，核对恢复及提前评分后的新排期。"""
    from ifgo.study import store

    def current():
        cards = ctx.request.get(url + "/api/study/cards").json()["cards"]
        return next(c for c in cards if c["n"] == 48 and c["active"])

    peer = ctx.new_page()
    peer.set_default_timeout(6000)
    peer.goto(url, wait_until="networkidle")
    peer.click("#card-study")
    row = peer.locator(".study-row").filter(has_text="第 48 手")
    if current()["archived"]:
        peer.get_by_role("button", name="已归档", exact=True).click()
        row.get_by_role("button", name="移回题库").click()
        expect(row.locator(".study-start")).to_be_enabled()
    else:
        peer.click("#study-all")
    before = current()
    page = ctx.new_page()
    page.set_default_timeout(6000)
    page.route("**/api/review/analyze", lambda r: r.fulfill(json={"kind":"idle","status":"paused"}))
    page.goto(url, wait_until="networkidle")
    page.click("#card-records")
    page.click('[data-f="feedback.sgf"]')
    page.click('.key-list [data-n="48"]')
    page.click("#practice-reveal")
    held, writes = [], []

    def delay(route):
        held.append((route, route.fetch()))

    page.route("**/api/study/exercises", delay, times=1)
    page.on("request", lambda req: writes.append(req.url) if req.method == "POST" and "/api/study/" in req.url else None)
    schedule = page.locator("#study-schedule")
    with patch.object(store, "now", return_value=before["due"] - 600):
        page.click("#study-collect")
        expect(page.locator("#study-collect")).to_be_disabled()
        # 按钮先于服务响应禁用。先确认已取到尚未归档的回包，再让另一页归档。
        deadline = time.monotonic() + 6
        while not held and time.monotonic() < deadline:
            page.wait_for_timeout(10)
        assert held and not held[0][1].json()["archived"]
        row.get_by_role("button", name="归档", exact=True).click()
        expect(row).to_have_count(0)
        route, response = held[0]
        assert not response.json()["archived"] and current()["archived"]
        route.fulfill(response=response)
        expect(schedule).to_contain_text("已归档")
        peer.get_by_role("button", name="已归档", exact=True).click()
        row.get_by_role("button", name="移回题库").click()
        expect(schedule).to_contain_text(datetime.fromtimestamp(before["due"]).strftime("%H:%M:%S"))
        row.locator(".study-start").click()
        board = peer.locator("#study-board")
        width = board.bounding_box()["width"]
        board.click(position={"x":width*.797,"y":width*.104})
        expect(peer.locator(".practice-impact")).to_contain_text("命中一选")
        after = current()
        assert after["due"] != before["due"]
        expect(schedule).to_contain_text(datetime.fromtimestamp(after["due"]).strftime("%H:%M:%S"))
        page.route("**/api/study/cards", lambda r:r.abort(), times=1)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator("#study-reload-schedule")).to_be_visible()
        expect(schedule).to_have_count(0)
        page.click("#study-reload-schedule")
        expect(schedule).to_contain_text(datetime.fromtimestamp(after["due"]).strftime("%H:%M:%S"))
        expect(page.locator("#practice-title")).to_contain_text("第 48 手")
        assert writes == [url + "/api/study/exercises"]
        removed_exercise(ctx, url, peer)
        expect(schedule).to_have_count(0)
        expect(page.locator("#study-collect")).to_be_enabled()
    page.close()
    peer.close()
    print("通过：收藏确认拒绝迟到的排期并跟踪跨页归档、恢复、提前评分和只读重试")


def removed_exercise(ctx, url, answer):
    # 同一题的未揭晓页、已作答页和历史页都不能用陈旧题卡重新开启写操作。
    answer.click("#study-again")
    answer.click("#study-pass")
    expect(answer.locator("#study-retry")).to_be_visible()
    question, history, manager = (ctx.new_page() for _ in range(3))
    for p in (question, history, manager):
        p.set_default_timeout(6000)
        p.goto(url, wait_until="networkidle")
        p.click("#card-study")
        p.click("#study-all")
    question.click(".study-start")
    history.click(".study-history")
    expect(history.locator(".study-attempt button").first).to_be_visible()
    viewers = (question, answer, history)
    writes = []
    for p in viewers:
        p.on("request", lambda req: writes.append(req.url) if req.method == "POST" else None)
    row = manager.locator(".study-row").filter(has_text="第 48 手")
    row.get_by_role("button", name="归档", exact=True).click()
    for p in viewers:
        expect(p.locator(".study-readonly")).to_contain_text("已归档")
        expect(p.locator(".study-aside button")).to_have_count(0)
    manager.click("#study-show-archived")
    row.get_by_role("button",name="移回题库").click()
    expect(question.locator(".study-readonly")).to_contain_text("已更新")
    expect(answer.locator("#study-again")).to_be_enabled()
    row.get_by_role("button", name="归档", exact=True).click()
    manager.click("#study-show-archived")
    row.get_by_role("button", name="永久删除").click()
    row.get_by_role("button", name="永久删除").click()
    for p in viewers:
        expect(p.locator(".study-readonly")).to_contain_text("题目已移除")
        expect(p.locator(".study-aside button,.study-aside em")).to_have_count(0)
        expect(p.locator("#study-board")).to_have_attribute("tabindex", "-1")
        expect(p.locator(".study-aside")).not_to_contain_text("提前练习")
        with p.expect_response("**/api/study/cards"):
            p.evaluate("window.dispatchEvent(new Event('focus'))")
        p.locator("#study-board").click()
        p.keyboard.press("Enter")
        expect(p.locator(".study-readonly")).to_contain_text("题目已移除")
        expect(p.locator(".compare-list")).to_have_count(0 if p == question else 1)
        p.click("#study-list")
        expect(p.locator(".study-row").filter(has_text="第 48 手")).to_have_count(0)
    assert not writes, writes
    for p in (question, history, manager):
        p.close()
    print("通过：跨页移除后保持只读题面，作答、对照和历史不显示失效排期或操作")
