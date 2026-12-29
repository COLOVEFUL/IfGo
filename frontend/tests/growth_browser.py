"""隔离验证成长档案。从用户确认开始，避免碰触任何真实棋谱。"""
import json

from playwright.sync_api import expect


def history(ctx,url,folder,practice_cache):
    assert not url.endswith((":8900",":8920"))
    for i in range(12):
        path=folder/f"archive-{i:02}.sgf"
        stone=chr(97+i%6)+chr(98+i//6)
        path.write_text(f"(;SZ[9]CP[IfGo]IGHC[W]PB[KataGo (1d, rank)]KM[7.5]DT[2026-12-{i+1:02}]RU[Chinese]TM[300]OT[30x3];B[{stone}];W[ee];B[fh];W[ff])",encoding="utf8")
        cache=practice_cache(path,4,{2:{"point":0,"winrate_black":0.45,"score_lead_black":i-14},
                                   4:{"point":1,"winrate_black":0.49,"score_lead_black":-1}})
        raw=json.loads(cache.read_bytes())
        raw["fingerprint"]="d"*64
        cache.write_text(json.dumps(raw), encoding="utf8")
    p=ctx.new_page()
    p.set_default_timeout(11000)
    p.goto(url,wait_until="networkidle")
    p.click("#card-records")
    p.click("#lib-rescan")
    for i in range(12):
        p.check(f'[data-compare-file="archive-{i:02}.sgf"]')
    p.click("#lib-compare")
    p.click("#recent-run")
    expect(p.locator("#growth-add")).to_contain_text("12")
    assert not (folder/".growth-v1.json").exists()
    p.click("#growth-add")
    p.click("#growth-confirm")
    p.click("#growth-view")
    expect(p.locator(".growth-plot circle")).to_have_count(12)
    p.reload(wait_until="networkidle")
    if not p.locator("#lib-growth").is_visible():
        p.click("#card-records")
    p.click("#lib-growth")
    expect(p.locator(".growth-plot circle")).to_have_count(12)
    expect(p.locator('[data-pattern="opening"]')).to_contain_text("12 / 12")
    p.click(".pattern-evidence summary")
    expect(p.locator(".pattern-evidence .g-row")).to_have_count(12)
    p.click(".pattern-evidence summary")
    expect(p.locator(".growth-percentile strong")).to_contain_text("100%")
    p.locator(".growth-plot circle").first.press("Enter")
    expect(p.locator(".growth-plot circle").first).to_have_attribute("aria-pressed","true")
    expect(p.locator(".growth-percentile strong")).to_have_count(0)
    expect(p.locator(".growth-focus")).to_contain_text("2026-12-01")
    p.set_viewport_size({"width":390,"height":780})
    assert p.locator("#dialog").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    p.click("#target-begin")
    expect(p.locator("#target-board")).to_be_visible()
    expect(p.locator(".growth-plot")).to_have_count(0)
    expect(p.locator(".compare-list")).to_have_count(0)
    p.set_viewport_size({"width":1366,"height":850})
    board=p.locator("#target-board")
    for _ in range(4):
        board.press("ArrowLeft")
        board.press("ArrowUp")
    expect(board).to_have_attribute("aria-label","专项重下，方向键移动，回车作答，当前 A9")
    board.press("Enter")
    expect(p.locator(".practice-impact")).to_contain_text("一选")
    assert board.evaluate("c=>c.getBoundingClientRect().right<=c.parentElement.nextElementSibling.getBoundingClientRect().left+1")
    p.click("#target-next")
    p.click("#target-reveal")
    expect(p.locator(".compare-list")).to_be_visible()
    p.click("#target-next")
    p.click("#target-pass")
    expect(p.locator(".practice-impact")).to_contain_text("未评分")
    p.click("#target-next")
    for _ in range(7):
        p.click("#target-skip")
    expect(p.locator("#target-summary")).to_contain_text("跳过 7")
    p.click("#target-back")
    p.locator(".growth-remove").first.click()
    p.click("#growth-delete")
    expect(p.locator(".growth-plot circle")).to_have_count(11)
    p.click("#growth-clear")
    p.click("#growth-delete")
    expect(p.locator("#growth-empty")).to_be_visible()
    assert len(list(folder.glob("archive-*.sgf")))==12
    p.close()
    print("通过：十二局主动保存、刷新、曲线定位、窄屏、移除和清空保护")

def receipt(ctx,url):
    p=ctx.new_page()
    p.set_default_timeout(9000)
    p.goto(url,wait_until="networkidle")
    p.click("#card-pvp")
    p.click('#seg-size [data-v="9"]')
    p.click("#dlg-start")
    blocked=[]
    p.route("**/api/game/assisted",lambda r:blocked.append(r),times=1)
    def deliver(route):
        n=len(ctx.request.get(url+"/api/state").json()["game"]["moves"])
        frame=dict(move_count=n,to_play=n+1,visits=900,engine_id="x",thinking=False,stop_reason="visits",
            pass_winrate_black=None,pass_score_lead_black=None,ownership=[0]*81,budget_visits=900,
            winrate_black=.7,score_lead_black=3,recommend_pass=False,ai_visits=3,
            moves=[dict(point=n,order=0,winrate_black=.7,score_lead_black=2)])
        route.fulfill(content_type="application/x-ndjson",body=json.dumps(frame)+"\n")
    p.route("**/api/game/hint/stream?*",deliver)
    with p.expect_request("**/api/game/assisted"):
        p.click("#btn-hint")
    with p.expect_response("**/api/game/assisted") as reply:
        p.click("#play-canvas")
    assert reply.value.ok
    with p.expect_response("**/api/game/assisted") as old:
        blocked[0].continue_()
    assert old.value.status==409
    assert ctx.request.get(url+"/api/state").json()["game"]["assisted"]
    p.click("#btn-resign")
    p.click("#dlg-yes")
    expect(p.locator("#dlg-review")).to_be_visible()
    p.close()
    print("通过：上一手回执滞后时当前推荐仍成功标记")
