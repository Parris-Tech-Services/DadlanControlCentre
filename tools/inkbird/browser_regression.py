"""Cross-browser regression with synthetic feed responses. No private data."""
import datetime as dt
import json
import os
import re
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

HTML=(Path(__file__).resolve().parents[2]/"live/inkbird/dashboard.html").read_text(encoding="utf-8")
now=dt.datetime.now(dt.timezone.utc)
stamp=lambda t:t.isoformat()
def group(v): return {"min":v,"mean":v,"max":v}
hour=now.replace(minute=0,second=0,microsecond=0)
hours=[{"hour_utc":stamp(hour-dt.timedelta(hours=i)),"samples":3,"temp_c":group(24+i%3),"humidity_pct":group(50)} for i in range(12, -1, -1)]
recent=[{"observed_at_utc":stamp(now-dt.timedelta(minutes=i*5)),"temperature_c":25 if i<6 else 22,"humidity_percent":50} for i in range(12,-1,-1)]
feed={"hours":hours,"recent":recent,"latest":{**recent[-1],"battery_percent":15},"published_at_utc":stamp(now)}
backup_at=now-dt.timedelta(minutes=1)
backup={"kind":"inkbird-collector","collector":{"role":"backup","version":"1.0.0","mode":"standby","battery_percent":61,"on_ac":False,"rssi":-58,
  "buffered_readings":2,"last_reading_at_utc":stamp(backup_at),"last_sync_at_utc":stamp(backup_at),"updated_at_utc":stamp(backup_at)},
  "readings":[{"at":stamp(backup_at),"temperature_c":25.0,"humidity_percent":44.0,"battery_percent":15,"rssi":-58}],
  "events":[{"at":stamp(now-dt.timedelta(minutes=40)),"type":"failover","detail":"primary silent 1300s"},{"at":stamp(now-dt.timedelta(minutes=5)),"type":"failback","detail":""}]}
