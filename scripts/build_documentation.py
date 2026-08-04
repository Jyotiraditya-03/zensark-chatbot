"""
Generates a professional Word (.docx) project documentation file for the
Zensark AI Assistant, saved to Desktop/vscode_progs. One-off script, not
part of the app itself - run manually when the documentation needs
regenerating:

    python scripts/build_charts.py        # regenerate the sample chart PNGs
    python scripts/build_documentation.py # regenerate the .docx
"""

import os
from datetime import date

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

ACCENT = RGBColor(0x1D, 0x4E, 0x89)      # deep professional blue (matches the Zensark mark)
ACCENT_DARK = RGBColor(0x11, 0x2A, 0x4A)
TEXT_GRAY = RGBColor(0x33, 0x33, 0x33)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO_PATH = os.path.join(REPO, "frontend", "public", "images", "zensark-logo.png")
CHART_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_chart_assets")
OUT_PATH = r"C:\Users\user\Desktop\vscode_progs\Zensark_AI_Assistant_Documentation.docx"


def set_base_style(doc):
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = TEXT_GRAY
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.12

    for i, size, before, after in [(1, 20, 14, 6), (2, 15, 10, 4), (3, 12.5, 8, 3)]:
        style = doc.styles[f"Heading {i}"]
        style.font.name = "Calibri"
        style.font.bold = True
        style.font.size = Pt(size)
        style.font.color.rgb = ACCENT if i == 1 else ACCENT_DARK
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.page_break_before = False
        style.paragraph_format.keep_with_next = True

    for name, size, color, bold in [("Title", 30, ACCENT, True), ("Subtitle", 15, ACCENT_DARK, False)]:
        s = doc.styles[name]
        s.font.name = "Calibri Light" if name == "Title" else "Calibri"
        s.font.size = Pt(size)
        s.font.color.rgb = color
        s.font.bold = bold

    doc.styles["List Bullet"].font.size = Pt(11)
    doc.styles["List Bullet"].paragraph_format.space_after = Pt(3)
    doc.styles["List Number"].font.size = Pt(11)
    doc.styles["List Number"].paragraph_format.space_after = Pt(3)


def add_page_number_field(paragraph):
    run = paragraph.add_run()
    fld1 = OxmlElement("w:fldChar"); fld1.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText"); instr.set(qn("xml:space"), "preserve"); instr.text = "PAGE"
    fld2 = OxmlElement("w:fldChar"); fld2.set(qn("w:fldCharType"), "end")
    run._r.append(fld1); run._r.append(instr); run._r.append(fld2)


def add_footer(section):
    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.add_run("Zensark AI Assistant — Project Documentation   |   Page ").font.size = Pt(9)
    add_page_number_field(fp)
    for r in fp.runs:
        r.font.color.rgb = RGBColor(0x88, 0x88, 0x88)
        r.font.size = Pt(9)


def add_toc_field(doc):
    para = doc.add_paragraph()
    run = para.add_run()
    fld1 = OxmlElement("w:fldChar"); fld1.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText"); instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-2" \\h \\z \\u'
    sep = OxmlElement("w:fldChar"); sep.set(qn("w:fldCharType"), "separate")
    txt = OxmlElement("w:t"); txt.text = "Right-click and choose \u201cUpdate Field\u201d to generate the table of contents."
    fld2 = OxmlElement("w:fldChar"); fld2.set(qn("w:fldCharType"), "end")
    for el in (fld1, instr, sep, txt, fld2):
        run._r.append(el)


def h1(doc, text):
    doc.add_heading(text, level=1)


def h2(doc, text):
    doc.add_heading(text, level=2)


def p(doc, text, italic=False):
    para = doc.add_paragraph()
    _rich_run(para, text)
    if italic:
        for r in para.runs:
            r.italic = True
    return para


def bullets(doc, items):
    for item in items:
        para = doc.add_paragraph(style="List Bullet")
        _rich_run(para, item)


def numbered(doc, items):
    for item in items:
        para = doc.add_paragraph(style="List Number")
        _rich_run(para, item)


