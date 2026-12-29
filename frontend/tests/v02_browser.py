"""0.2.0 使用调用方提供的独立服务与临时目录。"""

from playwright.sync_api import expect


def filters(ctx, url, folder):
    assert not url.endswith(":8900")
    for n in range(42):
        (folder/f"filter-{n:02}.sgf").write_text(
            f"(;SZ[9]DT[2026-10-{n%26+1:02}]PB[FilterName {n}]PW[Guest]RE[B+R];B[aa])",encoding="utf8")
    p = ctx.new_page()
    p.set_default_timeout(9000)
    p.goto(url,wait_until="networkidle")
    p.click("#card-records")
    p.click("#lib-filter")
    p.fill("#filter-player", "filterNAME")
    p.select_option("#filter-result", "B")
    p.click("#filter-submit")
    p.click("#lib-next")
    expect(p.locator("#lib-prev")).to_be_enabled()
    selected = p.locator("button[data-f]").first
    name = selected.get_attribute("data-f")
    pending=[]
    p.route("**/api/records/"+name,lambda route:pending.append(route),times=1)
    with p.expect_request("**/api/records/"+name):
        selected.click()
    p.click("#rv-back")
    expect(p.locator(f'button[data-f="{name}"]')).to_be_focused()
    pending[0].abort()
    p.locator(f'button[data-f="{name}"]').click()
    expect(p.locator("#rv-label")).to_have_text("0 / 1")
    p.click("#rv-back")
    expect(p.locator(f'button[data-f="{name}"]')).to_be_focused()
    p.locator(f'button[data-f="{name}"]').click()
    expect(p.locator("#rv-label")).to_have_text("0 / 1")
    (folder/"filter-25.sgf").unlink()
    p.click("#rv-back")
    expect(p.locator(f'button[data-f="{name}"]')).to_be_focused()
    expect(p.locator("#lib-prev")).to_be_disabled()
    p.locator(f'button[data-f="{name}"]').click()
    expect(p.locator("#rv-label")).to_have_text("0 / 1")
    (folder/name).unlink()
    p.click("#rv-back")
    expect(p.locator("#lib-filter")).to_be_focused()
    blocked=[]
    p.route("**/api/records?*player=stall*",lambda r:blocked.append(r),times=1)
    p.fill("#filter-player","stall")
    with p.expect_request("**/api/records?*player=stall*"):
        p.click("#filter-submit")
    expect(p.locator("button[data-f]")).to_have_count(0)
    blocked[0].abort()
    expect(p.locator("#lib-retry")).to_be_visible()
    expect(p.locator("#lib-clear")).to_be_visible()
    p.click("#lib-retry")
    expect(p.locator("#lib-retry")).to_have_count(0)
    p.fill("#filter-player","no matches")
    p.click("#filter-submit")
    expect(p.locator("button[data-f]")).to_have_count(0)
    p.click("#lib-clear")
    expect(p.locator("button[data-f]").first).to_be_visible()
    p.close()
    for record in folder.glob("filter-*.sgf"):
        record.unlink()
    print("通过：全库检索、分页、返回焦点和空结果清空")

def fox_fast(ctx,url,folder):
    from ifgo.sgf import SgfGame
    game=SgfGame(moves=[(i%2+1,i) for i in range(120)])
    file=folder/"pattern.sgf"
    file.write_text(game.to_sgf(),encoding="utf8")
    p=ctx.new_page()
    p.set_default_timeout(10000)
    p.goto(url,wait_until="networkidle")
    p.click("#card-records")
    p.click('button[data-f="pattern.sgf"]')
    p.click("#rv-strength")
    p.click("#quick-strength")
    expect(p.locator(".quick-sides strong")).to_have_count(2)
    expect(p.locator(".quick-fox")).to_contain_text("86.03%")
    expect(p.locator(".quick-fox")).to_contain_text("89.90%")
    p.click("#quick-strength")
    file.write_text("(;SZ[13];B[aa])",encoding="utf8")
    with p.expect_response("**/api/review/quick-strength?*") as request:
        p.click("#quick-strength")
    assert request.value.status==409
    expect(p.locator(".quick-sides strong")).to_have_count(0)
    p.close()
    file.unlink()
    print("通过：无整谱历史野狐快速估算与版本失效")
