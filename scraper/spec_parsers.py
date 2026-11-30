"""
spec_parsers.py
----------------
Turns messy free text (listing bullets + the detail-page specification
dict) into clean, typed columns for each component category.

Two text sources are combined for every product before parsing:
  1. `bullet_specs`  - short highlights shown on the listing card
  2. `spec_raw_json`  - the fuller label:value table from the detail page

Combining both maximizes coverage: sometimes the bullets mention something
the spec table phrases differently (or vice versa).

Every parser function takes (bullet_specs: str, spec_dict: dict, name: str)
and returns a dict of clean columns for that category. Values that can't be
found are left as None rather than guessed — silently guessing wrong
numbers is worse than an honest missing value for an ML pipeline.
"""

from __future__ import annotations

import re


def _spec_lookup(spec_dict: dict, *keys_contains: str) -> str | None:
    """Case-insensitive partial-match lookup across specification dict keys."""
    for key, value in spec_dict.items():
        key_l = key.lower()
        if all(k.lower() in key_l for k in keys_contains):
            return value
    return None


def _combined_text(bullet_specs: str, spec_dict: dict, name: str) -> str:
    parts = [name or "", bullet_specs or ""]
    parts.extend(f"{k}: {v}" for k, v in spec_dict.items())
    return " | ".join(parts)


def _first_float(pattern: str, text: str, flags=re.IGNORECASE) -> float | None:
    m = re.search(pattern, text, flags)
    if not m:
        return None
    try:
        return float(m.group(1))
    except (ValueError, IndexError):
        return None


def _first_int(pattern: str, text: str, flags=re.IGNORECASE) -> int | None:
    val = _first_float(pattern, text, flags)
    return int(val) if val is not None else None


# ---------------------------------------------------------------------------
# CPU
# ---------------------------------------------------------------------------
_SOCKET_RE = r"\b(LGA\s?\d{3,4}|FCLGA\s?\d{3,4}|AM[45]\b|sTRX4|TR4|LGA1851|LGA1700|LGA1200)\b"


