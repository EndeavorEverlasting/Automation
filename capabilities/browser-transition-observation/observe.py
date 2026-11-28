#!/usr/bin/env python3
"""Bounded, read-only control lifecycle observation for an explicitly bound tab."""
import argparse
import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

CONTRACT = "automation.browser-transition-observation/v1"
ID = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
STATES = {"ABSENT", "HIDDEN", "VISIBLE", "AMBIGUOUS", "DISABLED", "COVERED", "OUT_OF_VIEW"}
# Only allow control identities and state counts out of the page, never page text.
PROBE = r"""({controls, origin, target_url, key}) => {
  if (window.top !== window || location.origin !== origin || location.href !== target_url) return null;
  if (window[key]) return window[key].drain();
  let previous = '', events = [], overflow = false;
  const state = (selector) => {
    const nodes = [...document.querySelectorAll(selector)];
    if (!nodes.length) return 'ABSENT';
    const visible = nodes.filter(el => {
      const r = el.getBoundingClientRect(), s = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.visibility === 'visible' &&
        s.display !== 'none' && Number(s.opacity) > 0 &&
        !el.closest('[hidden],[inert],[aria-hidden="true"]') &&
        (!el.checkVisibility || el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
    });
    if (!visible.length) return 'HIDDEN';
    if (visible.length !== 1) return 'AMBIGUOUS';
    const el = visible[0], r = el.getBoundingClientRect();
    if (el.matches(':disabled,[aria-disabled="true"]')) return 'DISABLED';
    const x = r.left + r.width/2, y = r.top + r.height/2;
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return 'OUT_OF_VIEW';
    const hit = document.elementFromPoint(x,y);
    if (!hit || (hit !== el && !el.contains(hit))) return 'COVERED';
    return 'VISIBLE';
  };
  const sample = () => {
    if (location.href !== target_url) { window[key]?.stop(); return; }
    try {
      const states = Object.fromEntries(controls.map(c => [c.id,state(c.selector)]));
      const signature = JSON.stringify(states);
      if (signature !== previous) {
        if (events.length >= 256) { events.shift(); overflow = true; }
        events.push({t_ms: Math.round(performance.now()), states});
        previous = signature;
      }
    } catch { overflow = true; }
  };
  const observer = new MutationObserver(sample);
  observer.observe(document, {subtree:true, childList:true, attributes:true, characterData:true});
  const interval = setInterval(sample,50);
  window[key] = {drain: () => {sample(); const result={events,overflow};events=[];return result;},
    stop: () => {observer.disconnect();clearInterval(interval);delete window[key];}};
  sample();
  return window[key]?.drain() ?? null;
}"""

def validate_config(c):
    if not isinstance(c,dict) or set(c) != {"origin","target_url","controls","duration_seconds"}:
        raise ValueError("INVALID_CONFIG")
    if not isinstance(c["target_url"],str) or not isinstance(c["origin"],str):
        raise ValueError("INVALID_TARGET")
    u = urlsplit(c["target_url"])
    if (u.scheme != "https" and not (u.scheme == "http" and u.hostname in {"127.0.0.1","localhost","::1"})) or not u.hostname or u.username or u.password:
        raise ValueError("INVALID_TARGET")
    if c["origin"] != f"{u.scheme}://{u.netloc}":
        raise ValueError("ORIGIN_MISMATCH")
    if type(c["duration_seconds"]) is not int or not 1 <= c["duration_seconds"] <= 60:
        raise ValueError("INVALID_DURATION")
    controls = c["controls"]
    if not isinstance(controls,list) or not 1 <= len(controls) <= 20:
        raise ValueError("INVALID_CONTROLS")
    ids = set()
    for x in controls:
        if (not isinstance(x,dict) or set(x) != {"id","selector"} or not isinstance(x["id"],str)
            or not ID.fullmatch(x["id"]) or x["id"] in ids or not isinstance(x["selector"],str)
            or not 1 <= len(x["selector"]) <= 500):
            raise ValueError("INVALID_CONTROL")
        ids.add(x["id"])
    return c

def summarize(events, ids):
    history = {k: [] for k in ids}
    for event in events:
        states = event["states"]
        if set(states) != set(ids) or any(v not in STATES for v in states.values()):
            raise ValueError("INVALID_OBSERVATION")
        for k,v in states.items():
            if not history[k] or history[k][-1] != v:
                history[k].append(v)
    return {k: {"history":v, "last":v[-1] if v else "UNKNOWN",
                "lost_after_visible":any(x != "VISIBLE" for x in v[v.index("VISIBLE")+1:]) if "VISIBLE" in v else False}
            for k,v in history.items()}

