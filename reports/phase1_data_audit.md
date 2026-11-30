# PBRS Phase 1 — Project Inspection & Data Audit

**Date:** 2026-11-29  
**Scope:** Read-only inspection of repository structure and CSV datasets. No cleaning or schema changes were applied.  
**Source retailer:** Star Tech Bangladesh (`startech.com.bd`)

---

## 1. Project Structure Report

```
pbrs_scraper/
├── data/
│   ├── raw/                          # 9 scraped CSVs (preserve these)
│   ├── processed/                    # feature-engineered CSVs + all_parts.csv
│   ├── interim/                      # empty placeholder
│   ├── files/                        # early cleaning pipeline draft (misplaced)
│   │   ├── pipelines/                # common_cleaning.py, cpu_pipeline.py
│   │   └── utils/                    # constants, helpers, validators
│   ├── benchmark_reference.csv       # 51-row CPU/GPU score seed table
│   ├── component_configs_reference.py
│   └── files.zip
├── scraper/                          # working Star Tech scraper + parsers
│   ├── main.py, startech_scraper.py, config.py
│   ├── spec_parsers.py, feature_engineering.py, utils.py
│   └── README.md, requirements.txt
├── src/data_pipeline/                # intended home for cleaning (mostly empty)
├── notebooks/                        # empty
├── tests/                            # empty
├── reports/                          # this audit lives here
├── requirements.txt                  # empty (0 bytes)
└── run.py                            # empty (0 bytes)
```

### What already exists (usable)

| Area | Status | Notes |
|------|--------|-------|
| Scraper | Working | Collects 9 categories into `data/raw/` |
| Spec parsers | Partial | `scraper/spec_parsers.py` — useful but incomplete |
| Feature engineering | Ran once | Produced `data/processed/*` |
| Cleaning draft | Partial | Under `data/files/` — not wired into `src/` |
| Project scaffolding | Incomplete | Empty `src/data_pipeline/*`, empty tests, empty root deps |

### Categories present (more than the six you listed)

You mentioned CPU, Motherboard, RAM, GPU, SSD, PSU. The repo also has **HDD**, **Case**, and **CPU Cooler**. Keep all nine — Case and Cooler are required for real compatibility (GPU length, cooler height/socket).

### Architectural observations (not bugs to fix now)

1. **Path inconsistency:** `scraper/config.py` sets `RAW_DIR = scraper/data/raw`, but the real datasets live at project-root `data/raw/`. Phase 2/3 should fix path roots once.
2. **Pipeline code is misplaced** under `data/files/`. Target location is `src/data_pipeline/` (or a top-level `pipelines/`).
3. **`all_parts.csv` is a wide sparse stack** (55 columns, most null by design). Fine for exploration; not a substitute for per-category tables.
4. **Do not treat `*_processed.csv` as ground truth.** They are a first parse pass with serious gaps. Raw `spec_raw_json` is the recovery source.

---

## 2. Dataset Inventory

### 2.1 Raw datasets (`data/raw/`)

Shared schema (12 columns every category):

`availability`, `brand`, `bullet_specs`, `component_type`, `image_url`, `name`, `price_bdt`, `product_id`, `product_url`, `regular_price_bdt`, `source_site`, `spec_raw_json`

| File | Category | Rows | Unique URLs | Non-empty `spec_raw_json` | Missing `price_bdt` |
|------|----------|------|-------------|---------------------------|---------------------|
| `cpu_raw.csv` | CPU | 120 | 120 | 100% | 5.0% |
| `motherboard_raw.csv` | Motherboard | 509 | 509 | 99.8% | 6.1% |
| `gpu_raw.csv` | GPU | 570 | 569 | 99.8% | 3.2% |
| `ram_raw.csv` | RAM | 411 | 411 | 99.5% | 4.9% |
| `ssd_raw.csv` | SSD | 419 | 419 | 100% | 3.8% |
| `hdd_raw.csv` | HDD | 122 | 122 | 100% | 5.7% |
| `psu_raw.csv` | PSU | 357 | 357 | 100% | 4.8% |
| `case_raw.csv` | Case | 660 | 660 | 98.8% | 6.1% |
| `cpu_cooler_raw.csv` | CPU Cooler | 533 | 533 | 99.4% | 8.8% |
| **Total** | | **3,701** | | **~99%+** | |

