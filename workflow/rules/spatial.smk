rule clip_distribution_raster:
    input:
        raster="<distribution_raster>",
        like_vector=rules.prepare_shapes.output.shapes,
    output:
        path=temp("<resources>/automatic/shapes/{shapes}/distribution_raster.tif"),
    log:
        "<logs>/{shapes}/spatial/clip_distribution_raster.log",
    wrapper:
        "v9.16.0/geo/rasterio/clip"


rule build_industrial_distribution_keys:
    input:
        regions=rules.prepare_shapes.output.shapes,
        hotmaps="<resources>/automatic/hotmaps.csv",
        distribution_raster=(
            rules.clip_distribution_raster.output.path
            if "distribution_raster"
            in config["spatial_disaggregation"]["fallback_options"]
            else []
        ),
    output:
        distribution_keys="<industrial_distribution_keys>",
    log:
        "<logs>/{shapes}/spatial/build_industrial_distribution_keys.log",
    conda:
        "../envs/module.yaml"
    params:
        fallback_options=config["spatial_disaggregation"]["fallback_options"],
    script:
        "../scripts/build_spatial_distribution_keys.py"


rule disaggregate_industrial_energy_demand:
    input:
        data="<national_industrial_energy_demand>",
        distribution_keys=rules.build_industrial_distribution_keys.output.distribution_keys,
    output:
        data="<industrial_energy_demand>",
    log:
        "<logs>/{shapes}/{scenario}/spatial/disaggregate_industrial_energy_demand.log",
    conda:
        "../envs/module.yaml"
    params:
        value_column="demand",
        years=config["spatial_disaggregation"]["years"],
    script:
        "../scripts/disaggregate_industrial_data.py"


rule disaggregate_route_production:
    input:
        data="<national_route_production>",
        distribution_keys=rules.build_industrial_distribution_keys.output.distribution_keys,
    output:
        data="<route_production>",
    log:
        "<logs>/{shapes}/{scenario}/spatial/disaggregate_route_production.log",
    conda:
        "../envs/module.yaml"
    params:
        value_column="route_production",
        years=config["spatial_disaggregation"]["years"],
    script:
        "../scripts/disaggregate_industrial_data.py"


rule spatial_all:
    input:
        rules.disaggregate_industrial_energy_demand.output,
        rules.disaggregate_route_production.output,
    output:
        touch("<results>/{shapes}/{scenario}/spatial/.spatial_complete"),
    conda:
        "../envs/module.yaml"
