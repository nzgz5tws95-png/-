"""Test the embedded data, reference solutions and actual compiler path."""
import json
import re
from pathlib import Path
import unittest
import server
ROOT=Path(__file__).resolve().parent

class StudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        html=(ROOT/"index.html").read_text(encoding="utf-8")
        cls.data=json.loads(re.search(r'<script id="study-data" type="application/json">(.*?)</script>',html,re.S).group(1))
    def test_schema(self):
        d=self.data
        self.assertEqual([c[0] for c in d["chapters"]],list(range(3,16)))
        self.assertEqual(len(d["questions"]),156)
        self.assertEqual(len({q["id"] for q in d["questions"]}),156)
        self.assertEqual(len(d["labs"]),28)
        self.assertEqual(sum(len(l["tests"]) for l in d["labs"]),83)
        self.assertEqual(sum(map(len,d["details"].values())),78)
        self.assertEqual(set(d["details"]),{str(n) for n in range(3,16)})
        by_id={q["id"]:q for q in d["questions"]}
        for ch,topics in d["details"].items():
            self.assertEqual(len(topics),6)
            for t in topics:
                self.assertEqual(by_id[t["id"]]["ch"],int(ch))
                self.assertTrue(all(t[k] for k in ("title","pages","concept","code","trap")))
        self.assertEqual(len(d["traces"]),13)
        self.assertEqual(sorted(t["ch"] for t in d["traces"]),list(range(3,16)))
        for t in d["traces"]:
            self.assertEqual(len(t["opts"]),4)
            self.assertIn(t["answer"],range(4))
            self.assertGreaterEqual(len(t["steps"]),4)
            self.assertTrue(all(len(s)==3 and all(s) for s in t["steps"]))
        self.assertEqual(len({l["id"] for l in d["labs"]}),28)
        for q in d["questions"]:
            self.assertEqual(len(q["opts"]),4)
            self.assertIn(q["answer"],range(4))
            self.assertIn(q["ch"],range(3,16))
            self.assertTrue(q["explain"])
    def test_token_comparison(self):
        self.assertTrue(server.compare("1  2\n","1 2"))
        self.assertFalse(server.compare("1 3","1 2"))
        self.assertTrue(server.compare("1  2\n3 4\n","1 2\n3 4","lines"))
        self.assertFalse(server.compare("1 2 3 4","1 2\n3 4","lines"))
    @unittest.skipUnless(server.COMPILER,"No C++ compiler available")
    def test_all_reference_solutions(self):
        for lab in self.data["labs"]:
            with self.subTest(lab=lab["title"]):
                r=server.judge(lab["solution"],lab["tests"])
                self.assertNotIn("compile_error",r,msg=str(r))
                self.assertEqual(len(r["results"]),len(lab["tests"]))
                for t in r["results"]:
                    self.assertTrue(t["passed"],msg=str(t))
    @unittest.skipUnless(server.COMPILER,"No C++ compiler available")
    def test_trace_outputs(self):
        headers="#include <iostream>\n#include <cstdio>\n#include <algorithm>\nusing namespace std;\n"
        for t in self.data["traces"]:
            with self.subTest(trace=t["id"]):
                code=t["code"]
                if "int main(" not in code:
                    code="int main(){\n"+code+"\nreturn 0;\n}"
                inp="12\nA\n" if t["ch"]==4 else ""
                result=server.judge(headers+code,[{"input":inp,"expected":t["opts"][t["answer"]]}])
                self.assertNotIn("compile_error",result,msg=str(result))
                self.assertTrue(result["results"][0]["passed"],msg=str(result))
    @unittest.skipUnless(server.COMPILER,"No C++ compiler available")
    def test_output_and_time_limits(self):
        result=server.judge("#include <iostream>\nint main(){for(;;) std::cout << \"1234567890\";}",[{"input":""}])
        self.assertEqual(result["results"][0]["status"],"output limit exceeded")
        self.assertLessEqual(len(result["results"][0]["output"]),server.MAX_OUTPUT)
        import sys
        result=server.run_process([sys.executable,"-c","import time; time.sleep(2)"],ROOT,"",0.15)
        self.assertEqual(result["status"],"time limit exceeded")
    @unittest.skipUnless(server.COMPILER,"No C++ compiler available")
    def test_wrong_and_bad_code(self):
        r=server.judge("#include <iostream>\nint main(){std::cout<<3;}",[{"input":"","expected":"4"}])
        self.assertFalse(r["results"][0]["passed"])
        self.assertIn("compile_error",server.judge("not valid C++",[{"input":""}]))
if __name__=="__main__":
    unittest.main()