### 2.2 Processed datasets (`data/processed/`)

| File | Rows (raw → processed) | Notes |
|------|------------------------|-------|
| `cpu_processed.csv` | 120 → 114 | Dropped no-price rows |
| `motherboard_processed.csv` | 509 → 478 | |
| `gpu_processed.csv` | 570 → 552 | 1 name duplicate |
| `ram_processed.csv` | 411 → 391 | Cleanest category |
| `ssd_processed.csv` | 419 → 403 | Capacity unit bugs |
| `hdd_processed.csv` | 122 → 115 | Mostly out of stock |
| `psu_processed.csv` | 357 → 340 | |
| `case_processed.csv` | 660 → 620 | Clearance fields mostly empty |
| `cpu_cooler_processed.csv` | 533 → 486 | Radiator/fan mis-parse |
| `all_parts.csv` | 3,499 | Stack of above |
| `benchmark_reference.csv` | 51 | Seed scores only |

### 2.3 Dead / unused raw fields

| Field | Missing | Verdict |
|-------|---------|---------|
| `bullet_specs` | ~100% | Scraper failed to capture listing bullets — ignore for now |
| `image_url` | ~100% | Unused for recommendation v1 |
| `regular_price_bdt` | ~100% | Not captured — cannot use for “deal detection” yet |

**Useful raw fields:** `name`, `brand`, `price_bdt`, `availability`, `product_url`, `product_id`, `component_type`, and especially **`spec_raw_json`** (the recovery goldmine).

---

## 3. Data Quality Report by Category

Missing rates below use processed CSVs (NaN + blank/`<NA>`).  
Duplicates: exact-row dups are essentially zero; name dups ≤ 1 per category.

### 3.1 CPU — **recoverable with external socket map**

| Field | Missing % | Quality note |
|-------|-----------|--------------|
| name, brand, price_bdt, cores | 0% | Solid |
| threads | 0.9% | Solid |
| memory_type | 3.5% | DDR4/DDR5 usable |
| tdp_w | 6.1% | Mostly good |
| boost_clock_ghz | 8.8% | Mostly good |
| base_clock_ghz | 43% | Partial |
| generation | 55% | Partial |
| memory_max_speed_mhz | 49% | **Often wrong** — iGPU clocks (1100–2000) misread as RAM speed |
| **socket** | **95.6%** | **Critical gap** — only AM4×3, AM5×2 |
| performance_score / tier_label | 66.7% | Thin benchmark table |
| l2/l3_cache_mb | 100% | Parser never populated |

**Inconsistencies:** `series` casing (`Ryzen 5` vs `RYZEN 5`).  
**Root cause of socket gap:** Star Tech CPU spec tables do **not** list socket. Regex can only catch sockets that appear in the product name (almost never for Intel). **Cannot invent sockets from retailer text** — need a curated CPU model → socket lookup.  
**Representative record:** “AMD Ryzen 3 2200G…” has cores/TDP/memory in JSON; socket absent from JSON entirely.

### 3.2 Motherboard — **strongest compatibility dataset**

| Field | Missing % | Quality note |
|-------|-----------|--------------|
| brand, name, price | 0% | Brand casing inconsistent (`ASUS`/`Asus`/`ASRock`/`ASROCK`) |
| socket | 2.9% | LGA1700, AM5, LGA1851, AM4, LGA1200… |
| chipset | 1.7% | Good coverage; sometimes includes form suffix (`B760M`) |
| form_factor | 1.3% | `MICRO-ATX` / `E-ATX` / `EATX` / `ITX` aliases |
| memory_type | 1.5% | DDR4/DDR5 |
| pcie_version | 4.8% | Usable |
| m2_slots | 3.6% | Usable |
| memory_slots | 27% | Partial |
| max_memory_gb | 75.5% | Weak — often buried in long text |

**Verdict:** Good enough to drive CPU↔board and board↔RAM matching once CPU sockets are fixed.

### 3.3 GPU — **identity good; power/size weak**

