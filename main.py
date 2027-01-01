import os
from datetime import date
import shutil
from masar_security import allowed_origins, protect_api
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from openai import OpenAI
from pydantic import BaseModel, Field


OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_VECTOR_STORE_ID = os.getenv("OPENAI_VECTOR_STORE_ID")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

app = FastAPI(
    title="Planning AI Search API",
    description="Backend API connected to OpenAI Vector Store for planning guideline search.",
    version="2.0.0",
)

app.middleware("http")(protect_api)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    question: str = Field(max_length=4000)


@app.get("/")
def home():
    from parcel_engine import CATALOG
    return {
        "parcel_rule_count": len(CATALOG),
        "parcel_sheet_available": True,
        "status": "ok",
        "cad_converter_available": bool(shutil.which("dwg2dxf")),
        "release": os.getenv("RENDER_GIT_COMMIT", "local"),
        "message": "Planning AI Search API is running with OpenAI Vector Store support",
        "vector_store_configured": bool(OPENAI_VECTOR_STORE_ID),
        "model": OPENAI_MODEL,
    }


def _records(value):
    return [row for row in value if isinstance(row,dict)] if isinstance(value,list) else []


def _text(value):
    return value.strip() if isinstance(value,str) else ""


def _location(hit):
    metadata = hit.get("attributes")
    if not isinstance(metadata,dict):
        metadata = {}
    page = metadata.get("page_number")
    if type(page) is not int or page < 1:
        page = "غير متاح مباشرة"
    issued = _text(metadata.get("issue_date"))
    try:
        if date.fromisoformat(issued).isoformat() != issued:
            raise ValueError
    except ValueError:
        issued = "غير مذكور"
    return str(page), issued


def _evidence(data):
    """Keep provider identifiers internal, including for same-named documents."""
    seen = set()
    for call in _records(data.get("output")):
        if call.get("type") != "file_search_call" or call.get("status") != "completed":
            continue
        for hit in _records(call.get("results")):
            key = _text(hit.get("file_id"))
            excerpt = _text(hit.get("text")) or "\n".join(
                _text(c.get("text")) for c in _records(hit.get("content")) if _text(c.get("text")))
            if not key or not excerpt:
                continue
            page, issued = _location(hit)
            identifier = (key, page, issued, excerpt)
            if identifier in seen:
                continue
            seen.add(identifier)
            name = next((_text(hit.get(k)) for k in ("filename","file_name","title")
                         if _text(hit.get(k))),"مصدر من قاعدة الأدلة")
            yield key, {"guide_name":name[:255],"page":page,"issue_date":issued,"excerpt":excerpt[:700]}


def extract_file_search_sources(response: Any) -> List[Dict[str,str]]:
    data = response.model_dump() if hasattr(response,"model_dump") else response
    return [source for _,source in _evidence(data)][:5]


def checked_answer(response):
    data = response.model_dump() if hasattr(response,"model_dump") else response
    def unavailable(status):
        return {"answer":"لا توجد معلومة كافية في الأدلة المتاحة.",
                "sources":[],"evidence_status":status}
    if not isinstance(data,dict) or data.get("status")!="completed":
        return unavailable("incomplete")
    output = _records(data.get("output"))
    if any(item.get("type")=="file_search_call" and item.get("status")!="completed" for item in output):
        return unavailable("incomplete")
    pairs = list(_evidence(data))
    if not pairs:
        return unavailable("insufficient")
    messages = [item for item in output if item.get("type")=="message" and item.get("role")=="assistant"]
    chunks, refs = [], set()
    for message in messages:
        if message.get("status","completed")!="completed":
            return unavailable("incomplete")
        for part in _records(message.get("content")):
            if part.get("type")!="output_text" or not _text(part.get("text")):
                continue
            citations = {_text(a.get("file_id")) for a in _records(part.get("annotations"))
                         if a.get("type")=="file_citation"}
            if not citations or "" in citations:
                return unavailable("unverified")
            refs.update(citations)
            chunks.append(_text(part["text"]))
    if not chunks:
        return unavailable("incomplete")
    selected = [(k,s) for k,s in pairs if k in refs][:5]
    if refs != {k for k,_ in selected}:
        return unavailable("unverified")
    # Matching confirms document identity only, not entailment or legal applicability.
    return {"answer":"\n".join(chunks),"sources":[s for _,s in selected],
            "evidence_status":"citation_matched"}


@app.post("/ask")
def ask(request: AskRequest):
    if not OPENAI_API_KEY or not client:
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY is not configured in Render environment variables."
        )

    if not OPENAI_VECTOR_STORE_ID:
        raise HTTPException(
            status_code=500,
            detail="OPENAI_VECTOR_STORE_ID is not configured in Render environment variables."
        )

    question = request.question.strip()

    if not question:
        return {
            "answer": "لم يتم إدخال سؤال.",
            "sources": []
        }

    system_prompt = """
أنت مساعد متخصص في الأدلة التخطيطية والاشتراطات العمرانية.
أجب فقط بناءً على الملفات الموجودة في قاعدة المعرفة.
لا تخترع أي معلومة غير موجودة في المصادر.
إذا لم تجد إجابة واضحة، قل: لا توجد معلومة كافية في الأدلة المتاحة.
اكتب الإجابة بالعربية الرسمية المختصرة.
عند وجود متطلبات، اعرضها كنقاط واضحة.
اذكر اسم الدليل أو المصدر إن ظهر لك.
إذا كان رقم الصفحة غير موجود في النص المسترجع، لا تخترع رقم صفحة.
"""

    user_input = f"""
السؤال:
{question}

المطلوب:
- أجب بناءً على الأدلة التخطيطية فقط.
- استخرج المتطلبات أو الاشتراطات ذات العلاقة.
- لا تضف معلومات من خارج الأدلة.
- إذا ظهرت أرقام أو نسب أو مدد أو مساحات، اذكرها كما وردت.
"""

    try:
        response = client.responses.create(
            model=OPENAI_MODEL,
            store=False,
            tool_choice="required",
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_input},
            ],
            tools=[{
                "type": "file_search",
                "vector_store_ids": [OPENAI_VECTOR_STORE_ID],
                "max_num_results": 5
            }],
            include=["file_search_call.results"],
        )

        return checked_answer(response)

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Knowledge search failed"
        )


from smart_plan import router as smart_plan_router
app.include_router(smart_plan_router)

from cad_import import router as cad_router
app.include_router(cad_router)
