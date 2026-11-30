# PBRS Data Collector — Bangladeshi PC Parts Scraper

Scrapes CPU, motherboard, GPU, RAM, PSU, storage, case, and CPU cooler
listings from **Star Tech Ltd** (`startech.com.bd`) — the largest PC
component retailer in Bangladesh — and turns them into ML-ready CSVs for
the PBRS (PC Build Recommendation System) v1 project.

This is the data-collection half of PBRS v1. It doesn't train anything —
it produces the clean, structured CSVs that your hybrid rules engine +
ML scoring layer will consume.

---

## 1. Why Star Tech, and an honest note on scope

Star Tech was chosen as the first source because its category pages are
public, unauthenticated, consistently structured, and it's genuinely the
largest catalog in the BD market — one source gets you real coverage
fast. The code is written so a second source (Techland BD, Ryans, Skyland,
PC House, ...) is a matter of adding a new scraper module, not rewriting
the pipeline (see §6).

**One thing to verify before your first big run:** I designed the HTML
selectors around Star Tech's actual page structure (confirmed by fetching
live category and product pages while building this), anchored on the
most structurally stable elements (`<h4><a>` product titles, Open Graph
`<meta property="product:...">` tags, and the "Specification" tab). These
are far less likely to break than a scraper hard-coded to one CSS class,
but retail sites do redesign occasionally. Run this first:

```bash
python main.py --category cpu --max-pages 1
```

and open `data/raw/cpu_raw.csv`. If most rows have prices, brands, and a
populated `spec_raw_json`, you're good. If something looks off, run
`python main.py --category cpu --debug-html`, open the saved HTML in a
browser, and adjust the selectors described in the docstring at the top
of `startech_scraper.py`.

---

## 2. Setup

```bash
pip install -r requirements.txt
```

## 3. Usage

```bash
# One category, quick test
python main.py --category cpu --max-pages 2

# Everything (all 9 categories), full detail-page specs — slow, thorough
python main.py --category all

# Faster pass without visiting each product's detail page
# (you lose the full specification table, keep listing bullets + price)
python main.py --category gpu --no-details

# Turn raw scraped CSVs into ML-ready processed CSVs
python feature_engineering.py
```

Output layout:

```
data/
├── raw/                    # one row per product, mostly untouched text
│   ├── cpu_raw.csv
│   ├── motherboard_raw.csv
│   └── ...
├── processed/               # clean, typed, ML-ready
│   ├── cpu_processed.csv
│   ├── motherboard_processed.csv
│   ├── ...
│   └── all_parts.csv        # every category stacked together
└── benchmark_reference.csv  # seed performance-tier lookup (see §5)
```

**Be polite to the server.** `config.py` defaults to an ~1.8s delay
between requests. A full `--category all` run with details on visits
roughly 700-900 pages given Star Tech's current catalog size, so budget
30-45 minutes. Don't drop the delay much lower — this is someone else's
production server, and Star Tech is a real business, not a scraping
sandbox.

---

## 4. Schema — what's collected and why

Every category shares these raw fields, then gets category-specific
parsed columns after `feature_engineering.py` runs.

**Shared (all categories):** `name`, `brand`, `price_bdt`,
`regular_price_bdt`, `availability`, `product_url`, `image_url`,
`component_type`, `source_site`.

