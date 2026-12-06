"""Browser entry point for the local development workspace."""
from html import escape
from urllib.parse import quote

from .library import search


def workspace_page(db, user, query):
    query = query.strip()[:300]
    if query:
        rows = search(db, query)
        items = "".join(
            f'<li><a href="/v1/library/passages/{quote(r["id"])}">{escape(r["title"])}</a>'
            f'<small>{escape(r["locator"])} · {escape(r["transcription_status"])}</small>'
            f'<p>{escape(r["excerpt"])}</p></li>' for r in rows)
        title = "Search results"
        empty = "No matching passages. Try a shorter phrase."
    else:
        rows = db.execute("SELECT title,hash,ids FROM edition ORDER BY title,hash")
        items = "".join(
            f'<li><a href="/v1/library/editions/{quote(r["hash"])}/original">{escape(r["title"])}</a>'
            f'<small>{escape(r["ids"] or "Source index")}</small></li>' for r in rows)
        title = "Source editions"
        empty = "Import the regulatory library to see source editions."
    cases = db.execute("SELECT id,entity,application,start,end FROM assessment WHERE workspace=? ORDER BY rowid DESC",
                       (user["workspace"],))
    case_items = "".join(
        f'<li><a href="/v1/assessments/{quote(r["id"])}">{escape(r["entity"])} · {escape(r["application"])}</a>'
        f'<small>{escape(r["start"])} – {escape(r["end"])}</small></li>' for r in cases)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><title>Compliance workspace</title>
    <style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f8f9f6;color:#162c26;font:16px/1.55 Inter,system-ui,sans-serif}}
    main{{max-width:54rem;margin:auto;padding:2rem clamp(1rem,4vw,3rem) 4rem}}header{{border-bottom:2px solid #215340;padding-bottom:1rem}}
    h1{{font:clamp(2rem,6vw,3.6rem)/1.1 Georgia,serif;margin:.4rem 0 1rem}}h2{{margin:2rem 0 .6rem}}
    a{{color:#155744;text-underline-offset:.2em}}a:focus-visible,button:focus-visible,input:focus-visible{{outline:3px solid #a25300;outline-offset:2px}}
    label,small{{display:block}}small{{color:#495c53}}form div{{display:flex;gap:.5rem;flex-wrap:wrap;margin:.4rem 0}}
    input,button{{min-height:44px;border-radius:4px;font:inherit;padding:.45rem .85rem}}input{{flex:1;min-width:10rem;border:1px solid #66786e}}
    button{{border:0;background:#215340;color:white;cursor:pointer}}ul{{padding:0;list-style:none}}li{{padding:.7rem 0;border-bottom:1px solid #cbd5cd}}p{{margin:.45rem 0}}
    </style></head><body><main><header><small>Local development</small><h1>Compliance workspace</h1>
    <nav aria-label="Workspace"><a href="#library">Regulatory library</a> &nbsp; <a href="/">Assessments</a></nav></header>
    <section id="library"><h2>Regulatory library</h2><form action="/library" method="get"><label for="q">Search passages</label>
    <div><input id="q" name="q" maxlength="300" type="search" value="{escape(query)}" placeholder="e.g. least privilege">
    <button>Search</button></div></form></section><section id="assessments"><h2>Assessments</h2>
    {('<ul>'+case_items+'</ul>') if case_items else '<p>No assessments in this development workspace yet.</p>'}</section>
    <section><h2>{title}</h2>{('<ul>'+items+'</ul>') if items else '<p>'+empty+'</p>'}</section></main></body></html>""".encode()
