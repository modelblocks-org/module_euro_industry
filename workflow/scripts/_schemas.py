"""Schemas for scenario YAML, technology YAML, user CSVs, geographic shapes, and rasters."""

from copy import deepcopy
from typing import Annotated

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from pandera import pandas as pa
from pandera.typing.geopandas import GeoSeries
from pandera.typing.pandas import Series
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)
from rasterio.errors import RasterioIOError
from shapely.geometry import MultiPolygon, Polygon

HISTORICAL_TECH = "HISTORICAL"
NonNegativeFinite = Annotated[FiniteFloat, Field(ge=0)]
PositiveFinite = Annotated[FiniteFloat, Field(gt=0)]
Share = Annotated[FiniteFloat, Field(ge=0, le=1)]
Name = Annotated[str, StringConstraints(pattern=r"\S")]
YearValues = dict[int, NonNegativeFinite]
Selector = str | list[str] | None


def validate_shares(shares: dict[str, float], label: str, tol: float = 1e-6) -> None:
    """Require shares between zero and one, summing to one."""
    values = np.array(list(shares.values()), dtype=float)
    if (~np.isfinite(values) | (values < 0) | (values > 1)).any():
        raise ValueError(f"{label}: shares must be finite and between zero and one.")
    if not np.isclose(values.sum(), 1.0, atol=tol, rtol=0):
        raise ValueError(f"{label}: shares sum to {values.sum():.8f}, expected 1.0.")


def _validate_year_values(
    entries: dict[str, YearValues], info: ValidationInfo, section: str, shares=False
):
    reference_year = (info.context or {}).get("reference_year")
    years = set().union(*(values.keys() for values in entries.values()))
    for name, values in entries.items():
        field = f"{section}: {name}"
        if not name.strip():
            raise ValueError(f"{section}: names must not be empty.")
        if not values:
            raise ValueError(f"{field}: specify a value for at least one year.")
        if reference_year is not None:
            invalid_years = sorted(year for year in values if year <= reference_year)
            if invalid_years:
                raise ValueError(
                    f"{field}: years {invalid_years} must be later than reference year {reference_year}."
                )
        if shares and values.keys() != years:
            raise ValueError(
                f"{field}: missing shares for years {sorted(years - values.keys())}."
            )
    if shares:
        if not entries:
            raise ValueError(
                f"{section}: specify at least one entry with shares by year."
            )
        for year in sorted(years):
            validate_shares(
                {name: values[year] for name, values in entries.items()},
                f"{section}, year {year} ({', '.join(entries)})",
            )


class InputModel(BaseModel):
    """Reject misspelled fields in structured YAML sections."""

    model_config = ConfigDict(extra="forbid")


class ProcessTransformation(InputModel):
    """Process selectors and a complete technology mix for each specified year."""

    commodity: Selector
    production_route: Selector
    process: str | None = None
    processes: str | list[str] | None = None
    use_type: Selector
    countries: Selector = None
    technologies: dict[str, YearValues]

    @model_validator(mode="after")
    def selectors_and_shares(self, info: ValidationInfo):
        """Require one nonempty process selector and a historical remainder."""
        # Require exactly one nonempty process selector.
        if (self.process is None) == (self.processes is None):
            raise ValueError("Define exactly one of 'process' or 'processes'.")
        selected = self.process if self.process is not None else self.processes
        names = [selected] if isinstance(selected, str) else selected
        if not names or any(not name.strip() for name in names):
            raise ValueError("Process selector requires at least 1 nonempty name.")
        # Require an explicit historical technology share.
        if HISTORICAL_TECH not in self.technologies:
            raise ValueError(
                "Technology shares must include HISTORICAL (zero if fully replaced)."
            )
        # Check technology years and share totals.
        _validate_year_values(self.technologies, info, "technologies", shares=True)
        return self


class CarrierShare(InputModel):
    """Carrier fraction in a replacement process."""

    share: Share


class Intensity(InputModel):
    """Energy intensity in MWh/t product with an explicit use type."""

    value: NonNegativeFinite
    use_type: Name


class ProcessDefinition(InputModel):
    """Efficiency-based replacement, route intensities, or both."""

    efficiency: PositiveFinite | None = None
    carriers: dict[Name, Share | CarrierShare] | None = None
    intensities: dict[Name, NonNegativeFinite | Intensity] | None = None

    @model_validator(mode="after")
    def performance(self):
        """Require complete efficiency/carrier pairs or nonempty intensities."""
        if (self.efficiency is None) != (self.carriers is None):
            raise ValueError("Define both efficiency and carriers.")
        if self.carriers is not None:
            validate_shares(
                {
                    carrier: value.share if isinstance(value, CarrierShare) else value
                    for carrier, value in self.carriers.items()
                },
                "Carrier shares",
            )
        if self.intensities is not None and not self.intensities:
            raise ValueError("Intensities must be nonempty.")
        if self.efficiency is None and self.intensities is None:
            raise ValueError("Define efficiency/carriers or intensities.")
        return self