def _rich_run(para, text):
    """Very small **bold**/`code` inline markup renderer for paragraph text."""
    import re
    tokens = re.split(r"(\*\*.+?\*\*|`.+?`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            r = para.add_run(tok[2:-2]); r.bold = True
        elif tok.startswith("`") and tok.endswith("`"):
            r = para.add_run(tok[1:-1])
            r.font.name = "Consolas"; r.font.size = Pt(10); r.font.color.rgb = ACCENT_DARK
        else:
            para.add_run(tok)


def note(doc, label, text):
    para = doc.add_paragraph()
    para.paragraph_format.left_indent = Inches(0.25)
    para.paragraph_format.space_after = Pt(6)
    r1 = para.add_run(f"{label}: "); r1.bold = True; r1.font.color.rgb = ACCENT
    _rich_run(para, text)


def shade_cell(cell, hex_color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def add_table(doc, headers, rows, col_widths=None, trailing_space=True):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    hdr_cells = table.rows[0].cells
    for i, htext in enumerate(headers):
        hdr_cells[i].text = ""
        run = hdr_cells[i].paragraphs[0].add_run(htext)
        run.bold = True; run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF); run.font.size = Pt(9.5)
        shade_cell(hdr_cells[i], "1D4E89")

    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = ""
            para = cells[i].paragraphs[0]
            para.paragraph_format.space_after = Pt(1)
            _rich_run(para, str(val))
            for r in para.runs:
                r.font.size = Pt(9)

    if col_widths:
        for i, w in enumerate(col_widths):
            for row in table.rows:
                row.cells[i].width = Inches(w)

    if trailing_space:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(4)
    return table


def code_block(doc, text):
    para = doc.add_paragraph()
    para.paragraph_format.left_indent = Inches(0.3)
    para.paragraph_format.space_after = Pt(8)
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear"); shading.set(qn("w:fill"), "F2F2F2")
    para._p.get_or_add_pPr().append(shading)
    for i, line in enumerate(text.strip("\n").split("\n")):
        r = para.add_run(("" if i == 0 else "\n") + line)
        r.font.name = "Consolas"; r.font.size = Pt(9.5); r.font.color.rgb = RGBColor(0x22, 0x22, 0x22)


def add_chart(doc, path, caption):
    if not os.path.exists(path):
        return
    pic_para = doc.add_paragraph()
    pic_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pic_para.paragraph_format.space_before = Pt(4)
    pic_para.paragraph_format.space_after = Pt(2)
    pic_para.add_run().add_picture(path, width=Inches(5.6))
    cap_para = doc.add_paragraph()
    cap_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap_para.paragraph_format.space_after = Pt(12)
    cap_run = cap_para.add_run(caption)
    cap_run.italic = True; cap_run.font.size = Pt(9); cap_run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)


# =====================================================================
doc = Document()
set_base_style(doc)

section = doc.sections[0]
section.left_margin = section.right_margin = Inches(0.9)
section.top_margin = section.bottom_margin = Inches(0.8)
add_footer(section)

# ---------------------------------------------------------------- COVER
if os.path.exists(LOGO_PATH):
    lead = doc.add_paragraph(); lead.paragraph_format.space_before = Pt(90)
    pic_para = doc.add_paragraph()
    pic_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pic_para.add_run().add_picture(LOGO_PATH, width=Inches(2.4))
else:
    lead = doc.add_paragraph(); lead.paragraph_format.space_before = Pt(160)

title_p = doc.add_paragraph(style="Title"); title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
title_p.add_run("Zensark AI Assistant")

sub_p = doc.add_paragraph(style="Subtitle"); sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
sub_p.add_run("Project Documentation")

rule_p = doc.add_paragraph(); rule_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
rule_p.paragraph_format.space_before = Pt(10)
rule_run = rule_p.add_run(
    "An agentic HR assistant unifying company-knowledge search and live Zoho People\n"
    "data behind one conversational interface, with a full self-service HR dashboard."
)
rule_run.italic = True

box = doc.add_table(rows=1, cols=3)
box.alignment = WD_TABLE_ALIGNMENT.CENTER
for i, (label, value) in enumerate([
    ("Backend", "FastAPI (Python)"), ("Frontend", "React + TypeScript"), ("Database", "PostgreSQL"),
]):
    cell = box.rows[0].cells[i]
    cell.text = ""
    lp = cell.paragraphs[0]; lp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    lr = lp.add_run(label + "\n"); lr.font.size = Pt(8.5); lr.font.color.rgb = RGBColor(0x88, 0x88, 0x88)
    vr = lp.add_run(value); vr.bold = True; vr.font.size = Pt(10.5); vr.font.color.rgb = ACCENT_DARK
box_p = doc.add_paragraph(); box_p.paragraph_format.space_before = Pt(24)

meta_p = doc.add_paragraph(); meta_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
meta_p.paragraph_format.space_before = Pt(30)
meta_run = meta_p.add_run(
    f"Version: Phase 10 (Agentic Architecture)\nDocument date: {date.today().strftime('%d %B %Y')}"
)
meta_run.font.size = Pt(10); meta_run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

doc.add_page_break()

# ------------------------------------------------------------ TABLE OF CONTENTS
h1(doc, "Table of Contents")
add_toc_field(doc)
doc.add_page_break()

