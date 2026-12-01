
from pathlib import Path
import pandas as pd
import pyogrio

# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE_DIR = Path(
    r"C:\Users\LU04\OneDrive - United Nations\work\BDT2\COD pipeline"
)

GDB_PATH = (
    BASE_DIR / "global_admin_boundaries_original_historic.gdb"
)

OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

FOCUS_COUNTRIES = [
    "SDN",  # Sudan
    "SSD",  # South Sudan
    "MLI",  # Mali
    "SOM",  # Somalia
    "AFG",  # Afghanistan
    "ETH",  # Ethiopia
    "UKR",  # Ukraine
    "LBN",  # Lebanon
    "NGA",  # Nigeria
]

if not GDB_PATH.exists():
    raise FileNotFoundError(
        f"GDB folder not found: {GDB_PATH}"
    )


# ============================================================
# 2. READ GDB LAYERS
# ============================================================

print("\n=== AVAILABLE GDB LAYERS ===")

layers = pyogrio.list_layers(GDB_PATH)

for layer_name, geometry_type in layers:
    print(f"{layer_name}: {geometry_type}")

all_versions = []
all_pcodes = []

for level in range(5):

    layer = f"admin{level}"

    print(f"\nReading {layer}...")

    # Read attributes only, excluding geometry
    df = pyogrio.read_dataframe(
        GDB_PATH,
        layer=layer,
        read_geometry=False
    )

    df["admin_level"] = level

    pcode_col = f"adm{level}_pcode"
    name_col = f"adm{level}_name"

    required_columns = [
        "iso3",
        "adm0_name",
        "version",
        "valid_on",
        "valid_to",
        pcode_col,
        name_col,
    ]

    missing_columns = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"{layer} missing columns: {missing_columns}"
        )

    # --------------------------------------------------------
    # Historical version information
    # --------------------------------------------------------

    versions = pd.DataFrame({
        "iso3": df["iso3"],
        "country_name": df["adm0_name"],
        "version": df["version"],
        "valid_on": df["valid_on"],
        "valid_to": df["valid_to"],
        "admin_level": level,
    }).drop_duplicates()

    all_versions.append(versions)

    # --------------------------------------------------------
    # Historical P-code information
    # --------------------------------------------------------

    # Explicit column construction avoids duplicate names
    # in admin0 (adm0_name is both country and location name).

    pcodes = pd.DataFrame({
        "iso3": df["iso3"],
        "country_name": df["adm0_name"],
        "version": df["version"],
        "valid_on": df["valid_on"],
        "valid_to": df["valid_to"],
        "admin_level": level,
        "pcode": df[pcode_col],
        "location_name": df[name_col],
    })

    # Keep historical versions distinct.
    # Do not deduplicate by pcode alone.

    all_pcodes.append(pcodes)

    print(f"Records: {len(df):,}")
    print(f"Unique columns: {pcodes.columns.is_unique}")


# ============================================================
# 3. COMBINE ALL ADMIN LEVELS
# ============================================================

print("\nCombining all admin levels...")

versions_df = pd.concat(
    all_versions,
    ignore_index=True
)

pcodes_df = pd.concat(
    all_pcodes,
    ignore_index=True
)

# Convert dates for consistent sorting and grouping
for frame in [versions_df, pcodes_df]:
    frame["valid_on"] = pd.to_datetime(
        frame["valid_on"],
        errors="coerce"
    )

    frame["valid_to"] = pd.to_datetime(
        frame["valid_to"],
        errors="coerce"
    )


# ============================================================
# 4. COUNTRY + VERSION + ADMIN LEVEL COVERAGE
# ============================================================

print("\nGenerating historical version coverage...")

coverage_df = (
    versions_df
    .groupby(
        [
            "iso3",
            "country_name",
            "version",
            "valid_on",
            "valid_to",
        ],
        dropna=False
    )["admin_level"]
    .agg(
        lambda x: ",".join(
            str(v) for v in sorted(set(x))
        )
    )
    .reset_index(name="available_admin_levels")
)