class InheritedUseTypes(InputModel):
    """Historical route and use types retained by a new production route."""

    production_route: Name
    use_types: Name | Annotated[list[Name], Field(min_length=1)]


class RouteDefinition(InputModel):
    """New route assembled from intensity-based processes."""

    commodity: Name
    processes: list[Name] = Field(min_length=1)
    inherit_use_types_from: InheritedUseTypes | None = None


class Technologies(InputModel):
    """Technology performance assumptions and new-route process references."""

    processes: dict[Name, ProcessDefinition]
    production_routes: dict[Name, RouteDefinition]

    @model_validator(mode="after")
    def definitions(self):
        """Require route processes to define intensities in MWh/t product."""
        for name, route in self.production_routes.items():
            for process in route.processes:
                definition = self.processes.get(process)
                if definition is None or not definition.intensities:
                    raise ValueError(
                        f"New route {name}: {process} must define nonempty intensities in MWh/t product."
                    )
        return self


class ProductionProjection(InputModel):
    """Generic and commodity projection anchors with optional CSV overrides."""

    generic: YearValues
    commodities: dict[Name, YearValues] = Field(default_factory=dict)
    file: str | None = None

    @field_validator("commodities", mode="before")
    @classmethod
    def empty_commodities(cls, value):
        """Preserve YAML null as an empty optional commodity mapping."""
        return {} if value is None else value

    @model_validator(mode="after")
    def years(self, info: ValidationInfo):
        """Require nonempty future anchor curves."""
        _validate_year_values({"generic": self.generic}, info, "production_projection")
        _validate_year_values(
            self.commodities, info, "production_projection.commodities"
        )
        return self


class Scenario(InputModel):
    """Scenario assumptions and references to historical data and technologies."""

    name: str | None = None
    description: str | None = None
    production_projection: ProductionProjection
    process_transformations: list[ProcessTransformation]
    route_shares: dict[str, dict[str, YearValues]]

    @model_validator(mode="after")
    def shares_and_references(self, info: ValidationInfo):
        """Check specified years, share totals, and references to other inputs."""
        # Check production route years and share totals.
        for commodity, routes in self.route_shares.items():
            _validate_year_values(
                routes, info, f"route_shares.{commodity}", shares=True
            )
        context = info.context or {}
        # Require scenario commodities to exist in historical production.
        if "commodities" in context:
            named = set(self.production_projection.commodities) | set(self.route_shares)
            unknown = named - set(context["commodities"])
            if unknown:
                raise ValueError(
                    f"Scenario contains commodities absent from historical production: {sorted(unknown)}."
                )
        technologies = context.get("technologies")
        if technologies is not None:
            # Require replacement technologies to define efficiency and carriers.
            for transformation in self.process_transformations:
                for name in transformation.technologies.keys() - {HISTORICAL_TECH}:
                    definition = technologies.processes.get(name)
                    if definition is None or definition.efficiency is None:
                        raise ValueError(
                            f"Replacement process '{name}' must define efficiency and carriers."
                        )
            # Require routes to exist in historical data or technology definitions.
            if "historical_routes" in context:
                for commodity, routes in self.route_shares.items():
                    known = set(context["historical_routes"].get(commodity, ())) | {
                        "BASE_ROUTE"
                    }
                    known |= {
                        name
                        for name, route in technologies.production_routes.items()
                        if route.commodity == commodity
                    }
                    unknown = routes.keys() - known
                    if unknown:
                        raise ValueError(
                            f"Undefined production routes for {commodity}: {sorted(unknown)}."
                        )
        return self


def _known_pairs(table, columns, known):
    return pd.Series(
        pd.MultiIndex.from_frame(table[columns]).isin(known), index=table.index
    )