# ------------------------------------------------------------ 1. OVERVIEW
h1(doc, "1. Overview")
p(doc, "Zensark AI Assistant is an enterprise HR chatbot and self-service portal built for internal "
       "employee use. Employees ask questions in a single chat interface, and an autonomous LLM agent "
       "decides — from genuine natural-language understanding, not keyword matching — whether the "
       "answer lives in indexed company documents, in the employee's own live Zoho People data, or is "
       "simply conversational. The same agent can also perform real self-service actions on request: "
       "applying for leave, cancelling a pending request, or submitting an attendance regularization.")
p(doc, "Alongside chat, the application ships a full HR portal: a leave dashboard, a team/holiday "
       "calendar, an org directory, attendance history, a self-service profile page, and — for "
       "admins and people managers — an approvals queue, HR analytics, leave-policy configuration, "
       "and an audit log.")

h2(doc, "1.1 What Problem It Solves")
bullets(doc, [
    "Employees no longer need to know **where** to look for an answer — one chat box replaces "
    "\"check the handbook,\" \"log into the HR portal,\" and \"email HR,\" for the questions those "
    "three channels used to separately answer.",
    "Managers get a lightweight, always-current approvals experience — from chat **or** the "
    "dashboard — without needing separate manager training, since both doors call the exact same "
    "underlying logic.",
    "HR/Admins get real operational visibility (analytics, an audit trail, a live connection-health "
    "check) instead of relying on ad-hoc spreadsheets or Zoho's own admin console alone.",
])

h2(doc, "1.2 Design Principles")
p(doc, "A handful of decisions run consistently through the whole codebase, not just one feature:")
bullets(doc, [
    "**Identity is always resolved server-side.** A tool or endpoint can be told *what* to act on "
    "(a date, a leave type), never *whose* data — that always comes from the authenticated session, "
    "never from anything a caller or the LLM supplies. This is the project's core defense against "
    "insecure direct object reference (IDOR) style data leaks.",
    "**Two doors, one set of handlers.** The chat agent's tools and the dashboard's REST endpoints "
    "call the exact same underlying functions — there is no parallel business logic to keep in sync "
    "or drift apart over time.",
    "**Defense in depth on authorization.** Role-gated capabilities are checked twice: once when "
    "deciding what to even offer the agent, and again at the moment a tool actually executes.",
    "**Cache-aside persistence.** Reads are served from a fast in-memory cache; only writes go "
    "through Postgres, which also hydrates that cache at startup — so a restart or redeploy never "
    "loses state, without paying a database round-trip on every read.",
    "**Errors are sanitized at the boundary.** Raw vendor/system error text is logged server-side "
    "but never handed to the LLM or the client — only a clean, safe message is.",
])

doc.add_page_break()

# ------------------------------------------------------------ 2. KEY FEATURES
h1(doc, "2. Key Features")

h2(doc, "2.1 Conversational Assistant")
bullets(doc, [
    "**Real agentic tool-calling** — the LLM itself decides which tool(s) a message needs, rather "
    "than matching against a fixed list of recognized phrasings, so phrasing an older rule-based "
    "system could never anticipate (\u201cwhat can this assistant do?\u201d, \u201ctake 1 leave for me\u201d) is "
    "understood correctly.",
    "**Retrieval-augmented generation (RAG)** over uploaded company documents — PDF, DOCX, TXT, MD, "
    "and HTML are all supported at ingestion.",
    "**Multi-tool, single-turn answers** — a genuinely compound question (\u201cwhat's my leave balance "
    "and who's my manager?\u201d) is answered completely in one reply.",
    "**Streaming responses** for a real-time typing effect, and **conversational memory** scoped "
    "per employee, per session.",
])

h2(doc, "2.2 Self-Service HR Actions (via Chat or Dashboard)")
bullets(doc, [
    "Apply for leave, cancel a pending request, and submit an attendance regularization — understood "
    "directly from a natural sentence in chat, or filled in as a typed form on the dashboard.",
    "A submitted leave request is always **Pending** — chat never auto-approves anything.",
    "Self-service profile editing is intentionally narrow: an employee can update only their own "
    "mobile number and emergency contact; every other profile field stays admin/HR-controlled.",
])

h2(doc, "2.3 Manager & Admin Capabilities")
bullets(doc, [
    "**Manager-scoped approvals** — a direct reporting manager can approve or reject their own "
    "reports' leave requests, from the dashboard or by name in chat, enforced on the server on "
    "every single request.",
    "**Bulk actions & CSV export** for pending requests, analytics, and the directory.",
    "**HR analytics** — headcount by department and leave-days-booked-by-type (see Section 5.5 for "
    "a sample of what this looks like).",
    "**Configurable accrual/entitlement policy**, an **admin audit log**, and a **Zoho connection "
    "health page** that surfaces the most recent Zoho API error without needing to read server logs.",
])

