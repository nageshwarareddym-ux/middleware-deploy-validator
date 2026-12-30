"""Portable self-contained reports; escape all user-provided text."""
import csv
import html
import io
import json

from .checks import summary


def selected(change,attempt_id=None):
    if not change: raise ValueError("Change not found.")
    if attempt_id is None: return change["attempts"][0] if change["attempts"] else None
    for a in change["attempts"]:
        if a["id"]==attempt_id: return a
    raise ValueError("Attempt not found in the latest 50 attempts.")


def baseline_rows(change):
    pre=change["pre"]
    rows=[{"target":n["name"],"check":c["title"],"pre":c,"post":None,"delta_ms":None,"detail":c["detail"],"status":c["status"]} for n in pre["targets"] for c in n["checks"]]
    if pre["artifact"]:
        c=pre["artifact"];rows.append({"target":"Artifact","check":c["title"],"pre":c,"post":None,"delta_ms":None,"detail":c["detail"],"status":c["status"]})
    return rows


def payload(change,attempt_id=None):
    a=selected(change,attempt_id)
    return {"change_id":change["change_id"],"profile":change["profile"],"synthetic":change["synthetic"],
            "pre":change["pre"],"attempt":a,"status":a["comparison"]["status"] if a else "baseline" if summary(change["pre"])["status"]=="pass" else "fail"}


def rows(change,attempt_id=None):
    a=selected(change,attempt_id)
    return a["comparison"]["rows"] if a else baseline_rows(change)


def cell(r):
    if not r: return "—"
    return r["status"].upper()+": "+r["detail"]+(f" ({r['latency_ms']} ms)" if r.get("latency_ms") is not None else "")


def csv_report(change,attempt_id=None):
    data=payload(change,attempt_id); out=io.StringIO(newline="")
    def safe(v):
        s="" if v is None else str(v)
        return "'"+s if s.lstrip().startswith(("=","+","-","@")) or s.startswith(("\t","\r","\n")) else s
    writer=csv.writer(out)
    writer.writerow(["change_id","application","environment","synthetic","attempt","target","check","pre","post","latency_delta_ms","status","detail"])
    for row in rows(change,attempt_id):
        writer.writerow([safe(x) for x in (data["change_id"],data["profile"]["name"],data["profile"]["environment"],data["synthetic"],data["attempt"]["id"] if data["attempt"] else None,row["target"],row["check"],cell(row["pre"]),cell(row["post"]),row["delta_ms"],row["status"],row["detail"])])
    return out.getvalue()


def html_report(change,attempt_id=None):
    d=payload(change,attempt_id); e=lambda x:html.escape(str(x),quote=True)
    a=d["attempt"]
    status=d["status"].upper()
    content=[]
    for r in rows(change,attempt_id):
        content.append("<tr>"+''.join(f"<td>{e(x)}</td>" for x in (r["target"],r["check"],cell(r["pre"]),cell(r["post"]),r["detail"]))+f'<td class="{e(r["status"])}">{e(r["status"].upper())}</td></tr>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Validation report – {e(d['change_id'])}</title><style>
    *{{box-sizing:border-box}}body{{font:15px system-ui,sans-serif;color:#1c2b36;background:#f6f8fa;margin:0;padding:32px}}main{{max-width:1200px;margin:auto;background:white;padding:32px;border:1px solid #d8e2ea;border-radius:10px}}h1{{margin-bottom:8px}}.meta{{color:#526573}}table{{border-collapse:collapse;width:100%;margin-top:24px;font-size:14px}}td,th{{border-bottom:1px solid #d8e2ea;padding:12px;text-align:left;vertical-align:top}}th{{background:#eef3f6}}.pass{{color:#167653;font-weight:700}}.fail{{color:#b12e3b;font-weight:700}}@media(max-width:700px){{body{{padding:4px}}main{{padding:12px}}.scroll{{overflow-x:auto}}}}@media print{{body{{background:white;padding:0}}main{{border:0;padding:0}}tr{{break-inside:avoid}}}}
    </style></head><body><main><h1>{e(d['profile']['name'])} — deployment validation</h1><p class="meta">{e(d['change_id'])} · {e(d['profile']['environment'])} · {'SYNTHETIC DEMO (NOT REAL EVIDENCE)' if d['synthetic'] else 'Captured checks'}</p><h2 class="{e(d['status'])}">{e(status)}</h2><p>Pre: {e(d['pre']['completed_at'])} | Post: {e(a['captured_at'] if a else 'not captured')} | Attempt: {e(a['id'] if a else '—')}</p><div class="scroll"><table><thead><tr><th>Target</th><th>Check</th><th>Pre</th><th>Post</th><th>Result detail</th><th>Status</th></tr></thead><tbody>{''.join(content)}</tbody></table></div><p>Validation is based on the configured read-only checks, not proof of every component or deployment artifact. A failed baseline cannot be overridden by a passing post-check. No deployment or rollback was performed.</p></main></body></html>"""
