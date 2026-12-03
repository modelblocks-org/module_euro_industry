"""Project aggregated industrial production from a historical reference year.

The projection is intentionally performed at commodity level. Production-route
shares (e.g. BF_BOF/EAF) are not projected here; they belong to a later scenario
transformation stage.

Projection factors are relative to reference-year production:
    future production = reference production * projection factor

Projection precedence is:
    generic YAML curve
        -> commodity-specific YAML anchors
        -> optional CSV country/commodity anchors

Annual factors between anchor years are linearly interpolated.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from _schemas import ProjectionOverridesSchema, Scenario


def load_projection_overrides(path, reference_year, known_pairs=None):
    """Read optional country/commodity projection anchors."""
    columns = ["country", "commodity", "year", "value"]
    if path in (None, "", "null"):
        return pd.DataFrame(columns=columns)
    table = pd.read_csv(path, dtype=dict.fromkeys(columns, "string"))
    for column in ("country", "commodity"):
        if column in table:
            table[column] = table[column].str.strip()
    table = ProjectionOverridesSchema.validate_for_year(
        table, reference_year, known_pairs
    )
    return table[columns].astype({"year": int})


def _interpolate_curve(
    reference_year: int,
    generic_anchors: dict[int, float],
    commodity_anchors: dict[int, float] | None,
    override_anchors: pd.DataFrame,
) -> pd.DataFrame:
    """Build one annual projection curve using the configured precedence.

    Precedence at an anchor year:
        CSV country/commodity > YAML commodity > YAML generic.
    """
    anchors = dict(generic_anchors)
    source_at_anchor = {
        year: ("historical" if year == reference_year else "generic")
        for year in anchors
    }

    for year, value in (commodity_anchors or {}).items():
        anchors[int(year)] = float(value)
        source_at_anchor[int(year)] = "commodity"

    for row in override_anchors.itertuples(index=False):
        anchors[int(row.year)] = float(row.value)
        source_at_anchor[int(row.year)] = "csv"

    anchors = dict(sorted(anchors.items()))
    years = np.arange(reference_year, max(anchors) + 1, dtype=int)
    anchor_years = np.array(list(anchors), dtype=int)
    anchor_values = np.array(list(anchors.values()), dtype=float)
    factors = np.interp(years, anchor_years, anchor_values)

    precedence = {"historical": 0, "generic": 1, "commodity": 2, "csv": 3}

    rows = []
    for year, factor in zip(years, factors):
        if year == reference_year:
            source = "historical"
        elif year in source_at_anchor:
            source = source_at_anchor[year]
        else:
            left_i = np.searchsorted(anchor_years, year) - 1
            right_i = left_i + 1
            left_source = source_at_anchor[int(anchor_years[left_i])]
            right_source = source_at_anchor[int(anchor_years[right_i])]
            strongest = max((left_source, right_source), key=lambda s: precedence[s])
            source = f"interpolated_{strongest}"

        rows.append((int(year), float(factor), source))

    return pd.DataFrame(
        rows, columns=["year", "projection_factor", "projection_source"]
    )


def project_production(
    reference_path: str | Path,
    reference_year: int,
    scenario_path: str | Path,
    output_path: str | Path,
) -> pd.DataFrame:
    """Validate scenario inputs and project historical commodity production."""
    reference_year = int(reference_year)
    reference = pd.read_parquet(reference_path)
    required = {"country", "commodity", "year", "production", "unit"}
    if missing := required - set(reference.columns):
        raise ValueError(
            f"Historical production is missing required columns: {sorted(missing)}"
        )
    reference = reference.loc[reference["year"].astype(int).eq(reference_year)].copy()
    if reference.empty:
        raise ValueError(
            f"No aggregated historical production rows found for reference year {reference_year}."
        )
    for column in ("country", "commodity"):
        reference[column] = reference[column].astype(str).str.strip()
    reference["production"] = pd.to_numeric(reference["production"], errors="raise")
    with open(scenario_path, encoding="utf-8") as handle:
        scenario = Scenario.model_validate(
            yaml.safe_load(handle),
            context={
                "reference_year": reference_year,
                "commodities": set(reference["commodity"]),
            },
        )
    projection_cfg = scenario.production_projection
    generic = {reference_year: 1.0, **projection_cfg.generic}
    commodity_curves = projection_cfg.commodities
    overrides = load_projection_overrides(
        projection_cfg.file,
        reference_year,
        known_pairs=set(zip(reference["country"], reference["commodity"])),
    )

    frames = []
    metadata_cols = [c for c in reference.columns if c not in {"year", "production"}]

    for row in reference.itertuples(index=False):
        country = str(row.country)
        commodity = str(row.commodity)

        group_overrides = overrides.loc[
            (overrides["country"] == country) & (overrides["commodity"] == commodity)
        ]

        curve = _interpolate_curve(
            reference_year=reference_year,
            generic_anchors=generic,
            commodity_anchors=commodity_curves.get(commodity),
            override_anchors=group_overrides,
        )

        base_production = float(row.production)
        curve["production"] = base_production * curve["projection_factor"]
        curve["reference_production"] = base_production
        curve["reference_year"] = reference_year

        row_dict = row._asdict()
        for col in metadata_cols:
            curve[col] = row_dict[col]

        frames.append(curve)

    projected = pd.concat(frames, ignore_index=True)
    preferred = [
        "country",
        "sector",
        "sector_name",
        "commodity",
        "year",
        "production",
        "unit",
        "projection_factor",
        "projection_source",
        "reference_year",
        "reference_production",
    ]
    columns = [c for c in preferred if c in projected.columns]
    columns += [c for c in projected.columns if c not in columns]
    projected = projected[columns]
    projected.sort_values(["country", "commodity", "year"], inplace=True)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    projected.to_parquet(output_path, index=False)
    return projected


def main() -> None:
    """Run production projection with the Snakemake job inputs."""
    project_production(
        snakemake.input.reference_production,
        snakemake.params.reference_year,
        snakemake.input.projection_input,
        snakemake.output.production,
    )


if __name__ == "__main__":
    sys.stderr = open(snakemake.log[0], "w", buffering=1)
    main()
