"""Fetch BNSF Form 54 reports, embed the narratives, write the static page's data.

    python build.py        # writes data/reports.json and data/vectors.bin

Needs: numpy, onnxruntime, tokenizers, requests.
"""
import json
from pathlib import Path

import numpy as np
import onnxruntime as ort
import requests
from tokenizers import Tokenizer

HERE = Path(__file__).parent
CACHE, DATA = HERE / ".cache", HERE / "data"
API = "https://data.transportation.gov/resource/85tf-25kj.json"
HF = "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/main/"  # MIT license, 34 MB
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
FIELDS = ("reportkey,date,station,stateabbr,statename,subdivision,milepost,accidenttype,"
          "primaryaccidentcause,totaldamagecost,latitude,longitude,narrative,url")


def cached(name, url, **params):
    path = CACHE / name
    if not path.exists():
        CACHE.mkdir(exist_ok=True)
        r = requests.get(url, params=params, timeout=300)
        r.raise_for_status()
        path.write_bytes(r.content)
    return path


def embedder():
    tok = Tokenizer.from_file(str(cached("tokenizer.json", HF + "tokenizer.json")))
    tok.enable_truncation(512)
    sess = ort.InferenceSession(str(cached("model_quantized.onnx", HF + "onnx/model_quantized.onnx")),
                                providers=["CPUExecutionProvider"])
    names = {i.name for i in sess.get_inputs()}

    # one text per call: the int8 model's output shifts with batch padding, and the browser sends one
    def embed(text):
        e = tok.encode(text)
        feed = {"input_ids": e.ids, "attention_mask": e.attention_mask, "token_type_ids": e.type_ids}
        out = sess.run(None, {k: np.array([v], np.int64) for k, v in feed.items() if k in names})[0]
        v = out[0, 0]  # CLS token
        return v / np.linalg.norm(v)

    return embed


def state_outlines():
    topo = json.loads(cached("states.json", "https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json").read_bytes())
    scale, shift = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = [np.cumsum(a, axis=0) * scale + shift for a in topo["arcs"]]
    ring = lambda ids: np.vstack([arcs[i] if i >= 0 else arcs[~i][::-1] for i in ids])
    return {g["properties"]["name"].upper(): [ring(r) for p in (g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]) for r in p]
            for g in topo["objects"]["states"]["geometries"]}


def fits_state(lon, lat, rings, tolerance_km=25):
    """Inside the filed state, or close enough to its border (river lines, coarse outline)."""
    if not rings:
        return True
    inside, nearest = False, np.inf
    for r in rings:
        (x1, y1), (x2, y2) = r[:-1].T, r[1:].T
        cross = (y1 > lat) != (y2 > lat)
        inside ^= bool((lon < (x2 - x1)[cross] * (lat - y1[cross]) / (y2 - y1)[cross] + x1[cross]).sum() % 2)
        nearest = min(nearest, np.hypot((r[:, 0] - lon) * 0.75, r[:, 1] - lat).min() * 111)
    return inside or nearest <= tolerance_km


def load_reports():
    rows = json.loads(cached("raw.json", API, **{
        "$select": FIELDS,
        "$where": "reportingrailroadcode='BNSF' and year>='2012'",
        "$order": "date,reportkey",
        "$limit": 50000,
    }).read_bytes())
    seen, out, dropped = set(), [], {"duplicate": 0, "no narrative": 0, "bad coordinates": 0, "wrong state": 0}
    states = state_outlines()
    for r in rows:
        text = " ".join(r.get("narrative", "").split())
        lat, lon = float(r.get("latitude") or 0), float(r.get("longitude") or 0)
        if r["reportkey"] in seen:
            dropped["duplicate"] += 1
        elif not text:
            dropped["no narrative"] += 1
        elif not (25 < lat < 52 and -125 < lon < -80):  # BNSF territory, incl. Vancouver BC
            dropped["bad coordinates"] += 1
        elif not fits_state(lon, lat, states.get(r.get("statename"))):
            dropped["wrong state"] += 1
        else:
            seen.add(r["reportkey"])
            out.append({
                "id": r["reportkey"], "date": r["date"][:10],
                "place": f'{r.get("station", "").title()}, {r.get("stateabbr", "")}',
                "sub": r.get("subdivision", "").title(), "mp": r.get("milepost", ""),
                "type": r.get("accidenttype", ""), "cause": r.get("primaryaccidentcause", ""),
                "damage": int(float(r.get("totaldamagecost") or 0)),
                "ll": [round(lon, 5), round(lat, 5)], "text": text,
                "url": r.get("url", {}).get("url", ""),
            })
    return out, len(rows), dropped


def main():
    reports, fetched, dropped = load_reports()
    print(f"{fetched} fetched, {len(reports)} kept, dropped {dropped}")
    embed = embedder()
    vecs = np.array([embed(r["text"]) for r in reports])
    scale = 127 / np.abs(vecs).max()
    q = np.round(vecs * scale).astype(np.int8)
    assert q.shape == (len(reports), 384)
    DATA.mkdir(exist_ok=True)
    q.tofile(DATA / "vectors.bin")
    (DATA / "reports.json").write_text(json.dumps(reports, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {len(reports)} reports, {reports[0]['date']} to {reports[-1]['date']}")


if __name__ == "__main__":
    main()