`price_bdt` and `regular_price_bdt` are kept separate deliberately —
Star Tech very often lists a discounted "cash price" alongside the
regular price. For a *budget-constrained* recommender, the price the
person will actually pay (`price_bdt`) is what should drive the
budget-fit logic; `regular_price_bdt` is useful context (e.g. "is this
a good deal right now") but shouldn't be the number your rules engine
filters on.

| Category | Parsed columns | Why these, for a build recommender |
|---|---|---|
| **CPU** | `brand`, `series`, `generation`, `socket`, `cores`, `threads`, `base_clock_ghz`, `boost_clock_ghz`, `l2_cache_mb`, `l3_cache_mb`, `tdp_w`, `has_igpu`, `memory_type`, `memory_max_speed_mhz` | `socket` + `memory_type` are the two hard compatibility keys your rules engine needs to match CPU↔motherboard and CPU↔RAM. `cores`/`threads`/clocks feed the ML performance-scoring layer. `has_igpu` matters directly for budget builds — a Ryzen "G" or Intel non-F chip can skip a discrete GPU entirely, which is a real budget lever in the BD market. `tdp_w` feeds PSU-sizing rules. |
| **Motherboard** | `brand`, `socket`, `chipset`, `form_factor`, `memory_type`, `memory_slots`, `max_memory_gb`, `pcie_version`, `m2_slots`, `wifi_builtin` | `socket`/`memory_type` mirror the CPU/RAM keys for exact-match compatibility. `form_factor` gates case compatibility. `chipset` is a decent proxy for feature tier (overclocking support, VRM quality) without needing a full VRM database. |
| **GPU** | `brand` (chipset maker), `board_partner`, `model`, `memory_gb`, `memory_type`, `pcie_version`, `tdp_w`, `recommended_psu_w`, `length_mm` | `tdp_w`/`recommended_psu_w` directly drive PSU-sizing rules. `length_mm` (when the retailer lists it) gates case compatibility. `model` is the join key into the benchmark reference table for the ML scoring layer. |
| **PSU** | `wattage`, `efficiency_rating`, `modular_type`, `form_factor` | `wattage` is checked against CPU TDP + GPU TDP (+headroom) in the rules engine — the single most important PSU compatibility rule. `efficiency_rating` is a reasonable quality proxy in the absence of a full reliability database. |
| **RAM** | `memory_type`, `capacity_gb`, `kit_config`, `speed_mhz`, `rgb` | `memory_type` is the hard-compatibility key against CPU/motherboard. `capacity_gb` and `speed_mhz` feed the performance side of the scoring layer. |
| **Storage (SSD/HDD)** | `storage_type`, `capacity_gb`, `interface`, `form_factor`, `read_speed_mbps` | `interface`/`form_factor` (M.2 vs 2.5" vs 3.5") gate motherboard/case compatibility. `storage_type` and `read_speed_mbps` matter for the "which storage gives the best felt-performance per taka" scoring question. |
| **Case** | `form_factor_support`, `max_gpu_length_mm`, `included_fans`, `psu_included` | `form_factor_support` and `max_gpu_length_mm` are the two case-side compatibility gates against motherboard and GPU. |
| **CPU Cooler** | `cooler_type`, `radiator_size_mm`, `fan_size_mm`, `socket_compatibility`, `tdp_rating_w` | `socket_compatibility` and `tdp_rating_w` are checked against the chosen CPU's socket and TDP. |

### Fields deliberately *not* engineered as hard rules
Things like RGB lighting, aesthetics, and brand loyalty are captured
(`rgb`, `brand`) but intentionally left as soft/optional signals rather
than compatibility gates — they're preference, not physics.

---

## 5. The performance-scoring gap, and how `benchmark_reference.csv` fills it

Scraped retailer listings tell you *what a part is*, not *how fast it
is*. There's no way to derive real-world CPU/GPU performance from a
price listing alone — you need actual benchmark data (PassMark,
3DMark/TechPowerUp relative performance, or similar).

`data/benchmark_reference.csv` is a **small starter seed table** — about
30 CPUs and 20 GPUs commonly sold in the BD market, each given an
approximate 1-100 `performance_score` and a `tier_label`
(Entry/Budget/Mid/High/Enthusiast) based on their well-known relative
standing. `feature_engineering.py` joins this onto the CPU/GPU rows by
normalizing the product name into a `model_key` (e.g. "AMD Ryzen 5 5600
Processor" → `ryzen 5 5600`) and matching it against the reference table.

**This is explicitly a placeholder, the same way ScoreIQ started from a
synthetic dataset before you had real student score data.** Before
training the actual scoring model, you'll want to either:
1. Expand this table by hand for every CPU/GPU your scraper actually
   found (check `data/processed/cpu_processed.csv` for rows where
   `performance_score` is empty — that tells you exactly what's missing), or
2. Scrape a real benchmark source (e.g. TechPowerUp's GPU database has
   clean per-model relative-performance numbers) and join on the same
   `model_key` pattern.

Either way, keep the join key (`model_key` normalization logic in
`feature_engineering.py::make_model_key`) in sync with however you name
things in your reference table.

---

## 6. Extending to a second retailer

Because the pipeline is split into three stages — **scrape → parse →
feature-engineer** — adding Techland BD, Ryans, or another shop means
writing one new scraper module that outputs the same `COMMON_FIELDS`
shape (see `config.py`), then adding it to `CATEGORIES`-style routing
in `main.py`. The `spec_parsers.py` regex parsers work off free text
(`bullet_specs` + `spec_raw_json`) and don't care which site the text
came from, so they should mostly work unchanged on a second source with
similarly-phrased specs. Multi-source data also gives your rules engine
a cross-retailer price comparison, which is a nice v2 feature.

---

## 7. A couple of honest limitations to keep in mind

- **Selector resilience, not selector guarantee.** I anchored parsing on
  the most stable elements I could find, but no scraper survives every
  possible redesign forever. The `--debug-html` flag exists so you can
  fix this yourself in five minutes without touching the rest of the
  pipeline.
- **Regex-based spec extraction is approximate.** For most fields it's
  quite reliable (they're tested against real Star Tech text in this
  build), but always spot-check `data/processed/*.csv` after a big run —
  eyeball 10-15 random rows per category before trusting them in
  training data. This is standard practice for any scraped dataset, not
  a flaw specific to this code.
- **`performance_score` is a hand-curated approximation**, not a
  benchmark. Treat it as a reasonable starting signal for your ML
  scoring layer, not ground truth.