coverage_df = coverage_df.sort_values(
    ["iso3", "valid_on", "version"],
    na_position="last"
)

coverage_df["valid_from_year"] = (
    coverage_df["valid_on"].dt.year
)

coverage_df["valid_to_year"] = (
    coverage_df["valid_to"].dt.year
)

coverage_df.to_csv(
    OUTPUT_DIR / "historical_cod_versions.csv",
    index=False,
    encoding="utf-8-sig"
)


# ============================================================
# 5. EXPORT ALL HISTORICAL P-CODES
# ============================================================

print("\nExporting historical P-codes...")

pcodes_df = pcodes_df.sort_values(
    ["iso3", "valid_on", "admin_level", "pcode"],
    na_position="last"
)

pcodes_df.to_csv(
    OUTPUT_DIR / "historical_pcodes.csv",
    index=False,
    encoding="utf-8-sig"
)


# ============================================================
# 6. COUNTRY SUMMARY
# ============================================================

print("\nGenerating country summary...")

country_rows = []

for iso3, group in coverage_df.groupby(
    "iso3",
    dropna=False
):

    pcode_subset = pcodes_df[
        pcodes_df["iso3"] == iso3
    ]

    country_rows.append({
        "iso3": iso3,
        "country_name": group["country_name"].iloc[0],

        "historical_version_count": len(
            group[
                ["version", "valid_on", "valid_to"]
            ].drop_duplicates()
        ),

        "earliest_valid_on": group["valid_on"].min(),

        "latest_valid_on": group["valid_on"].max(),

        "historical_pcode_records": len(pcode_subset),

        "unique_pcodes": pcode_subset[
            "pcode"
        ].nunique(),

        "available_admin_levels": ",".join(
            sorted(
                set(
                    ",".join(
                        group["available_admin_levels"]
                    ).split(",")
                ),
                key=int
            )
        )
    })

country_summary_df = pd.DataFrame(country_rows)

country_summary_df = country_summary_df.sort_values(
    ["historical_version_count", "iso3"],
    ascending=[False, True]
)

country_summary_df.to_csv(
    OUTPUT_DIR / "historical_cod_country_summary.csv",
    index=False,
    encoding="utf-8-sig"
)


# ============================================================
# 7. EXPORT FOCUS COUNTRIES
# ============================================================

print("\nExporting focus countries...")

focus_versions_df = coverage_df[
    coverage_df["iso3"].isin(FOCUS_COUNTRIES)
].copy()

focus_pcodes_df = pcodes_df[
    pcodes_df["iso3"].isin(FOCUS_COUNTRIES)
].copy()

focus_versions_df.to_csv(
    OUTPUT_DIR / "focus_countries_versions.csv",
    index=False,
    encoding="utf-8-sig"
)

focus_pcodes_df.to_csv(
    OUTPUT_DIR / "focus_countries_pcodes.csv",
    index=False,
    encoding="utf-8-sig"
)


# ============================================================
# 8. PRINT SUMMARY
# ============================================================

print("\n" + "=" * 65)
print("HISTORICAL COD ANALYSIS SUMMARY")
print("=" * 65)

print(
    "Total unique countries:",
    coverage_df["iso3"].nunique()
)

print(
    "Country-version-period combinations:",
    len(coverage_df)
)

print(
    "Total historical P-code records:",
    f"{len(pcodes_df):,}"
)

print("\n=== COUNTRY SUMMARY ===")

print(
    country_summary_df.to_string(index=False)
)

print("\n=== FOCUS COUNTRIES ===")

print(
    focus_versions_df[
        [
            "iso3",
            "version",
            "valid_on",
            "valid_to",
            "available_admin_levels"
        ]
    ].to_string(index=False)
)

print("\n=== OUTPUT FILES ===")

for file in sorted(OUTPUT_DIR.glob("*.csv")):
    print(file.name)

print("\nAnalysis completed successfully!")
