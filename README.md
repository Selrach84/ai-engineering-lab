# AI engineering lab

Two small, runnable examples from my work on document search and reporting. Both use invented inputs. The first shows how I test a change to a search engine. The second checks whether two reports can be compared fairly.

## 1. Can a faster search routine return the same results?

I moved the part of a Python search engine that scores matching words into [Blood](retrieval/score.blood). Python still chooses the documents, prepares the data and handles the rest of the search. The example checks two query words against three documents. It scores titles and body text separately and compares both implementations with expected scores calculated by hand.

Run the Python reference from the repository root with Python 3.10 or newer.

```sh
python3 -B retrieval/compare.py
```

For the native comparison, install the Blood compiler with shared-library support. These commands were tested on macOS. Only load a library you built and trust.

```sh
out=$(mktemp -d)
(cd retrieval && blood --db "$out/store" check && blood --db "$out/store" build postings --release --emit cdylib --emit-header "$out/score.h" -o "$out/score.dylib")
python3 -B retrieval/compare.py --library "$out/score.dylib"
```

An invalid range must fail. A fresh call with the original values must then pass. The example checks scoring only. In the larger experiment, some searches were faster, but the slowest answers took longer and both versions made the same factual mistakes. I kept the original engine. This sample does not reproduce the private benchmark.

## 2. Did the campaign improve?

[This Python tool](analytics/visibility.py) compares consecutive 28-day periods for search results, Facebook reach and YouTube views. It keeps each page, search term and account separate. A missing inquiry count stays unknown. A recorded zero stays zero. The tool rejects impossible values such as 301 clicks from 300 impressions.

```sh
python3 -B -m unittest discover -s analytics -v
python3 -B analytics/visibility.py --template search
python3 -B analytics/visibility.py --template social
```

Try a fictitious example. Clicks rise from 10 to 30, while the click-through rate moves from 5% to 10%.

```sh
out=$(mktemp -d)
cat > "$out/search.csv" <<'CSV'
brand,segment,start,end,property,page,query,impressions,clicks,position
demo,ph-web,2025-01-01,2025-01-28,demo.example,/visit,Travel question,200,10,8.1
demo,ph-web,2025-01-29,2025-02-25,demo.example,/visit,Travel question,300,30,6.6
CSV
python3 -B analytics/visibility.py --search "$out/search.csv"
```

These measurements show what changed. They cannot establish why. See the [tests](analytics/test_visibility.py) for missing data, threshold checks, mixed channels and duplicate rows. Keep real exports and reports private.