def config_digest(config):
    return hashlib.sha256(json.dumps(config,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def watch(config, endpoint):
    c = validate_config(config)
    ep = urlsplit(endpoint)
    if ep.scheme != "http" or ep.hostname not in {"localhost","127.0.0.1","::1"} or ep.username or ep.password or ep.path not in {"","/"} or ep.query or ep.fragment:
        raise ValueError("NONLOCAL_ENDPOINT")
    from playwright.sync_api import sync_playwright
    events, complete, navigations, gaps = [], True, 0, 0
    key = "__automation_observe_" + secrets.token_hex(16)
    args = {"controls":c["controls"], "origin":c["origin"], "target_url":c["target_url"], "key":key}
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(endpoint, timeout=5000)
        pages = [page for ctx in browser.contexts for page in ctx.pages if page.url == c["target_url"]]
        if len(pages) != 1:
            raise ValueError("EXACT_TAB_NOT_UNIQUE")
        page = pages[0]
        # The operator may reload the target while observation is armed. Capture
        # starts at document initialization, not after the final render.
        def on_nav(frame):
            nonlocal navigations
            if frame == page.main_frame:
                navigations += 1
        page.on("framenavigated",on_nav)
        # Playwright init scripts cannot be removed on an attached page. Use a
        # CDP session scoped to this exact target and remove the script on exit.
        cdp = page.context.new_cdp_session(page)
        src = "(" + PROBE + ")(" + json.dumps(args) + ");"
        # Initial call drains one event; put it back for the polling consumer.
        src = "(() => {const r = " + src.rstrip(";") + ";if(r){const o=window[" + json.dumps(key) + "];const old=o.drain;let first=r;o.drain=()=>{const x=old();if(first){x.events=[...first.events,...x.events];x.overflow ||= first.overflow;first=null;}return x;};}})();"
        token = cdp.send("Page.addScriptToEvaluateOnNewDocument",{"source":src})["identifier"]
        start = time.monotonic()
        try:
            while time.monotonic()-start < c["duration_seconds"]:
                if page.is_closed() or page.url != c["target_url"]:
                    complete = False
                    break
                try:
                    batch = page.evaluate(PROBE,args)
                except Exception:
                    gaps += 1
                    complete = False
                    page.wait_for_timeout(50)
                    continue
                if batch is None:
                    complete = False
                    break
                if not isinstance(batch,dict) or type(batch.get("overflow")) is not bool or not isinstance(batch.get("events"),list):
                    complete = False
                    break
                complete = complete and not batch["overflow"]
                for e in batch["events"]:
                    if (not isinstance(e,dict) or type(e.get("t_ms")) is not int or not 0 <= e["t_ms"] <= 2**53-1
                        or not isinstance(e.get("states"),dict) or set(e["states"]) != {x["id"] for x in c["controls"]}
                        or any(not isinstance(v,str) or v not in STATES for v in e["states"].values())):
                        complete = False
                        continue
                    if len(events) >= 2048:
                        complete = False
                        break
                    events.append({"document_t_ms":e["t_ms"],"navigation":navigations,"states":e["states"]})
                page.wait_for_timeout(50)
        finally:
            try:
                cdp.send("Page.removeScriptToEvaluateOnNewDocument",{"identifier":token})
                if not page.is_closed() and page.url == c["target_url"]:
                    page.evaluate("(key)=>window[key]?.stop()",key)
                cdp.detach()
            except Exception:
                complete = False
            # Do not close the attached browser or any tabs.
    ids = [x["id"] for x in c["controls"]]
    return {"schema":CONTRACT,"status":"OBSERVED" if complete and events else "INCOMPLETE",
            "origin_sha256":hashlib.sha256(c["origin"].encode()).hexdigest(),
            "config_sha256":config_digest(c),
            "observed_at":datetime.now(timezone.utc).isoformat(),
            "action_authority":"NONE","proof":"LOCAL_BROWSER_OBSERVATION",
            "navigations":navigations,"capture_gaps":gaps,"controls":summarize(events,ids),"events":events}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,required=True)
    parser.add_argument("--endpoint",required=True)
    a=parser.parse_args()
    try:
        result=watch(json.loads(a.config.read_text(encoding="utf-8")),a.endpoint)
    except Exception:
        # Provider exceptions can contain private URLs or page content.
        result={"schema":CONTRACT,"status":"BLOCKED","action_authority":"NONE","reason":"CONFIG_OR_BROWSER_UNAVAILABLE"}
    print(json.dumps(result,sort_keys=True))
    return 0 if result["status"]=="OBSERVED" else 2

if __name__ == "__main__":
    raise SystemExit(main())