h2(doc, "2.4 Authentication & Access")
bullets(doc, [
    "**Zoho OAuth 2.0 login** — every user signs in with their real Zoho account; this application "
    "never sees or stores a Zoho password.",
    "**Optional internal (chatbot-only) login** for organizations that prefer not to redirect "
    "through Zoho every time, backed by one shared admin Zoho connection.",
    "**Backend-owned role resolution** — nothing the client sends is ever trusted for authorization.",
])

h2(doc, "2.5 Privacy & Data Handling")
bullets(doc, [
    "Every self-service and write tool resolves identity strictly from the session — the model can "
    "specify *what* to act on, never *whose* data to touch.",
    "**Colleague contact emails are never surfaced through chat** — asking about a reportee, a "
    "reporting manager, or a peer returns names, departments, and designations, never an email "
    "address, regardless of which role is asking. (The dashboard's own Directory page is a "
    "separate, intentionally-browsable company directory and is unaffected by this rule.)",
    "Tool and provider errors are sanitized before the model ever sees them.",
])

doc.add_page_break()

# ------------------------------------------------------------ 3. ARCHITECTURE
h1(doc, "3. System Architecture")
p(doc, "The application is a single Docker image: a FastAPI backend serves both its own REST/chat API "
       "and the built React frontend from the same origin, keeping the whole system deployable as one "
       "service with no cross-origin cookie complications.")

h2(doc, "3.1 High-Level Flow")
numbered(doc, [
    "The browser (React SPA) talks to the backend over same-origin HTTP, authenticated by a signed "
    "session cookie.",
    "`/chat` and `/chat/stream` are handled by the **agent orchestrator**, which binds this "
    "session's authorized tools to the LLM and lets it decide how to respond.",
    "If the model calls a tool, the **MCP-shaped tool layer** executes it — re-checking role "
    "authorization, resolving the caller's own Zoho access token, and calling either the document "
    "retriever (Pinecone) or the Zoho People API wrapper.",
    "`/hr/*` REST endpoints power the dashboard, calling the **exact same handler functions** as "
    "the chat tools.",
    "Postgres backs every store that needs to survive a restart: encrypted Zoho tokens, "
    "internal-login accounts, the employee directory cache, the leave policy, notification "
    "read-state, and the audit log.",
])

h2(doc, "3.2 Component Map")
add_table(doc, ["Layer", "Responsibility"], [
    ["`auth/`", "Zoho OAuth login/callback/logout, signed JWT sessions, the encrypted Token Vault, "
                "and the optional internal login path."],
    ["`router/chat_orchestrator.py`", "The tool-calling agent loop — binds authorized tools to the "
                "LLM, executes tool calls, retries a known LLM reliability quirk, and degrades "
                "gracefully rather than crashing a turn."],
    ["`mcp_server/`", "The MCP-shaped tool registry, the Zoho People API client, and the one choke "
                "point every tool call passes through for authorization and error sanitization."],
    ["`hr/`", "The dashboard's REST API, the leave-policy accrual engine, the computed-on-read "
                "notification feed, and the admin audit trail."],
    ["`rag_chain.py` / `retriever.py`", "Builds the LLM client for whichever provider is active, "
                "and wraps Pinecone similarity/MMR search."],
    ["`db.py`", "Postgres connection pool and idempotent schema bootstrap."],
    ["Frontend (`frontend/src/`)", "The chat interface and the full HR portal."],
], trailing_space=False)

h2(doc, "3.3 External Services")
add_table(doc, ["Service", "Role"], [
    ["LLM provider (Groq / Cerebras / local Ollama)", "Generates the agent's replies and decides "
                "which tools to call — selectable via environment flags with no code change."],
    ["Pinecone", "Hosts the vector index for document retrieval, and the embedding model itself."],
    ["Zoho People / Zoho Accounts", "Source of truth for employee data, leave, attendance, and "
                "OAuth-based identity."],
    ["Postgres", "Durable storage for everything that must survive a restart."],
], trailing_space=False)

doc.add_page_break()

# ------------------------------------------------------------ 4. TECH STACK
h1(doc, "4. Technology Stack")

h2(doc, "4.1 Backend (Python 3.11)")
add_table(doc, ["Component", "Purpose"], [
    ["FastAPI + Uvicorn", "Web framework and ASGI server."],
    ["LangChain (core, community, groq, cerebras, ollama, pinecone)", "LLM/tool-calling and "
                "retriever orchestration across every supported provider."],
    ["Pinecone client", "Vector database; also hosts the embedding model."],
    ["spaCy", "Rule-based sentence-boundary detection for document chunking."],
    ["PyMuPDF, python-docx, BeautifulSoup4", "Per-file-type text extraction."],
    ["PyJWT / cryptography (Fernet) / bcrypt", "Signed sessions, at-rest token encryption, and "
                "internal-login password hashing, respectively."],
    ["httpx", "Async HTTP client for Zoho API calls."],
    ["asyncpg", "Postgres driver — no ORM; idempotent DDL run at startup."],
    ["Pydantic", "Request/response validation."],
    ["pytest + pytest-asyncio", "The automated test suite (dev-only)."],
], trailing_space=False)