| Field | Missing % | Quality note |
|-------|-----------|--------------|
| memory_gb | 0% | Mostly correct; workstation cards up to 96GB are real, not bugs |
| memory_type | 1.6% | GDDR3–GDDR7 |
| board_partner | 2.4% | Useful |
| recommended_psu_w | 15% | Usable fallback for PSU sizing |
| model | 11.6% | Some nulls on workstation SKUs |
| **tdp_w** | **97.8%** | Almost unused — raw has `Consumption` |
| **pcie_version** | **97.8%** | Rare; one absurd value `8.0` |
| **length_mm** | **90.8%** | Raw often has `Dimensions` — under-parsed |
| performance_score | 69.4% | Benchmark coverage thin |

**Brand confusion:** `brand` mixes chipset maker (NVIDIA/AMD) with board partners (GUNNIR, AFOX). Prefer: `chipset_brand` + `board_partner`.

### 3.4 RAM — **cleanest category**

| Field | Missing % | Note |
|-------|-----------|------|
| memory_type, capacity_gb, speed_mhz, kit_config, price | 0% | Excellent |
| rgb | 0% | Boolean |

DDR3/4/5 present. Kit configs are mostly single-stick (`1x16GB`) — realistic for BD retail. Minor brand normalization still needed.

### 3.5 SSD — **usable after unit fixes**

| Field | Missing % | Note |
|-------|-----------|------|
| capacity_gb | 0% | **But polluted:** values like 1024000, 122880 (= MB parsed as GB) |
| storage_type | 0% | SATA SSD / NVMe SSD |
| form_factor | 1.5% | M.2 / 2.5" |
| interface | 13.7% | Many aliases: `SATA III`, `SATAIII`, `PCIe Gen4`, `NVMe PCIe Gen 4`… |
| read_speed_mbps | 61% | Partial; raw `Sequential R/W` underused |

### 3.6 HDD — **thin but simple**

Mostly out of stock (107/122). Capacity looks like GB correctly (1024 = 1TB). Interface aliases need normalize. `read_speed_mbps` ~98% missing — low priority for HDD.

### 3.7 PSU — **wattage good; modularity partial**

| Field | Missing % | Note |
|-------|-----------|------|
| wattage | 3.8% | Core field OK |
| efficiency_rating | 15.9% | 80+ Bronze/Gold/… |
| modular_type | 28.2% | Many null |
| form_factor | 48.2% | ATX/SFX sparse |

### 3.8 Case — **form factor OK; clearances not extracted**

| Field | Missing % | Note |
|-------|-----------|------|
| form_factor_support | 0.5% | Present but messy aliases (`MICRO ATX` vs `MICRO-ATX` vs `MATX`) |
| **max_gpu_length_mm** | **97.6%** | **Recoverable:** ~572 raw rows have `Maximum Graphics Card Length` |
| included_fans | 100% | Raw has `Pre- Installed Fans` — not parsed |
| cooler height | n/a | **Not in processed at all**, but ~581 raw rows have `Maximum CPU Cooler Height` |

### 3.9 CPU Cooler — **type/sockets OK; radiator/TDP broken**

| Field | Missing % | Note |
|-------|-----------|------|
| cooler_type | 0% | Air vs AIO |
| socket_compatibility | 1.7% | Comma-separated lists — good for matching |
| fan_size_mm | 3.9% | Often holds radiator mm (240/360) for AIOs — **field swap** |
| radiator_size_mm | 81% | Often `25` (fan thickness) — **mis-parse** |
| tdp_rating_w | 96.7% | Almost unused |

---

## 4. Major Data Problems (ranked)

1. **CPU socket almost missing (95.6%)** — blocks deterministic CPU↔Motherboard compatibility.
2. **Case GPU/cooler clearances not extracted** despite existing in raw JSON.
3. **GPU TDP / length largely missing** — weakens PSU sizing and case fit.
4. **SSD capacity unit errors** — MB interpreted as GB for some rows.
5. **Cooler radiator vs fan thickness confusion.**
6. **CPU memory_max_speed polluted by iGPU clocks.**
7. **Inconsistent categoricals** — brands, form factors, SSD interfaces, PSU modular labels.
8. **Empty listing fields** — `bullet_specs`, `image_url`, `regular_price_bdt`.
9. **Thin performance benchmarks** — only 51 reference keys; ~2/3 of CPU/GPU lack scores.
10. **High out-of-stock share** — especially HDD, RAM, GPU, Case. Filter or flag for recommendations; do not delete from raw.
11. **Project layout debt** — empty modules, misplaced pipelines, scraper path root mismatch.