def parse_cpu(bullet_specs: str, spec_dict: dict, name: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    brand = "Intel" if re.search(r"\bIntel\b", name, re.I) else (
        "AMD" if re.search(r"\bAMD\b", name, re.I) else None
    )

    socket_match = re.search(_SOCKET_RE, text, re.IGNORECASE)
    socket = socket_match.group(1).upper().replace(" ", "") if socket_match else None

    # NOTE: "Cores" (plural, mandatory 's') is required here — matching a
    # bare "Core" would also match "Core i5" / "Core Ultra" inside the
    # product name itself and silently return the wrong number.
    cores = _first_int(r"\bCores\D{0,5}(\d{1,2})\b", text) or _first_int(
        r"(\d{1,2})\s*Cores?\b", text
    )
    threads = _first_int(r"\bThreads\D{0,5}(\d{1,2})\b", text) or _first_int(
        r"(\d{1,2})\s*Threads?\b", text
    )

    base_clock = _first_float(
        r"Base\s*(?:Frequency|Clock)?\D{0,5}(\d\.\d{1,2})\s*GHz", text
    ) or _first_float(r"(\d\.\d{1,2})\s*GHz\s*(?:up\s*to|Up\s*to)", text)
    boost_clock = _first_float(
        r"(?:Turbo|Boost|Max).{0,15}?(\d\.\d{1,2})\s*GHz", text
    ) or _first_float(r"up\s*to\s*(\d\.\d{1,2})\s*GHz", text, re.IGNORECASE)

    l2_cache = _first_float(r"L2[:\s]*(\d+\.?\d*)\s*MB", text)
    l3_cache = _first_float(r"L3[:\s]*(\d+\.?\d*)\s*MB", text)

    tdp = _first_int(r"(?:Default\s*)?TDP\D{0,5}(\d{2,3})\s*W", text)

    memory_type = "DDR5" if re.search(r"\bDDR5\b", text) else (
        "DDR4" if re.search(r"\bDDR4\b", text) else None
    )
    memory_max_speed = _first_int(r"(\d{4,5})\s*MHz", text)

    has_igpu = bool(
        re.search(r"UHD Graphics|Radeon\s*(Vega|Graphics)|Iris|integrated graphics", text, re.I)
    )

    generation = None
    gen_match = re.search(r"(\d{1,2})(?:th|st|nd|rd)\s*Gen", text, re.I)
    if gen_match:
        generation = int(gen_match.group(1))

    series_match = re.search(
        r"(Core\s*Ultra\s*[3579]|Core\s*i[3579]|Ryzen\s*[3579]|Threadripper|Pentium|Celeron|Athlon)",
        text,
        re.I,
    )
    series = re.sub(r"\s+", " ", series_match.group(1)).strip() if series_match else None

    return {
        "brand": brand,
        "series": series,
        "generation": generation,
        "socket": socket,
        "cores": cores,
        "threads": threads,
        "base_clock_ghz": base_clock,
        "boost_clock_ghz": boost_clock,
        "l2_cache_mb": l2_cache,
        "l3_cache_mb": l3_cache,
        "tdp_w": tdp,
        "has_igpu": has_igpu,
        "memory_type": memory_type,
        "memory_max_speed_mhz": memory_max_speed,
    }


# ---------------------------------------------------------------------------
# Motherboard
# ---------------------------------------------------------------------------
_CHIPSET_RE = r"\b([BHXZA]\d{3}[A-Z]?)\b"
_FORM_FACTOR_RE = r"\b(E-?ATX|Micro[- ]?ATX|mATX|Mini[- ]?ITX|ITX|ATX)\b"


def parse_motherboard(bullet_specs: str, spec_dict: dict, name: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    brand_match = re.search(
        r"\b(MSI|ASUS|ASRock|GIGABYTE|Colorful)\b", name, re.I
    )
    brand = brand_match.group(1) if brand_match else None

    socket_match = re.search(_SOCKET_RE, text, re.IGNORECASE)
    socket = socket_match.group(1).upper().replace(" ", "") if socket_match else None

    chipset_match = re.search(_CHIPSET_RE, text)
    chipset = chipset_match.group(1).upper() if chipset_match else None

    ff_match = re.search(_FORM_FACTOR_RE, text, re.I)
    form_factor = ff_match.group(1).upper().replace(" ", "-") if ff_match else None
    if form_factor and form_factor not in {"ATX", "E-ATX", "ITX"}:
        # normalize micro-atx / mini-itx variants
        if "M" in form_factor and "ATX" in form_factor:
            form_factor = "MICRO-ATX"
        elif "ITX" in form_factor:
            form_factor = "MINI-ITX"

    memory_type = "DDR5" if re.search(r"\bDDR5\b", text) else (
        "DDR4" if re.search(r"\bDDR4\b", text) else None
    )

    memory_slots = _first_int(r"(\d)\s*x?\s*DIMM", text) or _first_int(
        r"(\d)\s*Memory Slots?", text
    )
    max_memory = _first_int(r"(?:up to|Up to)\s*(\d{2,3})\s*GB", text)

    pcie_match = re.search(r"PCIe\s*(\d(?:\.\d)?)", text)
    pcie_version = pcie_match.group(1) if pcie_match else None

    m2_slots = _first_int(r"(\d)\s*x?\s*M\.2", text)
    wifi = bool(re.search(r"\bWi[- ]?Fi\b", text, re.I))

    return {
        "brand": brand,
        "socket": socket,
        "chipset": chipset,
        "form_factor": form_factor,
        "memory_type": memory_type,
        "memory_slots": memory_slots,
        "max_memory_gb": max_memory,
        "pcie_version": pcie_version,
        "m2_slots": m2_slots,
        "wifi_builtin": wifi,
    }


# ---------------------------------------------------------------------------
# GPU
# ---------------------------------------------------------------------------
def parse_gpu(bullet_specs: str, spec_dict: dict, name: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    chipset_maker = "NVIDIA" if re.search(r"\bRTX|\bGTX", name, re.I) else (
        "AMD" if re.search(r"\bRX\s?\d{3,4}", name, re.I) else None
    )

    model_match = re.search(
        r"\b(RTX|GTX|RX)\s?(\d{3,4})\s?(Ti|XT|Super|XTX)?\b", name, re.I
    )
    model = (
        f"{model_match.group(1).upper()} {model_match.group(2)}"
        f"{(' ' + model_match.group(3)) if model_match.group(3) else ''}"
        if model_match
        else None
    )

    memory_gb = _first_int(r"(\d{1,2})\s*GB\b", text)
    memory_type_match = re.search(r"GDDR\d[X]?", text, re.I)
    memory_type = memory_type_match.group(0).upper() if memory_type_match else None

    pcie_match = re.search(r"PCIe\s*(\d(?:\.\d)?)", text)
    pcie_version = pcie_match.group(1) if pcie_match else None

    tdp = _first_int(r"(?:TDP|TGP|Power Consumption)\D{0,10}(\d{2,3})\s*W", text)
    recommended_psu = _first_int(r"(?:Recommended|Suggested)\s*PSU\D{0,10}(\d{3,4})\s*W", text)

    length_mm = _first_int(r"(\d{3})\s*mm", text)

    return {
        "brand": chipset_maker,  # NVIDIA / AMD (GPU chipset, not board partner)
        "board_partner": _guess_board_partner(name),
        "model": model,
        "memory_gb": memory_gb,
        "memory_type": memory_type,
        "pcie_version": pcie_version,
        "tdp_w": tdp,
        "recommended_psu_w": recommended_psu,
        "length_mm": length_mm,
    }


def _guess_board_partner(name: str) -> str | None:
    partners = [
        "ASUS", "MSI", "GIGABYTE", "Colorful", "INNO3D", "PNY", "ZOTAC",
        "Manli", "Sapphire", "PowerColor", "GUNNIR", "Yeston", "ARKTEK",
        "AFOX", "OCPC", "PELADN", "MAXSUN",
    ]
    for p in partners:
        if re.search(rf"\b{re.escape(p)}\b", name, re.I):
            return p
    return None


# ---------------------------------------------------------------------------
# PSU
# ---------------------------------------------------------------------------
def parse_psu(bullet_specs: str, spec_dict: dict, name: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    # Prefer wattage mentioned in the product name (most reliable), then
    # fall back to spec text.
    wattage = _first_int(r"(\d{3,4})\s*W\b", name) or _first_int(r"(\d{3,4})\s*W\b", text)

    efficiency_match = re.search(
        r"80\s*(?:\+|Plus)?\s*(Bronze|Gold|Platinum|Titanium|White|Standard)", text, re.I
    )
    efficiency = f"80+ {efficiency_match.group(1).title()}" if efficiency_match else None

    modular_match = re.search(r"(Full|Semi|Non)[- ]?Modular", text, re.I)
    modular_type = f"{modular_match.group(1).title()}-Modular" if modular_match else None

    form_factor_match = re.search(r"\b(ATX|SFX|SFX-L|Micro-?ATX)\b", text, re.I)
    form_factor = form_factor_match.group(1).upper() if form_factor_match else None

    return {
        "wattage": wattage,
        "efficiency_rating": efficiency,
        "modular_type": modular_type,
        "form_factor": form_factor,
    }


# ---------------------------------------------------------------------------
# RAM
# ---------------------------------------------------------------------------
def parse_ram(bullet_specs: str, spec_dict: dict, name: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    memory_type = "DDR5" if re.search(r"\bDDR5\b", text) else (
        "DDR4" if re.search(r"\bDDR4\b", text) else (
            "DDR3" if re.search(r"\bDDR3\b", text) else None
        )
    )

    # kit config like "2x8GB" -> capacity is total (16), sticks = 2
    kit_match = re.search(r"(\d)\s*[xX]\s*(\d{1,3})\s*GB", text)
    if kit_match:
        sticks = int(kit_match.group(1))
        per_stick = int(kit_match.group(2))
        capacity_gb = sticks * per_stick
        kit_config = f"{sticks}x{per_stick}GB"
    else:
        capacity_gb = _first_int(r"(\d{1,3})\s*GB\b", text)
        kit_config = "1x{}GB".format(capacity_gb) if capacity_gb else None

    speed_mhz = _first_int(r"(\d{4,5})\s*MHz", text)

    rgb = bool(re.search(r"\bRGB\b", text, re.I))

    return {
        "memory_type": memory_type,
        "capacity_gb": capacity_gb,
        "kit_config": kit_config,
        "speed_mhz": speed_mhz,
        "rgb": rgb,
    }


# ---------------------------------------------------------------------------
# Storage (SSD / HDD)
# ---------------------------------------------------------------------------
def parse_storage(bullet_specs: str, spec_dict: dict, name: str, component_type: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    capacity_tb = _first_float(r"(\d+(?:\.\d+)?)\s*TB\b", text)
    capacity_gb_direct = _first_int(r"(\d{2,4})\s*GB\b", text)
    if capacity_tb:
        capacity_gb = int(capacity_tb * 1024)
    else:
        capacity_gb = capacity_gb_direct

    is_nvme = bool(re.search(r"\bNVMe\b", text, re.I))
    is_m2 = bool(re.search(r"\bM\.2\b", text, re.I))
    if component_type == "storage" and re.search(r"\bSSD\b", name, re.I):
        storage_type = "NVMe SSD" if is_nvme else "SATA SSD"
    elif re.search(r"\bHDD\b|Hard Disk", name, re.I):
        storage_type = "HDD"
    else:
        storage_type = "SSD" if is_nvme or is_m2 else "HDD"

    interface_match = re.search(r"(SATA\s*III?|SATA\s*3|NVMe\s*PCIe\s*Gen\s*\d|PCIe\s*Gen\s*\d|SATA)", text, re.I)
    interface = interface_match.group(1) if interface_match else None

    form_factor = "M.2" if is_m2 else (
        "2.5\"" if re.search(r"2\.5", text) else ("3.5\"" if re.search(r"3\.5", text) else None)
    )

    read_speed = _first_int(r"(?:Read)\D{0,10}(\d{3,5})\s*MB/s", text)

    return {
        "storage_type": storage_type,
        "capacity_gb": capacity_gb,
        "interface": interface,
        "form_factor": form_factor,
        "read_speed_mbps": read_speed,
    }


# ---------------------------------------------------------------------------
# Case
# ---------------------------------------------------------------------------
def parse_case(bullet_specs: str, spec_dict: dict, name: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    ff_match = re.findall(_FORM_FACTOR_RE, text, re.I)
    form_factor_support = ", ".join(sorted(set(f.upper() for f in ff_match))) or None

    max_gpu_length = _first_int(r"(?:GPU|VGA).{0,20}?(\d{3})\s*mm", text)
    included_fans = _first_int(r"(\d)\s*x?\s*Fans? Included|Included\D{0,5}(\d)\s*Fans?", text)

    psu_included = bool(re.search(r"PSU\s*Included|with\s*PSU", text, re.I))

    return {
        "form_factor_support": form_factor_support,
        "max_gpu_length_mm": max_gpu_length,
        "included_fans": included_fans,
        "psu_included": psu_included,
    }


# ---------------------------------------------------------------------------
# CPU Cooler
# ---------------------------------------------------------------------------
def parse_cpu_cooler(bullet_specs: str, spec_dict: dict, name: str) -> dict:
    text = _combined_text(bullet_specs, spec_dict, name)

    cooler_type = "AIO / Liquid" if re.search(
        r"Liquid|AIO|Water Cooling|Radiator", text, re.I
    ) else "Air"

    radiator_mm = _first_int(r"(\d{2,3})\s*mm\s*Radiator", text)
    fan_mm = _first_int(r"(\d{2,3})\s*mm\s*Fan", text) or _first_int(r"(\d{2,3})\s*mm\b", text)

    sockets = re.findall(_SOCKET_RE, text, re.IGNORECASE)
    socket_compat = ", ".join(sorted(set(s.upper().replace(" ", "") for s in sockets))) or None

    tdp_rating = _first_int(r"(?:TDP|up to)\D{0,10}(\d{2,3})\s*W", text)

    return {
        "cooler_type": cooler_type,
        "radiator_size_mm": radiator_mm,
        "fan_size_mm": fan_mm,
        "socket_compatibility": socket_compat,
        "tdp_rating_w": tdp_rating,
    }


# ---------------------------------------------------------------------------
# Dispatch table used by feature_engineering.py
# ---------------------------------------------------------------------------
PARSERS = {
    "cpu": parse_cpu,
    "motherboard": parse_motherboard,
    "gpu": parse_gpu,
    "psu": parse_psu,
    "ram": parse_ram,
    "case": parse_case,
    "cpu_cooler": parse_cpu_cooler,
    # storage needs the extra component_type arg; handled specially in
    # feature_engineering.py
}