h2(doc, "4.2 Frontend (React 18 + TypeScript)")
add_table(doc, ["Component", "Purpose"], [
    ["Vite 6", "Build tool and dev server."],
    ["Tailwind CSS v4 + shadcn/ui + Radix", "Styling and component primitives."],
    ["Wouter", "Lightweight client-side routing."],
    ["TanStack Query", "Server-state/data fetching and caching."],
    ["react-markdown + remark-gfm/breaks", "Safely renders AI responses, including in-app "
                "navigation links."],
    ["react-hook-form + zod", "HR portal form validation."],
    ["recharts", "HR analytics charts."],
    ["cmdk", "The command palette (Ctrl/Cmd+K)."],
], trailing_space=False)

h2(doc, "4.3 Infrastructure")
bullets(doc, [
    "**Docker** — multi-stage build (Node stage builds the frontend, Python stage runs and serves "
    "everything from one image).",
    "**Postgres** — persistence for every durable store listed in Section 3.",
    "**Render** — current hosting provider, deployed via a one-step Blueprint (`render.yaml`).",
])

doc.add_page_break()

# ------------------------------------------------------------ 5. HOW IT WORKS
h1(doc, "5. How It Works")

h2(doc, "5.1 Document Ingestion")
numbered(doc, [
    "An admin uploads one or more files via the dashboard's upload panel.",
    "Text is extracted per file type (PyMuPDF for PDF, python-docx for DOCX, BeautifulSoup for "
    "HTML, direct read for TXT/MD).",
    "A blank spaCy pipeline (sentencizer only) splits the text into whole sentences, grouped into "
    "chunks with a small overlap so context isn't lost at a boundary.",
    "Each chunk is embedded via Pinecone's Inference API and upserted into the Pinecone index.",
])

h2(doc, "5.2 Authentication")
numbered(doc, [
    "The user clicks sign in, which redirects to Zoho's own OAuth consent screen.",
    "Zoho redirects back with an authorization code; the backend exchanges it for tokens and "
    "fetches the verified profile (ZUID, email, name).",
    "The email is checked against a server-side admin allowlist to resolve the role — the only "
    "thing that determines admin vs. employee access.",
    "The backend issues its own signed session cookie. Zoho's own tokens are encrypted and stored "
    "server-side only, cached in memory and written through to Postgres.",
])

h2(doc, "5.3 Answering a Question — the Agent Loop")
p(doc, "Earlier design iterations used a rule-based classifier and a fixed set of response templates, "
       "specifically so the LLM never saw raw employee data — but that traded away real language "
       "understanding, and any phrasing the rule layer hadn't anticipated fell through to a generic "
       "\u201cI'm not sure what you're asking.\u201d The current design makes the opposite, deliberate "
       "tradeoff: a real tool-calling agent decides what to do from genuine understanding of the "
       "message, and composes its reply directly from tool results.")
numbered(doc, [
    "The backend builds the list of tools this session is authorized for, plus a document-search "
    "tool, and hands the model the conversation.",
    "If the model calls a tool, the tool layer executes it — re-checking authorization regardless "
    "of what was offered, resolving the caller's own identity server-side.",
    "Tool errors are sanitized before the model ever sees them.",
    "The tool's result is fed back to the model, which composes the final reply — including "
    "calling more than one tool in a single turn for a compound question.",
    "A hard iteration cap forces a plain text reply if the model tries to loop indefinitely.",
    "One structured log line is recorded per turn — never the question text, the answer, or any "
    "tool result value.",
])
note(doc, "Rollback valve", "an environment flag exists to bypass the agent entirely for a plain "
     "document-search/general-chat split with no tool access, if that data-handling profile is ever "
     "needed instead.")

h2(doc, "5.4 The HR Portal")
p(doc, "The dashboard's REST endpoints and the chat agent's tools are two doors into the exact same "
       "handler functions. Notable design points:")
bullets(doc, [
    "A leave request submitted via chat is still just **Pending** — it needs the same manager/HR "
    "approval as one submitted from the dashboard.",
    "Approvals are available to the admin role **or** anyone the synced org chart currently lists "
    "as someone else's manager, resolved live against the directory cache.",
    "Notifications are computed fresh on every read — there is no push infrastructure or "
    "background scheduler.",
    "Every write endpoint re-checks record ownership on the server, not just role.",
])

h2(doc, "5.5 Sample Dashboard Visualizations")
p(doc, "The illustrations below show the shape of the admin HR Analytics dashboard's charts — built "
       "with example data for this document, not a real employee's records.")