---

## 5. Can Existing Data Be Recovered Through Cleaning?

**Yes — with conditions.**

| Need | Recoverable from current raw? | How |
|------|-------------------------------|-----|
| Prices, names, brands, availability | Yes | Direct |
| Motherboard socket/chipset/RAM type | Mostly yes | Re-normalize existing parse |
| RAM specs | Yes | Light normalize |
| Case max GPU length / cooler height | Yes | Re-parse existing JSON keys |
| Cooler socket lists | Yes | Normalize token lists |
| GPU recommended PSU | Mostly yes | Already ~85% |
| GPU TDP / length | Partially | Parse `Consumption`, `Dimensions` |
| SSD capacity | Mostly yes | Detect MB vs GB; fall back to name |
| **CPU socket** | **No (from retailer text alone)** | Curated model→socket table; never fabricate |
| Performance scores | Only partially | Expand benchmark reference later (Phase 6) |
| Images / regular prices | No | Requires re-scrape |

**Principle for Phase 2:** Never invent missing specs. Leave null when unknown. Prefer re-parsing `spec_raw_json` over trusting current processed columns.

---

## 6. Proposed Target Schemas (per category)

Shared identity fields for every component:

```text
product_id, name, brand, price_bdt, availability,
product_url, component_type, source_site, scraped_at (optional)
```

### CPU
```text
series, model_key, socket, cores, threads,
base_clock_ghz, boost_clock_ghz, tdp_w, has_igpu,
memory_type, memory_max_speed_mhz,
performance_score, tier_label
```
Compatibility keys: `socket`, `memory_type`, `tdp_w`, `has_igpu`

### Motherboard
```text
socket, chipset, form_factor, memory_type,
memory_slots, max_memory_gb, pcie_version, m2_slots, wifi_builtin
```
Compatibility keys: `socket`, `memory_type`, `form_factor`, `m2_slots`

### GPU
```text
chipset_brand, board_partner, model, model_key,
memory_gb, memory_type, pcie_version,
tdp_w, recommended_psu_w, length_mm,
performance_score, tier_label
```
Compatibility keys: `recommended_psu_w`/`tdp_w`, `length_mm`

### RAM
```text
memory_type, capacity_gb, kit_config, modules, speed_mhz, rgb
```
Compatibility keys: `memory_type`, `capacity_gb`, `speed_mhz`

### SSD
```text
storage_type, capacity_gb, interface, interface_gen, form_factor,
read_speed_mbps, write_speed_mbps
```
Compatibility keys: `form_factor`, `interface`

### HDD
```text
storage_type, capacity_gb, interface, form_factor, rpm
```

### PSU
```text
wattage, efficiency_rating, modular_type, form_factor
```
Compatibility keys: `wattage`, `form_factor`

### Case
```text
form_factor_support (normalized list),
max_gpu_length_mm, max_cooler_height_mm,
max_psu_length_mm, included_fans, psu_included
```
Compatibility keys: form-factor support, GPU/cooler clearances

### CPU Cooler
```text
cooler_type, radiator_size_mm, fan_size_mm,
socket_compatibility (normalized list), tdp_rating_w, height_mm
```
Compatibility keys: `socket_compatibility`, `height_mm`/`radiator_size_mm`

---

## 7. Recommended Phase 2 Cleaning Strategy

Stay incremental. Clean from **raw**, write to **`data/interim/`** then validated **`data/processed/`**. Do not overwrite raw.

### Step order

1. **Project wiring (small)**  
   - Point paths at project-root `data/`  
   - Move/adapt cleaning code into `src/data_pipeline/`  
   - Add real `requirements.txt`  
   - Keep scrapers independent of cleaning

