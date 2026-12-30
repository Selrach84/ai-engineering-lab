"""Offline fixture tests. The values are artificial and convey no brand performance."""
import contextlib
import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import visibility

SEARCH = "brand,segment,start,end,property,page,query,impressions,clicks,position\n"
SOCIAL = "brand,segment,start,end,platform,account,content,reach,nonfollower_reach,views,search_views,watch_minutes,inquiries\n"
A = "demo,ph-web,2025-01-01,2025-01-28,"
B = "demo,ph-web,2025-01-29,2025-02-25,"
C = "demo,ph-web,2025-02-26,2025-03-25,"
KEY = "demo.example,/visit,Travel question,"
OLD = A + KEY + "200,10,8.1\n"
NEW = B + KEY + "300,30,6.6\n"
TODAY = dt.date(2025, 3, 26)


def analyze(data, kind="search"):
    return visibility.analyze((SEARCH if kind == "search" else SOCIAL) + data, kind, TODAY)


class TestVisibility(unittest.TestCase):
    def test_search_pair(self):
        pair = analyze(NEW+OLD)["series"][0]["pairs"][0]
        self.assertEqual(pair["state"], "compared")
        metrics = pair["metrics"]
        self.assertEqual(metrics["clicks"], dict(before=10, after=30, delta=20))
        self.assertEqual(metrics["position"]["delta"], -1.5)
        self.assertEqual(metrics["ctr_pct"]["delta"], 5)
        low, high = metrics["ctr_pct"]["intervals_95_pct"][0]
        self.assertAlmostEqual(low, 2.738, places=2)
        self.assertAlmostEqual(high, 8.958, places=2)

    def test_facebook_missing_inquiries_and_observed_zero(self):
        key = "facebook,acct,c1,"
        data = A+key+"100,0,,,,\n"+B+key+"200,60,,,,0\n"
        metrics = analyze(data, "social")["series"][0]["pairs"][0]["metrics"]
        self.assertEqual(metrics["nonfollower_pct"]["delta"], 30)
        self.assertEqual(metrics["inquiries"], dict(before=None, after=0, delta=None))

    def test_youtube(self):
        key = "youtube,acct,c1,,,"
        data = A+key+"100,20,230.5,1\n"+B+key+"200,20,280.25,0\n"
        metrics = analyze(data, "social")["series"][0]["pairs"][0]["metrics"]
        self.assertEqual(metrics["watch_minutes"]["delta"], 49.75)
        self.assertEqual(metrics["search_pct"]["delta"], -10)
        self.assertEqual(metrics["inquiries"]["delta"], -1)

    def test_series_keeps_old_pairs(self):
        report = analyze(C+KEY+"150,1,4\n"+NEW+OLD)
        self.assertEqual((report["pairs"], report["compared"]), (2, 1))
        self.assertEqual(report["series"][0]["pairs"][1]["state"], "below_threshold")
        self.assertIsNone(report["series"][0]["pairs"][1]["metrics"]["position"]["delta"])

    def test_zero_denominator(self):
        report = analyze(A+KEY+"0,0,\n"+NEW)
        m = report["series"][0]["pairs"][0]["metrics"]
        self.assertIsNone(m["ctr_pct"]["before"])
        self.assertEqual(m["clicks"]["before"], 0)
        self.assertEqual(report["compared"], 0)

    def test_isolation(self):
        for field in ("demo", "ph-web", "demo.example", "/visit", "Travel question"):
            with self.subTest(field=field):
                self.assertEqual(analyze(OLD+NEW.replace(field,field+"x",1))["unpaired"], 2)
        for field in ("acct","clip"):
            data = "youtube,acct,clip,,,100,40,60,4\n"
            self.assertEqual(analyze(A+data+B+data.replace(field,field+"x"), "social")["pairs"], 0)

    def test_duplicates(self):
        same = OLD.replace("Travel question", "travel  QUESTION")
        self.assertEqual(analyze(OLD+same+NEW)["duplicates"], 1)
        with self.assertRaisesRegex(ValueError, "conflicting duplicate"):
            analyze(OLD+same.replace(",10,",",11,"))

    def test_reject_windows(self):
        for start,end in [("2025-01-30","2025-02-26"), ("2025-01-28","2025-02-24"),
                          ("2025-01-29","2025-02-26"), ("2025-02-27","2025-03-26"),
                          ("2025-02-28","2025-03-27")]:
            with self.subTest(start=start,end=end), self.assertRaises(ValueError):
                analyze(OLD+NEW.replace("2025-01-29",start).replace("2025-02-25",end))

    def test_bounds_and_incomplete_fields(self):
        for invalid in ("10,11,2", "-1,0,3", "0,0,1", "300,0,0", "300,0,nan",
                        "300,0,1001", "300,0,2,extra", "300,0", "300,1,inf"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                analyze(A+KEY+invalid+"\n")
        self.assertEqual(analyze(A+KEY+"300,,\n"+NEW)["series"][0]["state"], "exposure_only")

    def test_social_bounds(self):
        for invalid in ("facebook,x,y,100,101,,,,", "youtube,x,y,1,,100,15,60,1",
                        "youtube,x,y,,,100,101,20,", "youtube,x,y,,,0,0,1,",
                        "youtube,x,y,,,100,1,1,-1", "facebook,x,y,100,40,1,,,"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                analyze(A+invalid+"\n","social")

    def test_template_and_empty(self):
        for kind, header in (("search", SEARCH), ("social", SOCIAL)):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(visibility.main(["--template",kind]), 0)
            self.assertEqual(buf.getvalue(), header)
            self.assertEqual(analyze("", kind)["state"], "empty")

    def test_cli_negative_then_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"input.csv"
            for row,rc,expected in [(NEW,0,"compared"), (NEW.replace(",30,",",301,"),2,"invalid"),
                                    (NEW,0,"compared")]:
                path.write_text(SEARCH+OLD+row)
                source = path.read_bytes()
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(visibility.main(["--search",str(path)]), rc)
                result = json.loads(buf.getvalue())
                self.assertEqual(result["search"]["state"],expected)
                self.assertEqual(result["social"]["state"],"not_requested")
                self.assertNotIn("Travel question",buf.getvalue())
                self.assertEqual(source,path.read_bytes())


if __name__ == "__main__":
    unittest.main()
