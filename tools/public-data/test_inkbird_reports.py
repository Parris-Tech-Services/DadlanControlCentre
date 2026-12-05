import unittest
from datetime import datetime
from inkbird_reports import reports, boundaries, ZONE


def row(at, samples=2, value=20):
    return {"hour_utc":at,"samples":samples,"source":"imac",
            "temp_c":{"min":value,"max":value,"mean":value},
            "humidity_pct":{"min":40,"max":40,"mean":40}}


class ReportTests(unittest.TestCase):
    def test_all_periods_and_weighting_and_exclusion(self):
        a=row("2026-12-04T09:00:00Z",2,20)
        b=row("2026-12-04T10:00:00Z",4,26)
        c=row("2026-12-05T01:00:00Z",100,99)
        out=reports({"updated_from_feed_at_utc":"2026-12-05T01:30:00Z","hours":[a,b,c,a]})
        self.assertEqual(set(out["periods"]),{"daily","weekly","monthly","seasonal","annual"})
        current=out["periods"]["daily"]["current"]
        self.assertEqual(current["expected_elapsed_hours"],16)
        self.assertEqual(current["observed_hours"],2)
        self.assertEqual(current["missing_elapsed_hours"],14)
        self.assertEqual(current["combined"]["samples"],6)
        self.assertEqual(current["combined"]["temp_c"]["mean"],24)
        self.assertFalse(current["complete_window"])
        self.assertIsNone(out["periods"]["monthly"]["previous"]["combined"]["temp_c"])

    def test_dst_week_and_australian_seasons(self):
        now=datetime(2026,10,4,19,tzinfo=ZONE)
        start,end,_=boundaries(now)["weekly"]
        self.assertEqual((end.timestamp()-start.timestamp())/3600,167)
        a,b,c=boundaries(datetime(2026,12,5,tzinfo=ZONE))["seasonal"]
        self.assertEqual((a.month,b.month,c.month),(9,12,3))
        self.assertEqual(c.year,2027)

    def test_verified_recovery_stays_separate(self):
        a=row("2026-12-04T09:00:00Z")
        a["recovery"]={"method":"verified-primary-membership-and-empty-five-minute-slots",
                       "primary_samples":2,"backup_samples":1,
                       "combined":row("ignored",3,22)}
        doc={"updated_from_feed_at_utc":"2026-12-05T01:30:00Z","hours":[a]}
        r=reports(doc)["periods"]["daily"]["current"]
        self.assertEqual(r["primary"]["samples"],2)
        self.assertEqual(r["combined"]["samples"],3)
        self.assertEqual(r["backup_supplement_samples"],1)
        a["recovery"]["primary_samples"]=99
        self.assertEqual(reports(doc)["periods"]["daily"]["current"]["combined"]["samples"],2)

    def test_conflicts_and_missing_source_do_not_invent_data(self):
        self.assertEqual(reports({})["status"],"unavailable")
        doc={"updated_from_feed_at_utc":"2026-12-05T01:30:00Z",
             "hours":[row("2026-12-04T09:00:00Z"),row("2026-12-04T09:00:00Z",3)]}
        self.assertEqual(reports(doc)["periods"]["daily"]["current"]["observed_hours"],0)
