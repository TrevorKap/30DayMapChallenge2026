"""Fetch US monthly retail sales by kind of business (NSA, $M) from FRED's keyless CSV endpoint -> data.js (a script, so index.html also opens from file://)."""
import csv, io, json, urllib.request
CATS = {"441":"Motor vehicles & parts","442":"Furniture","443":"Electronics & appliances","444":"Building materials",
 "445":"Food & beverage stores","446":"Health & personal care","447":"Gasoline stations","448":"Clothing",
 "451":"Sporting goods, hobby, books","452":"General merchandise","453":"Miscellaneous","454":"Nonstore retailers",
 "722":"Restaurants & bars"}
START = "2010-01-01"
cols = {}
for k, name in CATS.items():
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id=MRTSSM{k}USN&cosd={START}"
    rows = list(csv.reader(io.StringIO(urllib.request.urlopen(url, timeout=60).read().decode())))[1:]
    cols[name] = {d: float(v) for d, v in rows if v not in ("", ".")}
months = sorted(set.intersection(*[set(c) for c in cols.values()]))
order = sorted(CATS.values(), key=lambda n: sum(cols[n][m] for m in months))  # low to high mean -> smooth ramp
d = {"months": months, "cats": order, "z": [[round(cols[n][m] / 1000, 3) for m in months] for n in order]}
open("data.js", "w").write("const DATA=" + json.dumps(d, separators=(",", ":")) + ";")
print(len(months), months[0], months[-1], order)