add_chart(doc, os.path.join(CHART_DIR, "leave_balance_chart.png"),
          "Figure 1 — Leave balance by type, the same view shown to an employee in chat or on the Leave page.")
add_chart(doc, os.path.join(CHART_DIR, "headcount_chart.png"),
          "Figure 2 — Headcount by department, from the admin-only HR Analytics page.")

doc.add_page_break()

# ------------------------------------------------------------ 6. ROLES
h1(doc, "6. Roles & Authorization")
p(doc, "Every user authenticates via real Zoho OAuth, or an optional internal email/password login "
       "tied to a Zoho-synced directory record. Role is resolved entirely server-side.")

add_table(doc, ["Role", "Access"], [
    ["Employee (default)", "Full chat access (company documents + their own Zoho People data), "
                "plus the employee-facing HR portal pages."],
    ["Admin", "Everything an employee can do, plus document management, admin-only chat questions, "
                "and the Approvals, Analytics, Policy Settings, and Audit Log dashboard pages."],
    ["Approver (dynamic, not a stored role)", "True for an admin, or for any employee the synced "
                "org chart currently lists as someone else's manager. Always narrowed to their own "
                "direct reports, enforced on the server."],
], trailing_space=False)
p(doc, "Admin/HR-only tools are gated twice: once when deciding which tools to even offer the agent, "
       "and again at the moment a tool actually executes.")

doc.add_page_break()

# ------------------------------------------------------------ 7. ENVIRONMENT VARIABLES
h1(doc, "7. Environment Variables")
p(doc, "A curated subset of the most consequential settings; see `.env.example` in the repository "
       "for the complete list. Values marked **Secret** should never be committed to source control.")
add_table(doc, ["Variable", "Purpose"], [
    ["`DATABASE_URL`", "**Secret / required.** Postgres connection string backing every durable "
                "store. The app refuses to start without one."],
    ["`SESSION_SECRET_KEY`", "**Secret / required.** Signs the backend's JWT session cookie."],
    ["`TOKEN_ENCRYPTION_KEY`", "**Secret / required.** Fernet key encrypting stored Zoho tokens at "
                "rest."],
    ["`USE_GROQ_API` / `GROQ_API_KEY` / `GROQ_MODEL`", "Enables Groq as the LLM provider."],
    ["`USE_CEREBRAS_API` / `CEREBRAS_API_KEY` / `CEREBRAS_MODEL`", "Enables Cerebras as an "
                "alternate LLM provider, checked before Groq."],
    ["`PINECONE_API_KEY` / `PINECONE_INDEX_NAME`", "**Secret** (key). Vector store credentials and "
                "index name."],
    ["`ZOHO_CLIENT_ID` / `ZOHO_CLIENT_SECRET`", "**Secret.** From the app registration in Zoho's "
                "API Console."],
    ["`ZOHO_REDIRECT_URI`", "Must exactly match the redirect URI registered in the API console."],
    ["`ZOHO_ACCOUNTS_BASE_URL` / `ZOHO_PEOPLE_BASE_URL`", "The org's Zoho data-center hosts."],
    ["`ZOHO_SCOPES`", "OAuth scopes requested at login, including the write scopes leave/attendance "
                "actions need."],
    ["`ADMIN_EMAILS`", "Comma-separated Zoho account emails granted the admin role."],
    ["`ENABLE_INTELLIGENT_ROUTING`", "Rollback valve — `false` reverts to a plain RAG/general-chat "
                "split with no tool access."],
    ["`ENABLE_INTERNAL_LOGIN`", "Enables the chatbot-only email/password login path."],
    ["`ZOHO_ADMIN_REFRESH_TOKEN`", "**Secret.** Backs the shared admin connection behind internal "
                "login."],
    ["`FRONTEND_URL`", "Where the OAuth callback and logout send the browser back to."],
], trailing_space=False)

doc.add_page_break()

# ------------------------------------------------------------ 8. LOCAL DEVELOPMENT
h1(doc, "8. Local Development")

h2(doc, "8.1 Backend")
code_block(doc,
    "cd Zensark_chatbot\n"
    "python -m venv .venv\n"
    ".venv\\Scripts\\activate          # Windows\n"
    "pip install -r requirements.txt\n"
    "copy .env.example .env\n"
    "# fill in .env: LLM/vector-store API keys, Zoho app credentials,\n"
    "# generated SESSION_SECRET_KEY / TOKEN_ENCRYPTION_KEY, and a\n"
    "# reachable DATABASE_URL (e.g. a local Postgres via Docker)\n"
    "uvicorn backend.api:app --reload --port 8000"
)
p(doc, "API docs (Swagger UI) are available at `http://localhost:8000/docs` once running.")

