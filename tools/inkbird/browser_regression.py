"""Real Chromium browser regression with synthetic feed responses. No private data."""
import datetime as dt
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

HTML=(Path(__file__).resolve().parents[2]/"live/inkbird/dashboard.html").read_text()
now=dt.datetime.now(dt.timezone.utc)
stamp=lambda t:t.isoformat()
def group(v): return {"min":v,"mean":v,"max":v}
hour=now.replace(minute=0,second=0,microsecond=0)
hours=[{"hour_utc":stamp(hour-dt.timedelta(hours=i)),"samples":3,"temp_c":group(24+i%3),"humidity_pct":group(50)} for i in range(12, -1, -1)]
recent=[{"observed_at_utc":stamp(now-dt.timedelta(minutes=i*5)),"temperature_c":25 if i<6 else 22,"humidity_percent":50} for i in range(12,-1,-1)]
feed={"hours":hours,"recent":recent,"latest":{**recent[-1],"battery_percent":15},"published_at_utc":stamp(now)}
weather={"current":{"time":int(now.timestamp()),"temperature_2m":20,"relative_humidity_2m":45}}
with sync_playwright() as p:
    browser=p.chromium.launch()
    for width in (390,1280):
        page=browser.new_page(viewport={"width":width,"height":900})
        errors=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        def route(r):
            path=r.request.url.split("?",1)[0]
            if path.endswith("/feed.json"): body=feed
            elif path.endswith("/history.json"): body={"hours":hours}
            elif path.endswith("/outdoor.json"): body=weather
            elif path=="https://inkbird.test/":
                return r.fulfill(status=200,content_type="text/html",body=HTML)
            else: return r.abort()
            r.fulfill(status=200,content_type="application/json",body=json.dumps(body))
        page.route("**/*",route)
        page.goto("https://inkbird.test/")
        page.wait_for_function("document.querySelector('#battery').textContent.includes('15%')")
        page.wait_for_function("document.querySelector('#outtemp').textContent.includes('20.0')")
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
        assert page.locator("#gapRows tr").count()>=1
        page.locator("#surface").fill("5")
        assert "At/below" in page.locator("#surfacestate").inner_text()
        page.locator("#surface").fill("30")
        assert "Above" in page.locator("#surfacestate").inner_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"),f"Page overflow at {width}px"
        # Private room files: both share one measured hour; office has an extra unmatched hour.
        before=hour-dt.timedelta(hours=2)
        header="timestamp,temperature_c,humidity_percent\n"
        def csvfile(name,rows):
            content=header+"".join(f"{stamp(ts)},{temp},{rh}\n" for ts,temp,rh in rows)
            return {"name":name,"mimeType":"text/csv","buffer":content.encode()}
        page.locator("#roomFiles").set_input_files([
          csvfile("office.csv",[(before,25,50),(before+dt.timedelta(hours=1),30,45)]),
          csvfile("bedroom.csv",[(before,20,55),(hour,21,50)])])
        page.wait_for_function("document.querySelector('#roomStatus').textContent.includes('1/24 shared')")
        assert "25.0" in page.locator("#roomRows tr").nth(0).inner_text()
        assert "20.0" in page.locator("#roomRows tr").nth(1).inner_text()
        page.locator("#roomFiles").set_input_files([csvfile("bad.csv",[(before,25,50),(before,26,50)])])
        page.wait_for_function("document.querySelector('#roomStatus').textContent.includes('Conflicting duplicate')")
        page.locator("#clearRooms").click()
        assert page.locator("#roomRows tr").count()==0
        assert not errors,errors
        print(f"Chromium synthetic feed, heatmap, seasonal, surface input, warning and overflow checks: {width}px PASS")
        page.close()
    browser.close()