weather={"current":{"time":int(now.timestamp()),"temperature_2m":20,"relative_humidity_2m":45}}
with sync_playwright() as p:
    engine=os.environ.get('INKBIRD_BROWSER','chromium')
    if engine not in ('chromium','firefox','webkit'):
        raise ValueError('Unsupported browser engine')
    browser=getattr(p,engine).launch(executable_path=os.environ.get("INKBIRD_BROWSER_PATH"))
    for width in (390,1280):
        page=browser.new_page(viewport={"width":width,"height":900})
        errors=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        def route(r):
            path=r.request.url.split("?",1)[0]
            if path.endswith("/feed.json"): body=feed
            elif path.endswith("/history.json"): body={"hours":hours}
            elif path.endswith("/outdoor.json"): body=weather
            elif path.endswith("inkbird-collector-thinkpad.json"): body=backup
            elif path=="https://inkbird.test/":
                return r.fulfill(status=200,content_type="text/html",body=HTML)
            else: return r.abort()
            r.fulfill(status=200,content_type="application/json",body=json.dumps(body))
        page.route("**/*",route)
        page.goto("https://inkbird.test/")
        page.wait_for_function("document.querySelector('#battery').textContent.includes('15%')")
        page.wait_for_function("document.querySelector('#outtemp').textContent.includes('20.0')")
        # Collectors panel: availability, battery, signal, version and failover history (headline switching is tested below).
        page.wait_for_function("document.querySelector('#colRows').textContent.includes('ThinkPad')")
        rows=page.locator("#colRows").inner_text()
        assert "61% laptop" in rows and "on battery" in rows and "-58 dBm" in rows and "1.0.0" in rows, rows
        assert "Handed back to iMac" in page.locator("#colEvents").inner_text()
        assert "Took over" in page.locator("#colEvents").inner_text()
        assert "iMac" in page.locator("#colActive").inner_text()  # both live: the primary stays the active collector
        assert "Low battery" in page.locator("#healthnote").inner_text()
        assert "Unusual change" in page.locator("#anomaly").inner_text()
        assert page.locator("#heatmap tr").count()>=2
        assert page.locator("#seasons tr").count()>=1
        page.wait_for_function("document.querySelector('#medianTemp').textContent.includes('°C')")
        assert "Insufficient" in page.locator("#periodDelta").inner_text()
        page.locator("#target").fill("20")
        assert "at or above 20.0" in page.locator("#warmHours").inner_text()
        page.locator("#baselineRange").select_option("168")
        assert "/168 hours" in page.locator("#periodCoverage").inner_text()
        # Hours before collection started are not missing observations.
        assert page.locator("#gapRows tr").count()==0
        page.evaluate("""() => {
            const ts=Date.parse(data.hours[4].hour_utc);
            window.beforeGap=[data.hours,archiveRows];
            const keep=r=>Date.parse(r.hour_utc)!==ts;
            data.hours=data.hours.filter(keep);
            archiveRows=archiveRows.filter(keep);
            renderBaseline();
        }""")
        assert page.locator("#gapRows tr").count()==1
        page.evaluate("() => { [data.hours,archiveRows]=window.beforeGap; renderBaseline() }")
        assert page.locator("#gapRows tr").count()==0
        page.locator("#surface").fill("5")
        assert "At/below" in page.locator("#surfacestate").inner_text()
        page.locator("#surface").fill("30")
        assert "Above" in page.locator("#surfacestate").inner_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"),f"Page overflow at {width}px"
        # Recovery guidance is present without granting the web page local database access.
        page.locator("#history-recovery summary").click()
        expect(page.locator("#history-recovery details")).to_have_attribute("open","")
        expect(page.locator("#history-recovery")).to_contain_text("Recover sensor history")
        # Private room files: isolate them from the default live office comparison.
        page.locator("#roomOffice").uncheck()
        # Both share one measured hour; office has an extra unmatched hour.
        before=hour-dt.timedelta(hours=2)
        header="timestamp,temperature_c,humidity_percent\n"
        def csvfile(name,rows):
            content=header+"".join(f"{stamp(ts)},{temp},{rh}\n" for ts,temp,rh in rows)
            return {"name":name,"mimeType":"text/csv","buffer":content.encode()}
        page.locator("#roomFiles").set_input_files([
          csvfile("office.csv",[(before,25,50),(before+dt.timedelta(hours=1),30,45)]),
          csvfile("bedroom.csv",[(before,20,55),(hour,21,50)])])
        page.wait_for_function("document.querySelector('#roomStatus').textContent.includes('1/24 shared')")
        assert "25.0" in page.locator("#roomRows tr").filter(has_text="office.csv").inner_text()
        assert "20.0" in page.locator("#roomRows tr").filter(has_text="bedroom.csv").inner_text()
        page.locator("#roomFiles").set_input_files([csvfile("bad.csv",[(before,25,50),(before,26,50)])])
        page.wait_for_function("document.querySelector('#roomStatus').textContent.includes('Conflicting duplicate')")
        page.locator("#clearRooms").click()
        assert page.locator("#roomRows tr").filter(has_text=".csv").count()==0
        page.locator("#roomOffice").check()
        page.wait_for_function("document.querySelector('#continuityState').textContent.includes('ThinkPad feed fetched')")
        assert page.locator("#continuityStrip span").count()==288
        # Deterministic storm gap: 16:30 to 17:26, two actual backup observations.
        audit=page.evaluate("""() => {
          const a=Date.parse('2026-12-04T05:30:00Z'), z=a+56*60000;
          const r=t=>({observed_at_utc:new Date(t).toISOString(),temperature_c:29,humidity_percent:40});
          const b=t=>({at:new Date(t).toISOString(),temperature_c:28,humidity_percent:41});
          return continuityAudit({recent:[r(a),r(z)]},{readings:[b(a+20*60000),b(a+40*60000)]},z+600000,true,true);
        }""")
        gap=audit["gaps"][0]
        assert gap["duration"]==56*60000 and gap["missed"]==27
        assert gap["recovered"]==2 and gap["longest"]==20*60000
        assert audit["states"].count("backup")==2
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+2")
        assert not errors,errors
        print(f"{engine} synthetic feed, heatmap, seasonal, surface input, warning and overflow checks: {width}px PASS")
        page.close()
    # Takeover view: the iMac has been silent for two hours, so the ThinkPad must show as the active collector.
    backup["collector"]["mode"]="active"
    stale=now-dt.timedelta(hours=2)
    old_recent=[{"observed_at_utc":stamp(stale-dt.timedelta(minutes=i*5)),"temperature_c":25,"humidity_percent":50} for i in range(6,-1,-1)]
    feed={**feed,"recent":old_recent,"latest":{**old_recent[-1],"battery_percent":15},"published_at_utc":stamp(stale)}
    page=browser.new_page(viewport={"width":1280,"height":900})
    errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    page.route("**/*",route)
    page.goto("https://inkbird.test/")
    page.wait_for_function("document.querySelector('#colActive').textContent.includes('ThinkPad')")
    assert "Not reporting" in page.locator("#colRows tr").nth(0).inner_text()
    assert "44.0" in page.locator("#rh").inner_text()
    assert not errors,errors
    print(f"{engine} takeover view (iMac silent, ThinkPad active): PASS")
    page.close()
    # No successful feed: neither failed endpoint may be presented as live observations.
    page=browser.new_page(viewport={"width":390,"height":900})
    errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    def unavailable(r):
        if r.request.url.split("?",1)[0]=="https://inkbird.test/":
            return r.fulfill(status=200,content_type="text/html",body=HTML)
        return r.fulfill(status=503,content_type="text/plain",body="Synthetic unavailable")
    page.route("**/*",unavailable)
    page.goto("https://inkbird.test/")
    page.wait_for_function("document.querySelector('#error').textContent.includes('Feed unavailable')")
    assert "Unavailable" in page.locator("#state").inner_text()
    assert page.locator("#continuityStrip span").count()==0
    assert not errors,errors
    print(f"{engine} both feeds unavailable: PASS")
    browser.close()

