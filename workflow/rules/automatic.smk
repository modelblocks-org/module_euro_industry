"""Rules for automatically downloaded source datasets."""

CURL_ARGS = "--fail --silent --show-error --location --retry 5 --retry-delay 5 --retry-all-errors --continue-at -"


rule download_all:
    """Download and extract all external datasets used by the original workflow."""
    input:
        "<resources>/automatic/eurostat.zip",
        "<resources>/automatic/jrc_idees.zip",
        "<resources>/automatic/hotmaps.csv",
        "<resources>/automatic/ammonia/usgs.xlsx",
        "<resources>/automatic/ammonia/plants.csv",
        "<resources>/automatic/GEM_SPT.xlsx",
        # FIXME:  file cannot be found
        # "<resources>/automatic/cement_non_eu.csv",
        "<resources>/automatic/non_eu/refineries.csv",
        "<resources>/automatic/CHE_industry.csv",
        "<resources>/automatic/eurostat",
        "<resources>/automatic/jrc_idees",
    output:
        touch("<resources>/automatic/.downloads_complete"),
    conda:
        "../envs/module.yaml"


rule download_eurostat:
    output:
        eurostat="<resources>/automatic/eurostat.zip",
    log:
        "<logs>/automatic/download_eurostat.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["eurostat"],
    message:
        "Download stable Eurostat energy balances."
    shell:
        "curl {params.curl_args} --output {output.eurostat:q} {params.url:q} 2> {log:q}"


rule download_jrc_idees:
    output:
        jrc="<resources>/automatic/jrc_idees.zip",
    log:
        "<logs>/automatic/download_jrc_idees.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["jrc_idees"],
    message:
        "Download the JRC-IDEES dataset."
    shell:
        "curl {params.curl_args} --output {output.jrc:q} {params.url:q} 2> {log:q}"


rule download_hotmaps:
    output:
        hotmaps="<resources>/automatic/hotmaps.csv",
    log:
        "<logs>/automatic/download_hotmaps.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["hotmaps"],
    message:
        "Download the Hotmaps energy-intensive industry dataset."
    shell:
        "curl {params.curl_args} --output {output.hotmaps:q} {params.url:q} 2> {log:q}"


rule download_ammonia_usgs:
    output:
        usgs="<resources>/automatic/ammonia/usgs.xlsx",
    log:
        "<logs>/automatic/download_ammonia_usgs.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["ammonia"]["usgs"],
    message:
        "Download the U.S. Geological Survey ammonia dataset."
    shell:
        "curl {params.curl_args} --output {output.usgs:q} {params.url:q} 2> {log:q}"


rule download_ammonia_plants:
    output:
        pypsa="<resources>/automatic/ammonia/plants.csv",
    log:
        "<logs>/automatic/download_ammonia_plants.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["ammonia"]["plants"],
    message:
        "Download ammonia plants collected by PyPSA-Eur."
    shell:
        "curl {params.curl_args} --output {output.pypsa:q} {params.url:q} 2> {log:q}"


rule download_GEM_SPT:
    output:
        gem="<resources>/automatic/GEM_SPT.xlsx",
    log:
        "<logs>/automatic/download_GEM_SPT.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["GEM_SPT"],
    message:
        "Download the Global Energy Monitor Steel Plant Tracker."
    shell:
        "curl {params.curl_args} --output {output.gem:q} {params.url:q} 2> {log:q}"


rule download_cement_non_eu:
    output:
        pypsa="<resources>/automatic/cement_non_eu.csv",
    log:
        "<logs>/automatic/download_cement_non_eu.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["non_eu"]["cement"],
    message:
        "Download non-EU cement plants collected by PyPSA-Eur."
    shell:
        "curl {params.curl_args} --output {output.pypsa:q} {params.url:q} 2> {log:q}"


rule download_refineries_non_eu:
    output:
        pypsa="<resources>/automatic/non_eu/refineries.csv",
    log:
        "<logs>/automatic/download_refineries_non_eu.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["non_eu"]["refineries"],
    message:
        "Download non-EU refineries collected by PyPSA-Eur."
    shell:
        "curl {params.curl_args} --output {output.pypsa:q} {params.url:q} 2> {log:q}"


rule download_CHE_industry:
    output:
        pypsa="<resources>/automatic/CHE_industry.csv",
    log:
        "<logs>/automatic/download_CHE_industry.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=internal["resources"]["automatic"]["CHE_industry"],
    message:
        "Download Swiss industrial production by subsector."
    shell:
        "curl {params.curl_args} --output {output.pypsa:q} {params.url:q} 2> {log:q}"


rule unzip_eurostat:
    input:
        "<resources>/automatic/eurostat.zip",
    output:
        extracted=directory("<resources>/automatic/eurostat"),
    log:
        "<logs>/automatic/unzip_eurostat.log",
    conda:
        "../envs/module.yaml"
    message:
        "Extract Eurostat energy balances."
    script:
        "../scripts/unzip.py"


rule unzip_jrc_idees:
    input:
        "<resources>/automatic/jrc_idees.zip",
    output:
        extracted=directory("<resources>/automatic/jrc_idees"),
    log:
        "<logs>/automatic/unzip_jrc_idees.log",
    conda:
        "../envs/module.yaml"
    message:
        "Extract JRC-IDEES."
    script:
        "../scripts/unzip.py"


rule download_ghsl_population:
    output:
        population=temp("<resources>/automatic/ghsl/population_{year}.zip"),
    log:
        "<logs>/automatic/download_ghsl_population_{year}.log",
    conda:
        "../envs/module.yaml"
    params:
        curl_args=CURL_ARGS,
        url=lambda wildcards: internal["resources"]["automatic"][
            "ghsl_population"
        ].format(year=wildcards.year),
    shell:
        "curl {params.curl_args} --output {output.population:q} {params.url:q} 2> {log:q}"


rule unpack_ghsl_population:
    input:
        "<resources>/automatic/ghsl/population_{year}.zip",
    output:
        population="<resources>/automatic/ghsl/population_{year}.tif",
    log:
        "<logs>/automatic/unpack_ghsl_population_{year}.log",
    params:
        internal_paths=lambda wildcards: f"GHS_WUP_POP_E{wildcards.year}_GLOBE_R2025A_54009_1000_V1_0.tif",
    wrapper:
        "v9.19.4/utils/libarchive/extract"
