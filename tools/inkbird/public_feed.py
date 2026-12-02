"""Opt-in public aggregate feed; credentials and device identifiers stay local."""
import datetime as dt
import json
import os
import urllib.request
from extensions import atomic_json

def payload(c, now, zone):
    # Use only hourly buckets; keep a rolling 30 days, not individual timestamps.
    end=int(now.timestamp())//3600*3600
    rows=c.execute("SELECT (ts/3600)*3600 AS bucket,COUNT(*),MIN(temp),MAX(temp),AVG(temp),MIN(humidity),MAX(humidity),AVG(humidity) FROM readings WHERE ts>=? GROUP BY bucket ORDER BY bucket",(end-30*86400,)).fetchall()
    return {"schema":1,"model":"IBS-TH2 Plus","interval":"hourly aggregates","updated_hour_utc":dt.datetime.fromtimestamp(end,dt.timezone.utc).isoformat(),"hours":[{"hour_utc":dt.datetime.fromtimestamp(b,dt.timezone.utc).isoformat(),"samples":n,"temp_c":{"min":round(lo,2),"max":round(hi,2),"mean":round(avg,2)},"humidity_pct":{"min":round(hl,2),"max":round(hh,2),"mean":round(ha,2)}} for b,n,lo,hi,avg,hl,hh,ha in rows]}

def publish(c,root,config,now,zone):
    cfg=config.get("public_gist",{})
    if cfg.get("enabled") is not True:
        return None
    data=payload(c,now,zone)
    if not data["hours"]:
        return None
    receipt=root/"public-feed.json"
    prev=json.loads(receipt.read_text()) if receipt.exists() else {}
    if prev.get("hour")==data["updated_hour_utc"]:
        return prev.get("url")
    token=cfg["token"]
    gist=prev.get("id")
    if gist and (not isinstance(gist,str) or not gist.isalnum()):
        raise ValueError("Invalid gist identifier")
    body={"description":"Inkbird hourly environmental aggregates","files":{"inkbird.json":{"content":json.dumps(data,separators=(",",":"))}}}
    if not gist:
        body["public"]=True
    req=urllib.request.Request("https://api.github.com/gists"+("/"+gist if gist else ""),data=json.dumps(body).encode(),method="PATCH" if gist else "POST",headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","Content-Type":"application/json","User-Agent":"DadLAN-Inkbird","X-GitHub-Api-Version":"2022-11-28"})
    with urllib.request.urlopen(req,timeout=20) as response:
        result=json.load(response)
    if not result.get("public") or not result.get("id"):
        raise ValueError("Public gist not confirmed")
    result_id=result["id"]
    owner=result["owner"]["login"]
    url="https://gist.githubusercontent.com/"+owner+"/"+result_id+"/raw/inkbird.json"
    atomic_json(receipt,{"id":result_id,"url":url,"page":result["html_url"],"hour":data["updated_hour_utc"]})
    return url