h2(doc, "8.2 Frontend")
code_block(doc, "cd Zensark_chatbot/frontend\nnpm install\nnpm run dev")
p(doc, "Runs on `http://localhost:5173` by default.")

h2(doc, "8.3 Ingesting Documents via CLI")
code_block(doc, "python backend/ingest.py --docs-dir data/documents\n# add --reset to rebuild the Pinecone index from scratch")

doc.add_page_break()

# ------------------------------------------------------------ 9. DEPLOYMENT
h1(doc, "9. Deployment")

h2(doc, "9.1 Current Hosting")
p(doc, "The application deploys as a single Docker image to Render, provisioned in one pass via a "
       "Render Blueprint (`render.yaml`), which creates the web service and a Postgres database "
       "together with the connection string wired automatically between them.")
numbered(doc, [
    "Push the repository to GitHub and connect that account to Render.",
    "Render dashboard \u2192 New \u2192 Blueprint \u2192 select the repository.",
    "Apply the Blueprint — Render builds the image and provisions the database.",
    "Fill in the secrets the Blueprint deliberately leaves blank, directly in Render's Environment "
    "tab (Blueprints never auto-fill secrets).",
    "Set the frontend URL and Zoho redirect URI to the assigned public URL once known, and "
    "register that same redirect URI in Zoho's API Console.",
    "Confirm login and a basic chat exchange work end-to-end on the live URL.",
])

h2(doc, "9.2 A Known Limitation and a Lower-Risk Fix")
p(doc, "Render's free Postgres tier expires after 30 days of inactivity unless upgraded to a paid "
       "plan. Because the database connection is a single, portable environment variable rather than "
       "anything Render-specific, this can be resolved without migrating the whole application: point "
       "it at a provider with a genuinely permanent free tier (e.g. Neon or Supabase), while keeping "
       "Render for compute.")
note(doc, "If moving off Render's compute entirely is ever desired", "Google Cloud Run is the "
     "strongest currently-available free alternative for this workload, and runs the existing "
     "Dockerfile as-is with no rewrite.")

doc.add_page_break()

# ------------------------------------------------------------ 10. TESTING
h1(doc, "10. Testing")
p(doc, "The backend ships an automated test suite covering the agent loop's control flow, tool "
       "authorization and IDOR-prevention, integration checks against the real FastAPI app, internal "
       "login, and every Postgres-backed store — run without needing a live database, Zoho "
       "connection, or LLM provider, since every external dependency is faked at the boundary the "
       "code actually calls through.")
bullets(doc, [
    "**Agent loop** — a tool call is executed and its result fed back for a final reply; an "
    "employee session is never offered admin-only tools; the iteration cap forces a final reply "
    "instead of looping forever; a known LLM reliability quirk is retried and degrades gracefully "
    "if every retry is exhausted; a hallucinated tool name is recovered from instead of crashing.",
    "**Tool authorization & IDOR-prevention** — own-identity resolution, admin-vs-manager scoping "
    "at both the list and per-record level, lenient date/time parsing, and correct required-role "
    "gating for every tool.",
    "**Integration checks** — every protected endpoint correctly rejects an unauthenticated "
    "request; manager-vs-admin dashboard scoping end-to-end; an uncaught agent error never reaches "
    "the chat endpoints as raw exception text.",
    "**Internal login & persistence** — account claim/verification, directory sync, accrual-policy "
    "math, and write-through/hydrate behavior for every Postgres-backed store.",
])
code_block(doc, "pip install -r requirements-dev.txt\npytest")

doc.add_page_break()

# ------------------------------------------------------------ 11. API REFERENCE
h1(doc, "11. API Reference")
p(doc, "A representative selection of endpoints; every endpoint requires an authenticated session "
       "unless noted otherwise.")

h2(doc, "11.1 Chat & Session")
add_table(doc, ["Method", "Path", "Description"], [
    ["GET", "`/status`", "Health check and vector-store stats."],
    ["POST", "`/chat`", "Ask a question; routed automatically by the agent."],
    ["POST", "`/chat/stream`", "Same, streamed as Server-Sent Events."],
    ["GET", "`/history/{session_id}`", "Get a session's conversation history."],
    ["POST", "`/new-session`", "Create a new session ID."],
], trailing_space=False)

h2(doc, "11.2 Authentication")
add_table(doc, ["Method", "Path", "Description"], [
    ["GET", "`/auth/login`", "Redirect to Zoho for authentication."],
    ["GET", "`/auth/callback`", "Zoho redirects back here with an authorization code."],
    ["GET", "`/auth/me`", "Current session's identity (401 if signed out)."],
    ["POST", "`/auth/internal/claim`", "First-time chatbot-only password setup."],
    ["POST", "`/auth/internal/login`", "Sign in with the internal email/password."],
], trailing_space=False)

