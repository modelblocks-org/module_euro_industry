"""Build regional allocation weights from industrial sites and fallback inputs."""

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rioxarray
from _schemas import validate_distribution_raster
from gregor.aggregate import aggregate_raster_to_polygon


def read_hotmaps(path: str) -> gpd.GeoDataFrame:
    """Read industrial site locations and emissions weights."""
    df = pd.read_csv(path, sep=";", index_col=0, low_memory=False)
    required = {"geom", "Subsector"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Hotmaps file is missing required columns: {sorted(missing)}")

    coords = df["geom"].astype("string").str.split(";", n=1, expand=True)
    if coords.shape[1] < 2:
        raise ValueError("Could not parse Hotmaps 'geom' column as '<SRID>;<WKT>'.")
    df["coordinates"] = coords[1]
    df = df[df["coordinates"].notna()].copy()

    geometry = gpd.GeoSeries.from_wkt(df["coordinates"], crs="EPSG:4326")
    gdf = gpd.GeoDataFrame(df, geometry=geometry, crs="EPSG:4326")
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()

    ets = pd.to_numeric(gdf.get("Emissions_ETS_2014"), errors="coerce")
    eprtr = pd.to_numeric(gdf.get("Emissions_EPRTR_2014"), errors="coerce")
    gdf["site_weight"] = ets.combine_first(eprtr)
    return gdf


def assign_sites_to_regions(
    hotmaps: gpd.GeoDataFrame, regions: gpd.GeoDataFrame
) -> gpd.GeoDataFrame:
    """Assign each industrial site to at most one geographic region."""
    joined = gpd.sjoin(
        hotmaps,
        regions[["region", "country", "geometry"]],
        how="inner",
        predicate="within",
    )
    if joined.index.duplicated().any():
        joined = joined[~joined.index.duplicated(keep="first")].copy()
    return joined


def normalized_region_key(
    facilities: pd.DataFrame, region_index: pd.Index
) -> pd.Series:
    """Return region shares summing to one using Hotmaps site emissions as weights."""
    if facilities.empty:
        return pd.Series(0.0, index=region_index, dtype=float)

    weights = pd.to_numeric(facilities["site_weight"], errors="coerce").copy()
    positive = weights[weights > 0]
    if positive.empty:
        weights = pd.Series(1.0, index=facilities.index)
    else:
        fill = float(positive.quantile(0.20))
        weights = weights.fillna(fill).clip(lower=0.0)
        if weights.sum() <= 0:
            weights = pd.Series(1.0, index=facilities.index)

    shares = weights / weights.sum()
    by_region = shares.groupby(facilities["region"]).sum()
    return by_region.reindex(region_index, fill_value=0.0)


def read_raster_weights(path: str, regions: gpd.GeoDataFrame) -> pd.DataFrame:
    """Sum first-band raster values with Gregor's pixel-centre assignment per region."""
    validate_distribution_raster(path, regions)
    weights = []
    with rioxarray.open_rasterio(path, masked=True) as raster:
        projected = regions.to_crs(raster.rio.crs)
        for index in range(len(projected)):
            region = projected.iloc[[index]]
            window = (
                raster.rio.clip_box(
                    *region.total_bounds, allow_one_dimensional_raster=True
                )
                .isel(band=0)
                .fillna(0)
            )
            weights.append(
                aggregate_raster_to_polygon(window, region, stats="sum")["sum"]
                .fillna(0)
                .iloc[0]
            )
    return regions[["region", "country"]].assign(weight=weights)


def generic_key_for_country(
    table: pd.DataFrame | None, country: str, region_index: pd.Index
) -> pd.Series | None:
    """Normalize available weights within one country's selected regions."""
    if table is None:
        return None

    subset = table[
        (table["country"] == country) & (table["region"].isin(region_index))
    ].copy()
    if subset.empty:
        return None

    weights = (
        subset.groupby("region", observed=True)["weight"]
        .sum()
        .reindex(region_index, fill_value=0.0)
    )
    weights = pd.to_numeric(weights, errors="coerce").fillna(0.0).clip(lower=0.0)
    if weights.sum() <= 0:
        return None
    return weights / weights.sum()


def choose_fallback(
    fallback_options: list[str],
    country: str,
    region_index: pd.Index,
    country_sites: pd.DataFrame,
    population: pd.DataFrame | None,
    distribution_raster: pd.DataFrame | None,
) -> tuple[pd.Series, str, int]:
    """Evaluate configured fallback options in order and return the first available key."""
    for option in fallback_options:
        if option == "generic_industry":
            key = normalized_region_key(country_sites, region_index)
            if float(key.sum()) > 0:
                return key / key.sum(), "generic_industry", int(len(country_sites))

        elif option == "population":
            key = generic_key_for_country(population, country, region_index)
            if key is not None:
                return key, "population", 0

        elif option == "distribution_raster":
            key = generic_key_for_country(distribution_raster, country, region_index)
            if key is not None:
                return key, "distribution_raster", 0

        elif option == "uniform":
            return (
                pd.Series(1.0 / len(region_index), index=region_index),
                "uniform",
                0,
            )

    raise ValueError(
        f"No spatial fallback could be constructed for country {country}. "
        "Add 'uniform' as the final fallback if an unconditional fallback is desired."
    )


def build_keys(
    regions: gpd.GeoDataFrame,
    hotmaps: gpd.GeoDataFrame,
    categories: list[str],
    fallback_options: list[str],
    population: pd.DataFrame | None = None,
    distribution_raster: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Construct normalized allocation keys for each country and category."""
    records: list[dict] = []

    for country in sorted(regions["country"].unique()):
        country_regions = regions.loc[regions["country"] == country, "region"]
        region_index = pd.Index(country_regions.tolist(), name="region")
        country_sites = hotmaps[hotmaps["country"] == country]

        for category in categories:
            facilities = country_sites[country_sites["Subsector"] == category]
            exact_key = normalized_region_key(facilities, region_index)

            if float(exact_key.sum()) > 0:
                key = exact_key / exact_key.sum()
                source = "hotmaps_subsector"
                n_sites = int(len(facilities))
            else:
                key, source, n_sites = choose_fallback(
                    fallback_options=fallback_options,
                    country=country,
                    region_index=region_index,
                    country_sites=country_sites,
                    population=population,
                    distribution_raster=distribution_raster,
                )

            for region, value in key.items():
                records.append(
                    {
                        "country": country,
                        "region": region,
                        "spatial_category": category,
                        "key": float(value),
                        "source": source,
                        "n_sites": n_sites,
                    }
                )

    out = pd.DataFrame(records)
    sums = out.groupby(["country", "spatial_category"], observed=True)["key"].sum()
    if not np.allclose(sums.values, 1.0, atol=1e-9):
        bad = sums[~np.isclose(sums, 1.0, atol=1e-9)]
        raise ValueError("Spatial keys do not sum to one:\n" + bad.to_string())
    return out


def main() -> None:
    """Load spatial inputs and write regional distribution keys."""
    fallback_options = snakemake.params.fallback_options
    regions = gpd.read_parquet(snakemake.input.regions)
    hotmaps = read_hotmaps(snakemake.input.hotmaps)
    hotmaps = assign_sites_to_regions(hotmaps, regions)

    population = None
    if snakemake.input.get("population"):
        population = read_raster_weights(snakemake.input.population, regions)

    distribution_raster = None
    if snakemake.input.get("distribution_raster"):
        distribution_raster = read_raster_weights(
            snakemake.input.distribution_raster, regions
        )

    categories = sorted(
        {
            "Iron and steel",
            "Cement",
            "Chemical industry",
            "Glass",
            "Paper and printing",
            "Non-ferrous metals",
            "Non-metallic mineral products",
            "Other non-classified",
        }
    )

    keys = build_keys(
        regions=regions,
        hotmaps=hotmaps,
        categories=categories,
        fallback_options=fallback_options,
        population=population,
        distribution_raster=distribution_raster,
    )

    Path(snakemake.output.distribution_keys).parent.mkdir(parents=True, exist_ok=True)
    keys.to_parquet(snakemake.output.distribution_keys, index=False)


if __name__ == "__main__":
    sys.stderr = open(snakemake.log[0], "w", buffering=1)
    main()
