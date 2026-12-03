"""Input helpers included in the Snakemake workflow namespace."""


def population_input(wildcards):
    """Require the unpacked GHSL grid only when population is enabled."""
    population = config["spatial_disaggregation"]["population"]
    if population["enabled"]:
        return f"<resources>/automatic/ghsl/population_{population['year']}.tif"
    return []


def distribution_raster_input(wildcards):
    """Require the user-provided raster only when enabled in the module config."""
    if config["spatial_disaggregation"]["distribution_raster"]["enabled"]:
        return "<distribution_raster>"
    return []