h2(doc, "11.3 HR Portal")
add_table(doc, ["Method", "Path", "Description"], [
    ["GET", "`/hr/leave/balance`", "Own leave balance, joined with the accrual/entitlement policy."],
    ["POST", "`/hr/leave/apply`", "Submit a new leave request."],
    ["POST", "`/hr/leave/{record_id}/cancel`", "Cancel a pending leave request (ownership-checked)."],
    ["GET", "`/hr/directory`", "Org directory — open to any signed-in employee."],
    ["POST", "`/hr/attendance/regularize`", "Submit an attendance-regularization request."],
    ["GET", "`/hr/notifications`", "Computed-on-read notification feed."],
    ["GET", "`/hr/admin/leave-requests`", "Admin, or a direct reporting manager, only."],
    ["POST", "`/hr/admin/leave-requests/{id}/approve`", "Approve a leave request."],
    ["GET", "`/hr/admin/analytics`", "Admin only — headcount and org-wide leave summary."],
    ["GET", "`/hr/admin/audit-log`", "Admin only — recent admin actions."],
    ["GET", "`/hr/admin/zoho-connection-health`", "Admin only — live status of the shared Zoho "
                "connection."],
], trailing_space=False)

doc.add_page_break()

# ------------------------------------------------------------ 12. LIMITATIONS
h1(doc, "12. Known Limitations & Security Notes")
p(doc, "A candid account of open gaps, in rough order of significance. Several of these are "
       "deliberate, documented tradeoffs rather than oversights.")

h2(doc, "12.1 Requires the Project Owner's Own Action")
note(doc, "Zoho write scope", "the first real attempt to write to Zoho (apply for leave) fails with "
     "Zoho's own error \u201cInvalid OAuth Scope.\u201d The shared admin connection's refresh token "
     "predates the write scopes being added, and a Zoho refresh token's granted scopes are fixed at "
     "issuance — editing the configured scope list afterward does not retroactively widen an "
     "already-issued token. Fixing this requires generating a brand-new refresh token via Zoho's own "
     "console with the write scopes included.")
note(doc, "Account provisioning isn't domain-checked", "any Zoho account that completes the OAuth "
     "consent screen is granted the employee role and full chat access — role resolution only "
     "decides admin vs. employee, not whether the account belongs to this organization at all.")

h2(doc, "12.2 Deliberate Trade-offs")
bullets(doc, [
    "**Employee data now reaches the LLM provider, by deliberate choice**, in exchange for genuine "
    "natural-language understanding. A rollback flag reverts to the old, tool-free behavior if "
    "that data-handling profile is ever required.",
    "**No way yet for an admin/manager to apply for leave on behalf of another employee via chat** "
    "— every self-service write tool always resolves the caller's own identity, by design.",
    "**Conversation memory is in-memory only**, not persisted and not shared across multiple "
    "backend instances.",
])

h2(doc, "12.3 Operational Notes")
bullets(doc, [
    "Several Zoho People write endpoints are best-effort implementations against an incompletely-"
    "documented API surface — smoke-test these against a live org before relying on them.",
    "A known LLM tool-calling reliability quirk is retried automatically and degrades to a plain, "
    "honest reply rather than surfacing a raw error if every retry is exhausted.",
    "No rate limiting or per-user quotas exist on the chat or document-upload endpoints.",
    "Notifications are computed on read with no push delivery — no email/Slack integration.",
    "The employee directory can be briefly stale between sync intervals.",
])

doc.add_page_break()

# ------------------------------------------------------------ 13. GLOSSARY
h1(doc, "13. Glossary")
add_table(doc, ["Term", "Meaning"], [
    ["Agent", "The LLM-driven decision loop that chooses which tool(s) to call and composes the "
                "final reply, rather than a fixed rule-based classifier."],
    ["Tool", "A single, narrowly-scoped backend capability the agent can call, modeled after the "
                "Model Context Protocol's tool shape."],
    ["MCP", "Model Context Protocol — the tool-definition shape this application's tool layer "
                "follows, even though tools currently execute in-process rather than over a real "
                "MCP network transport."],
    ["RAG", "Retrieval-Augmented Generation — answering a question by first retrieving relevant "
                "indexed document chunks, then generating a response grounded in them."],
    ["IDOR", "Insecure Direct Object Reference — accessing or modifying another user's data by "
                "supplying a different identifier. Identity here is always resolved from the "
                "session, never from a caller-supplied value."],
    ["Approver", "A dynamic (not stored) authorization check: true for an admin, or for any "
                "employee the live org chart lists as someone else's manager."],
    ["Cache-aside", "A persistence pattern where reads are served from an in-memory cache and only "
                "writes go through the database, which also hydrates the cache at startup."],
], trailing_space=False)

doc.save(OUT_PATH)
print(f"Saved: {OUT_PATH}")