2. **Common cleaning (all categories)**  
   - Trim strings; empty → NaN  
   - Normalize availability labels  
   - Brand alias map (extend `BRAND_ALIASES`)  
   - Deduplicate by `product_url` (primary) / `name`  
   - Drop rows with null `price_bdt` into a rejected log (do not silently delete without record)  
   - Preserve `product_url` and compatibility columns

3. **Category parsers (fix, don’t trust first pass)**  
   - Priority order by recommender blockers:  
     **CPU socket map → Case clearances → GPU power/length → SSD units → Cooler radiator/fan → Motherboard/RAM normalize → PSU**  
   - CPU: build `cpu_socket_reference.csv` from public model lists; join on normalized `model_key`; leave null if unmatched  
   - Case: parse `Maximum Graphics Card Length` and `Maximum CPU Cooler Height` from JSON  
   - SSD: if capacity > 10240 and name contains smaller GB token, treat as MB÷1024  
   - Cooler: for AIO, take 240/280/360 from name/JSON as radiator; don’t store fan thickness as radiator  
   - Normalize enums: form factor, SSD interface, efficiency, modular type

4. **Validation layer**  
   - Pydantic (or existing validators) per category  
   - Impossible-value rules (price > 0, VRAM 1–48 for consumer, etc.)  
   - Emit warnings; quarantine invalid rows

5. **Tests first for parsers**  
   - Fixture snippets of real `spec_raw_json`  
   - Assert socket/capacity/clearance extraction

6. **Explicitly out of Phase 2**  
   - No SQLite yet (Phase 3)  
   - No compatibility engine (Phase 4)  
   - No ML scores expansion beyond keeping existing benchmark columns  
   - No re-scrape unless you decide images/regular prices are required

### Success criteria for Phase 2

- CPU socket fill rate ≫ 90% via reference join (unmatched stay null)  
- Case `max_gpu_length_mm` and `max_cooler_height_mm` majority filled from existing JSON  
- Zero SSD capacities in the absurd 50,000+ “GB” range after unit repair  
- Stable normalized enums for socket, memory_type, form_factor, interface  
- Raw CSVs untouched

---

## 8. How You Can Verify This Audit

```bash
# Row counts
python -c "import pandas as pd; from pathlib import Path
for p in sorted(Path('data/raw').glob('*.csv')):
    print(p.name, len(pd.read_csv(p)))"

# Confirm CPU socket gap
python -c "import pandas as pd
c=pd.read_csv('data/processed/cpu_processed.csv')
print(c['socket'].value_counts(dropna=False))"

# Confirm case clearance exists in raw JSON
python -c "import pandas as pd, json
df=pd.read_csv('data/raw/case_raw.csv')
n=sum('Maximum Graphics Card Length' in (json.loads(s) if isinstance(s,str) else {}) for s in df.spec_raw_json.dropna())
print('rows with GPU length key:', n)"
```

Supporting machine-readable dumps (generated during this audit, read-only):

- `reports/phase1_profile_output.txt`
- `reports/phase1_quality_output.txt`

---

## 9. Remaining Issues / Open Questions for You

1. **CPU socket reference:** Are you OK adding a curated lookup CSV in Phase 2 (not scraped)? This is the only sound fix.  
2. **Out-of-stock products:** Keep in DB for historical pricing, or exclude from recommendations only?  
3. **HDD:** Keep as optional storage, or fold into a single `storage` module with SSD?  
4. **Re-scrape:** Worth a later pass for `bullet_specs` / `regular_price_bdt` / images — not required to start Phase 2.  
5. **Pipeline location:** Prefer `src/data_pipeline/` (current scaffold) or restore the `pipelines/` layout from `PROJECT_SPEC.md`?

---

## Bottom Line

The scraped data is **not useless**. Raw `spec_raw_json` coverage is excellent (~99%+). The processed layer is a useful first draft but **not recommender-ready**, mainly due to CPU sockets, case clearances, GPU power/size, and SSD unit bugs. Phase 2 should re-clean from raw with stricter parsers, a CPU socket reference table, and validation — without touching raw files or jumping ahead to the database/recommendation phases.