class ProjectionOverridesSchema(pa.DataFrameModel):
    """Unique country/commodity/year factors in the optional projection CSV."""

    country: Series[str] = pa.Field(str_length={"min_value": 1})
    commodity: Series[str] = pa.Field(str_length={"min_value": 1})
    # Validate before casting to int, which would silently truncate fractions.
    year: Series[float]
    value: Series[float] = pa.Field(ge=0)

    class Config:
        """Coerce CSV values and reject duplicate country/commodity/year entries."""

        coerce = True
        unique = ["country", "commodity", "year"]

    @pa.check("value")
    def finite_values(cls, values):
        """Require finite projection factors."""
        return np.isfinite(values)

    @pa.check("year")
    def integer_years(cls, values):
        """Require integer years."""
        return values.mod(1).eq(0)

    @classmethod
    def validate_for_year(cls, table, reference_year, known_pairs=None):
        """Check future years and historical production coverage."""
        schema = deepcopy(cls.to_schema())
        schema.columns["year"].checks.append(pa.Check.greater_than(reference_year))
        if known_pairs is not None:
            schema.checks.append(
                pa.Check(
                    lambda frame: _known_pairs(
                        frame, ["country", "commodity"], known_pairs
                    ),
                    error="Projection country/commodity pairs must exist in historical production.",
                )
            )
        return schema.validate(table, lazy=True)


class ShapesSchema(pa.DataFrameModel):
    """Regions with unique names, valid boundaries and at least one land region."""

    shape_id: Series[str] = pa.Field(unique=True, str_length={"min_value": 1})
    country_id: Series[str] = pa.Field(str_matches=r"^[A-Z]{3}$")
    shape_class: Series[str] = pa.Field(str_length={"min_value": 1})
    geometry: GeoSeries

    class Config:
        """Coerce declared column types and allow additional columns."""

        coerce = True
        strict = False

    @classmethod
    def validate_for_year(
        cls, table: pd.DataFrame, reference_year: int
    ) -> pd.DataFrame:
        """Check shapes and the Swiss data coverage for the selected year."""
        schema = deepcopy(cls.to_schema())
        if reference_year < 2014:
            schema.checks.append(
                pa.Check(
                    lambda frame: (
                        not (
                            frame["shape_class"].eq("land")
                            & frame["country_id"].eq("CHE")
                        ).any()
                    ),
                    error="Switzerland requires a historical reference year of 2014 or later.",
                )
            )
        return schema.validate(table, lazy=True)

    @pa.check("shape_class")
    def has_land_regions(cls, s: Series[str]):
        """Require at least one land region, rejecting empty inputs too."""
        return (s == "land").any()

    @pa.check("geometry", element_wise=True)
    def valid_boundaries(cls, geometry):
        """Require nonempty, valid polygons."""
        return (
            isinstance(geometry, (Polygon, MultiPolygon))
            and not geometry.is_empty
            and geometry.is_valid
        )

    @pa.dataframe_check
    def has_crs(cls, table):
        """Require a coordinate system so regions can be mapped correctly."""
        return table.crs is not None


def validate_distribution_raster(path: str, regions: gpd.GeoDataFrame) -> None:
    """Require coverage and finite, nonnegative first-band weights, except NoData."""
    try:
        source = rasterio.open(path)
    except RasterioIOError as exc:
        raise ValueError(f"Distribution raster {path}: cannot open raster.") from exc

    with source:
        if source.crs is None:
            raise ValueError(f"Distribution raster {path}: a defined CRS is required.")
        if source.count < 1:
            raise ValueError(
                f"Distribution raster {path}: at least one band is required."
            )
        projected = regions.to_crs(source.crs)
        footprint = Polygon(
            [
                source.transform @ corner
                for corner in (
                    (0, 0),
                    (source.width, 0),
                    (source.width, source.height),
                    (0, source.height),
                )
            ]
        )
        # Allow sub-pixel roundoff when boundary coordinates are reprojected.
        pixel_size = max(
            np.hypot(source.transform.a, source.transform.d),
            np.hypot(source.transform.b, source.transform.e),
        )
        footprint = footprint.buffer(pixel_size * 1e-7)
        uncovered = projected.loc[
            ~projected.geometry.map(footprint.covers), "region"
        ].tolist()
        if uncovered:
            raise ValueError(
                f"Distribution raster {path}: footprint must fully cover all regions; "
                f"incomplete coverage for {uncovered}."
            )
        # Read native blocks to avoid loading a potentially large raster at once.
        for _, window in source.block_windows(1):
            values = source.read(1, window=window, masked=True).compressed()
            if np.iscomplexobj(values) or not np.isfinite(values).all():
                raise ValueError(
                    f"Distribution raster {path}: first-band values must be finite real numbers "
                    "outside declared NoData cells."
                )
            if (values < 0).any():
                raise ValueError(
                    f"Distribution raster {path}: first-band values must be nonnegative "
                    "outside declared NoData cells."
                )