# A real production check, separate from the deterministic fixture checks above.
# No login, permissions, private coordinates, screenshots or data writes.
if os.environ.get("INKBIRD_LIVE_CHECK") == "1":
    with sync_playwright() as p:
        engine = os.environ.get("INKBIRD_BROWSER", "chromium")
        browser = getattr(p, engine).launch(executable_path=os.environ.get("INKBIRD_BROWSER_PATH"))
        for width in (390, 1280):
            page = browser.new_page(viewport={"width": width, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(type(error).__name__))
            response = page.goto("https://dadlan-inkbird.vercel.app/", wait_until="domcontentloaded", timeout=45000)
            assert response and response.ok, "Inkbird production route unavailable"
            page.get_by_role("heading", name="Room climate").wait_for(timeout=15000)
            expect(page.locator("#bedroomState")).to_be_visible(timeout=15000)
            expect(page.locator("#temp")).to_have_text(re.compile(r"\d.*°C"), timeout=45000)
            expect(page.locator("#continuityStrip span")).to_have_count(288, timeout=45000)
            assert page.locator("html").evaluate("(el) => el.scrollWidth <= el.clientWidth + 2"), "Inkbird production overflow"
            assert not errors, "Inkbird production page error"
            print(f"{engine} live Inkbird readings and continuity: {width}px PASS")
            page.close()
            page = browser.new_page(viewport={"width": width, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(type(error).__name__))
            response = page.goto("https://joshhub-gold.vercel.app/monitoring/dubbo-iot", wait_until="domcontentloaded", timeout=45000)
            assert response and response.ok, "JoshHub production route unavailable"
            page.get_by_role("heading", name="Dubbo IoT", exact=True).wait_for(timeout=30000)
            # The weather panel and its history controls may both be collapsed.
            control = page.locator('[role="group"][aria-label="Time range"]')
            control.wait_for(state="attached", timeout=30000)
            for _ in range(5):
                if control.is_visible():
                    break
                panels = control.locator("xpath=ancestor::details[not(@open)]")
                if not panels.count():
                    break
                panels.first.locator(":scope > summary").click(timeout=10000)
            expect(control).to_be_visible(timeout=10000)
            expect(control.get_by_role("button", name="Last 24 h")).to_be_visible()
            assert page.locator("html").evaluate("(el) => el.scrollWidth <= el.clientWidth + 2"), "JoshHub production overflow"
            assert not errors, "JoshHub production page error"
            print(f"{engine} live JoshHub Dubbo IoT heading and time range: {width}px PASS")
            page.close()
        browser.close()
