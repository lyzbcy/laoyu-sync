"""Opt-in headless layout checks. No network, accounts, gateway, or real sync."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ui = Path(__file__).resolve().parents[1] / "ui"
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel="msedge", headless=True)
    try:
        page = browser.new_page()
        page.route("**/*", lambda route: route.abort())
        html = (ui/"index.html").read_text("utf8")
        page.set_content(html.replace('<script src="/app.js"></script>', ''))
        page.add_style_tag(content=(ui/"style.css").read_text("utf8"))
        page.evaluate("""() => {
            document.body.classList.add("desktop-window");
            for (const id of ["app","windowBar","desktopPrefs","page-about"]) document.getElementById(id).classList.remove("hidden");
            document.querySelectorAll(".page:not(#page-about)").forEach(e=>e.classList.add("hidden"));
            document.querySelectorAll("#page-about [disabled]").forEach(e=>e.disabled=false);
            document.getElementById("loadHint").textContent="长中文报错信息与路径".repeat(20);
        }""")
        checked=0
        for w,h in [(1366,768),(1920,1080),(2560,1440),(3840,2160)]:
            for dpi in (1,1.25,1.5,1.75,2):
                for zoom in (1,1.25):
                    page.set_viewport_size({"width":int(min(w/dpi,1180)/zoom),"height":int(min((h-48)/dpi,780)/zoom)})
                    page.evaluate("document.body.style.fontSize = '"+str(14*zoom)+"px'")
                    for sel in ['[data-window-action=close]','[data-page=about]','#loginStart','#minimize_on_close','#quitNow','#auto_repair','#petEnabled']:
                        ok=page.locator(sel).evaluate("""el=>{
                          el.focus();el.scrollIntoView({block:"center",behavior:"instant"});
                          const r=el.getBoundingClientRect();
                          return document.activeElement===el && el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
                        }""")
                        assert ok, (w,h,dpi,zoom,sel)
                    checked+=1
        print("Passed:",checked,"headless layouts")
    finally:
        browser.close()
