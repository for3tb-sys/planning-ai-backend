"""Synthetic retrieval fixtures. No paid calls or private documents."""
import unittest
from unittest.mock import patch, Mock
import os

from fastapi.testclient import TestClient
import main


def hit(text="first excerpt", file="a"):
    return dict(filename="guide.pdf",file_id=file,text=text)


def response(*hits, citations=("a",), status="completed"):
    return dict(status=status,output=[
        dict(type="file_search_call",status="completed",results=list(hits)),
        dict(type="message",role="assistant",content=[
            dict(type="output_text",text="Synthetic conclusion",annotations=[
                dict(type="file_citation",file_id=f) for f in citations])])])


class EvidenceTests(unittest.TestCase):
    def ask(self, data, question="synthetic"):
        self.provider=Mock()
        self.provider.responses.create.return_value=data
        with patch.dict(os.environ,{"MASAR_ACCESS_TOKEN":"test-value"}), patch.multiple(
                main,client=self.provider,OPENAI_API_KEY="test",OPENAI_VECTOR_STORE_ID="fixture"):
            return TestClient(main.app).post("/ask",json={"question":question},
                        headers={"Authorization":"Bearer test-value"})

    def test_direct_excerpt(self):
        src=main.extract_file_search_sources(response(hit("نص تجريبي")))
        self.assertEqual(src[0]["excerpt"],"نص تجريبي")

    def test_nested_excerpt_budget(self):
        row=hit("")
        row["content"]=[{"text":"a"*500},{"text":"b"*500}]
        src=main.extract_file_search_sources(response(row))
        self.assertEqual(len(src[0]["excerpt"]),700)

    def test_distinct_passages(self):
        prefix="same beginning "*20
        src=main.extract_file_search_sources(response(hit(prefix+"one"),hit(prefix+"two"),hit(prefix+"two")))
        self.assertEqual(len(src),2)

    def test_filename_collision(self):
        src=main.extract_file_search_sources(response(hit(),hit(file="b"),citations=("a","b")))
        self.assertEqual(len(src),2)

    def test_empty_hit(self):
        self.assertEqual(main.extract_file_search_sources(response(hit("  "))),[])

    def test_no_evidence(self):
        out=self.ask(response()).json()
        self.assertNotIn("Synthetic conclusion",out["answer"])
        self.assertEqual(out["evidence_status"],"insufficient")

    def test_unmatched_citations(self):
        for refs in [(),("wrong",),("a","missing")]:
            data=self.ask(response(hit(),citations=refs)).json()
            self.assertNotIn("Synthetic conclusion",data["answer"])
            self.assertEqual(data["evidence_status"],"unverified")

    def test_cited_only(self):
        data=self.ask(response(hit(file="b"),hit("cited"))).json()
        self.assertEqual(data["answer"],"Synthetic conclusion")
        self.assertEqual([s["excerpt"] for s in data["sources"]],["cited"])
        self.assertEqual(data["evidence_status"],"citation_matched")
        self.assertNotIn("file_id",data["sources"][0])

    def test_incomplete(self):
        for kind in ["incomplete","failed","queued"]:
            self.assertEqual(self.ask(response(hit(),status=kind)).json()["evidence_status"],"incomplete")

    def test_failed_retrieval(self):
        fixture=response(hit())
        fixture["output"][0]["status"]="failed"
        data=self.ask(fixture).json()
        self.assertNotIn("Synthetic conclusion",data["answer"])

    def test_empty_answer(self):
        fixture=response(hit())
        fixture["output"][1]["content"][0]["text"]=" "
        self.assertEqual(self.ask(fixture).json()["evidence_status"],"incomplete")

    def test_question_limit(self):
        self.assertEqual(self.ask(response(hit()),"x"*4001).status_code,422)
        self.provider.responses.create.assert_not_called()

    def test_search_required(self):
        self.ask(response(hit()))
        self.assertEqual(self.provider.responses.create.call_args.kwargs.get("tool_choice"),"required")

    def test_private_response(self):
        r=self.ask(response(hit()))
        self.assertIn("no-store",r.headers.get("cache-control",""))
        self.assertFalse(self.provider.responses.create.call_args.kwargs.get("store",True))

    def test_source_location(self):
        h=hit()
        h["attributes"]={"page_number":12,"issue_date":"2025-02-08"}
        src=main.extract_file_search_sources(response(h))[0]
        self.assertEqual((src["page"],src["issue_date"]),("12","2025-02-08"))

    def test_no_invented_metadata(self):
        h=hit()
        h["attributes"]={"page_number":True,"issue_date":"2025-02-30"}
        src=main.extract_file_search_sources(response(h))[0]
        self.assertEqual((src["page"],src["issue_date"]),("غير متاح مباشرة","غير مذكور"))
