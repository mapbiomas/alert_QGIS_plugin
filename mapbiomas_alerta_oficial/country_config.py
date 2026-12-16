# -*- coding: utf-8 -*-
"""Catalog of countries and services used by the plugin.

A country should only be marked enabled once its endpoint and attribute
schema have been verified. This lets the UI track MapBiomas Alerta's
expansion without scattering conditionals through the code.
"""

# Fields that are Brazil-specific *by definition* — terms from
# Brazilian law and public administration with no equivalent elsewhere
# (quilombola is a category under Brazilian law; the federal/state/
# municipal protection split comes from SNUC; "Amazônia Legal" and
# "MATOPIBA" are Brazilian government-defined regions). No live
# verification is needed since these are impossible elsewhere by
# construction, not just unlikely. The GraphQL schema itself can't be
# used to detect this (it's identical across countries), so this list
# must stay explicit. For everything else, availability is checked
# against real data via MapBiomasApiClient.crossing_availability()
# (API summary counters, e.g. conservationUnitsCount) rather than
# guessed from the schema.
BRAZIL_ONLY_CROSSING_FIELDS = (
    "crossedQuilombos",
    "crossedFederalProtectedAreaIntegralProtections",
    "crossedFederalProtectedAreaSustainableUses",
    "crossedStateProtectedAreaIntegralProtections",
    "crossedStateProtectedAreaSustainableUses",
    "crossedMunicipalityProtectedAreaIntegralProtections",
    "crossedMunicipalityProtectedAreaSustainableUses",
    "crossedSpecialTerritories",
    # Settlements (INCRA), Legal Reserve and APP are categories from
    # Brazil's Forest Code and land-reform system.
    "crossedSettlements",
    "crossedLegalReservesArea",
    "crossedPermanentProtectedArea",
    # Conservation Units (SNUC) and forest management plans are Brazilian
    # categories; other countries expose their own protected-area types.
    "crossedConservationUnits",
    "crossedForestManagementsArea",
)

# Brazilian crossings not offered in the plugin (crossing filter, charts,
# overlap summary): forest management, APP, Legal Reserve and geoparks
# (river sources are also hidden, see HIDDEN_INTERSECTION_HINTS).
HIDDEN_BRAZIL_CROSSING_FIELDS = (
    "crossedForestManagementsArea",
    "crossedPermanentProtectedArea",
    "crossedLegalReservesArea",
    "crossedGeoparks",
)

# Match these Brazilian alertIntersections categories by fragments of
# their type key or label, case-insensitively.
HIDDEN_INTERSECTION_HINTS = (
    "FOREST_MANAGEMENT", "MANEJO",
    "PERMANENT_PROTECT", "PRESERVACAO_PERMANENTE", "PRESERVAÇÃO PERMANENTE",
    "LEGAL_RESERVE", "RESERVA_LEGAL", "RESERVA LEGAL",
    "GEOPARK", "GEOPARQUE",
    "RIVER_SOURCE", "NASCENTE", "NACIENTE",
)

# Rural property registry is available for Brazil (CAR) and Colombia
# (cadastre).
NO_RURAL_REGISTRY_CROSSING_FIELDS = (
    "ruralPropertiesTotal",
)

# Not Brazil-specific, but no API summary counter exists to confirm
# them elsewhere (see MapBiomasApiClient.CROSSING_AVAILABILITY_COUNTS).
# Restricted to Brazil until a verification method exists — neither
# shows up in the alertIntersections of the other countries either.
UNVERIFIABLE_CROSSING_FIELDS = (
    "crossedBiosphereReserves",
    "crossedGeoparks",
)

# crossed*/…List fields restricted to Brazil are omitted elsewhere to
# avoid empty layer columns.
BRAZIL_ONLY_ANALYTIC_FIELDS = (
    # Other countries expose indigenous territories through their own
    # crossing types, avoiding duplicate Brazilian-labeled fields.
    "crossedIndigenousLands",
    "crossedIndigenousLandsArea",
    "crossedIndigenousLandsList",
    "crossedConservationUnits",
    "crossedConservationUnitsArea",
    "crossedConservationUnitsList",
    "crossedSettlements",
    "crossedSettlementsArea",
    "crossedSettlementsList",
    "crossedQuilombos",
    "crossedQuilombosArea",
    "crossedQuilombosList",
    "crossedBiosphereReserves",
    "crossedBiosphereReservesArea",
    "crossedForestManagementsActivities",
    "crossedForestManagementsArea",
    "crossedForestManagementsList",
    "crossedFederalProtectedAreaIntegralProtections",
    "crossedFederalProtectedAreaIntegralProtectionsArea",
    "crossedFederalProtectedAreaSustainableUses",
    "crossedFederalProtectedAreaSustainableUsesArea",
    "crossedStateProtectedAreaIntegralProtections",
    "crossedStateProtectedAreaIntegralProtectionsArea",
    "crossedStateProtectedAreaSustainableUses",
    "crossedStateProtectedAreaSustainableUsesArea",
    "crossedMunicipalityProtectedAreaIntegralProtections",
    "crossedMunicipalityProtectedAreaIntegralProtectionsArea",
    "crossedMunicipalityProtectedAreaSustainableUses",
    "crossedMunicipalityProtectedAreaSustainableUsesArea",
    "crossedPermanentProtectedArea",
    "crossedPermanentProtectedAreaTotal",
    "crossedPermanentProtectedAreaList",
    "crossedLegalReservesArea",
    "crossedLegalReservesTotal",
    "crossedLegalReservesList",
    "crossedSpecialTerritories",
    "crossedSpecialTerritoriesArea",
    "crossedGeoparks",
    "crossedGeoparksArea",
)

NO_RURAL_REGISTRY_ANALYTIC_FIELDS = (
    "ruralPropertiesCodes",
    "ruralPropertiesTotal",
)

# Labels for each country's alertIntersections types. The API's "name"
# field holds the data source, so the plugin supplies national terms that
# do not follow the panel language. Unknown types fall back to their key.
# Territorial context types: they cross (nearly) every alert, so they're
# kept as crossings (filter, Details tab) but left out of the overlap
# summary count.
INTERSECTION_CONTEXT_TYPES = frozenset((
    "COUNTRY",
    "DEPARTMENT",
    "PROVINCE",
    "DISTRICT",
    "MUNICIPALITY",
    "REGION",
    "BIOME",
    "ECOREGION",
    "ECOZONE",
    "ISLAND",
    "WATERSHED",
    "WATERSHED_LEVEL_1",
    "WATERSHED_LEVEL_2",
    "WATERSHED_LEVEL_3",
    "WATERSHED_LEVEL_4",
))

INTERSECTION_LABELS_PE = {
    "COUNTRY": "País",
    "DEPARTMENT": "Departamento",
    "PROVINCE": "Provincia",
    "DISTRICT": "Distrito",
    "AMAZONIA_REGION": "Región Amazónica",
    "ECOZONE": "Ecozona",
    "WATERSHED_LEVEL_1": "Cuenca hidrográfica (nivel 1)",
    "WATERSHED_LEVEL_2": "Cuenca hidrográfica (nivel 2)",
    "WATERSHED_LEVEL_3": "Cuenca hidrográfica (nivel 3)",
    "WATERSHED_LEVEL_4": "Cuenca hidrográfica (nivel 4)",
    "NATURAL_PROTECTED_AREA": "Área Natural Protegida",
    "BUFFER_ZONE": "Zona de Amortiguamiento",
    "NATIVE_TITLED_COMMUNITY": "Comunidad Nativa Titulada",
    "TITLED_PEASANT_COMMUNITY": "Comunidad Campesina Titulada",
    "INDIGENOUS_RESERVE": "Reserva Indígena",
    "TITLE_OR_EXPANSION_REQUEST": "Solicitud de Titulación o Ampliación",
}
INTERSECTION_LABELS_BO = {
    "COUNTRY": "País",
    "DEPARTMENT": "Departamento",
    "MUNICIPALITY": "Municipio",
    "REGION": "Región",
    "BIOME": "Bioma",
    "ECOREGION": "Ecorregión",
    "NATIONAL_PROTECTED_AREA": "Área Protegida Nacional",
    "SUBNATIONAL_PROTECTED_AREA": "Área Protegida Subnacional",
    "INDIGENOUS_TERRITORY": "Territorio Indígena",
    "RAMSAR_SITE": "Sitio Ramsar",
}
INTERSECTION_LABELS_CO = {
    "COUNTRY": "País",
    "DEPARTMENT": "Departamento",
    "MUNICIPALITY": "Municipio",
    "REGION": "Región",
    "BIOME": "Bioma",
    "WATERSHED_LEVEL_1": "Cuenca hidrográfica (nivel 1)",
    "WATERSHED_LEVEL_2": "Cuenca hidrográfica (nivel 2)",
    "WATERSHED_LEVEL_3": "Cuenca hidrográfica (nivel 3)",
    "NATIONAL_NATURAL_PROTECTED_AREA": "Área Natural Protegida Nacional",
    "DEPARTMENTAL_NATURAL_PROTECTED_AREA": (
        "Área Natural Protegida Departamental"
    ),
    "INDIGENOUS_RESERVE": "Resguardo Indígena",
    "COMMUNITY_COUNCIL": "Consejo Comunitario",
    "FOREST_RESERVE": "Reserva Forestal",
    "PEASANT_RESERVE_ZONE": "Zona de Reserva Campesina",
    "RAMSAR_SITES": "Sitio Ramsar",
    "TPR": "Catastro Rural",
    "RAISG_LIMIT": "Límite Amazónico (RAISG)",
    "CHOCO_BIOGEOGRAPHIC": "Chocó Biogeográfico",
    "TROPICAL_DRY_FOREST": "Bosque Seco Tropical",
}
INTERSECTION_LABELS_ID = {
    "PROVINCE": "Province",
    "DISTRICT": "District",
    "ISLAND": "Island",
    "WATERSHED": "Watershed",
    "NATIONAL_PARK": "National Park",
    "FOREST_MORATORIUM": "Forest Moratorium Area",
    "KEY_BIODIVERSITY_AREA": "Key Biodiversity Area",
    "NEW_INDONESIA_CAPITAL": "New Indonesia Capital",
}

def intersection_group_fields(labels):
    """[(type, field, label)] for the crossing types that get their own
    layer columns (names, total area and per-territory areas), so charts
    can compare territories of each type. Context types (country,
    department, watersheds…) are left out, as in the overlap summary.
    Fields are numbered in table order (Cz01, Cz02…) to stay short and
    stable for Shapefile exports."""
    items = [
        (type_key, label) for type_key, label in (labels or {}).items()
        if type_key not in INTERSECTION_CONTEXT_TYPES
    ]
    return [
        (type_key, "Cz%02d" % (index + 1), label)
        for index, (type_key, label) in enumerate(items)
    ]


# Detection-source enum values (SourceTypes) as spelled in the API docs,
# mapped to the spelling used in the "sources" lists below. The two
# don't match for these Brazilian sources, so the label is found under
# either name, whichever the connected API returns.
SOURCE_VALUE_ALIASES = {
    "ProdesAmz": "ProdesAmazonia",
    "ProdesCerr": "ProdesCerrado",
    "Siradx": "SiradX",
}


# Quick area-of-interest filter, sourced from territoryOptions (see
# MapBiomasApiClient.biome_territories). Indonesia's API has no biome
# category, so it uses Province instead.
AREA_CATEGORY_BIOME = {
    "match": "biom",
    "label": "Bioma",
    "tooltip": "Um ou mais biomas, sem precisar carregar uma camada vetorial.",
    "combo_placeholder": "Selecione um ou mais biomas",
    "help_text": (
        "Limita a busca aos biomas escolhidos. O recorte é feito pela "
        "própria API da plataforma, com contagem e área exatas."
    ),
    "hint_text": "Entre na API para carregar a lista de biomas.",
    "unavailable_template": (
        "Não foi possível carregar a lista de biomas da API ({}). Use "
        "uma camada vetorial do bioma como área de interesse."
    ),
    "required_warning": "Selecione ao menos um bioma para a busca.",
    "not_found_label": "bioma",
}

AREA_CATEGORY_PROVINCE = {
    "match": "provin",
    "label": "Província",
    "tooltip": (
        "Uma ou mais províncias, sem precisar carregar uma camada vetorial."
    ),
    "combo_placeholder": "Selecione uma ou mais províncias",
    "help_text": (
        "Limita a busca às províncias escolhidas. O recorte é feito pela "
        "própria API da plataforma, com contagem e área exatas."
    ),
    "hint_text": "Entre na API para carregar a lista de províncias.",
    "unavailable_template": (
        "Não foi possível carregar a lista de províncias da API ({}). Use "
        "uma camada vetorial da província como área de interesse."
    ),
    "required_warning": "Selecione ao menos uma província para a busca.",
    "not_found_label": "província",
}

AREA_CATEGORY_ECOZONE = {
    "match": "ecozone",
    "label": "Ecozona",
    "tooltip": (
        "Uma ou mais ecozonas, sem precisar carregar uma camada vetorial."
    ),
    "combo_placeholder": "Selecione uma ou mais ecozonas",
    "help_text": (
        "Limita a busca às ecozonas escolhidas. O recorte é feito pela "
        "própria API da plataforma, com contagem e área exatas."
    ),
    "hint_text": "Entre na API para carregar a lista de ecozonas.",
    "unavailable_template": (
        "Não foi possível carregar a lista de ecozonas da API ({}). Use "
        "uma camada vetorial da ecozona como área de interesse."
    ),
    "required_warning": "Selecione ao menos uma ecozona para a busca.",
    "not_found_label": "ecozona",
}


COMMON_FIELDS = {
    "alert_code": "CodeAlerta",
    "source": "Fonte",
    "biome": "Bioma",
    "region": "Estado",
    "municipality": "Municipio",
    "area": "AreaHa",
    "detection_year": "AnoDetec",
    "detection_date": "DataDetec",
    "publication_date": "PubImg",
    "geometry": "geom",
}

COUNTRIES = {
    "BR": {
        "name": "Brasil",
        "platform": "MapBiomas Alerta Brasil",
        "platform_url": "https://plataforma.alerta.mapbiomas.org/",
        "enabled": True,
        "api_url": "https://plataforma.alerta.mapbiomas.org/api/v2/graphql",
        "api_crs": "EPSG:4326",
        # Publishes the annual report (RAD): mentioned in the Charts tab
        # notice. Set to True for a country once it publishes its own.
        "has_annual_report": True,
        # Empty means every category in CROSSING_OPTIONS is available.
        # Left out of the crossing filter and the charts.
        "crossing_fields_exclude": HIDDEN_BRAZIL_CROSSING_FIELDS,
        # Embargoes, authorizations and inspection actions are only
        # crossed in Brazil (none in the alertIntersections of the other
        # countries): the "check them in the report" note only shows here.
        "has_embargo_crossings": True,
        "analytic_fields_exclude": (),
        # UI labels for the two administrative levels the API always
        # returns (internal fields "Estado"/"Municipio", which don't
        # change name — only the text shown to the user varies by
        # country).
        "region_label": "Estado",
        "municipality_label": "Município",
        "area_category": AREA_CATEGORY_BIOME,
        "has_biome": True,
        # Not every country has a rural property registry integrated
        # with the platform — see the note under "CO" below about the
        # CAR/cadastre search.
        "has_rural_property_search": True,
        # Quick view: published alerts rendered by the platform's
        # GeoServer (WMS), with no polygon download. Only Brazil has a
        # published (non-staging) layer there; other countries leave these
        # keys out and the option stays hidden.
        "wms_url": "https://maps.alerta.mapbiomas.org/geoserver/wms",
        # Candidates in order of preference, with whether each one has a
        # "biome" attribute for filtering. The plugin checks the server's
        # GetCapabilities and uses the first one actually published.
        "wms_layers": (
            ("mapbiomas-alertas:mv_qgis_published_alerts_snap_to_grid", True),
            ("mapbiomas-alertas:dashboard-alerts", False),
        ),
        # Approximate extent (EPSG:4326) to frame the quick view.
        "extent": (-74.0, -34.0, -34.5, 5.5),
        "sources": (
            ("DeterbAmazonia", "DETERB Amazônia"),
            ("DeterCerrado", "DETER Cerrado"),
            ("DeterPantanal", "DETER Pantanal"),
            ("Glad", "GLAD"),
            ("IefMg", "IEF-MG"),
            ("InemaBa", "INEMA-BA"),
            ("ProdesAmazonia", "PRODES Amazônia"),
            ("ProdesCerrado", "PRODES Cerrado"),
            ("ProdesMataAtlantica", "PRODES Mata Atlântica"),
            ("ProdesPampa", "PRODES Pampa"),
            ("ProdesPantanal", "PRODES Pantanal"),
            ("ProdesCaatinga", "PRODES Caatinga"),
            ("Sad", "SAD"),
            ("SadCaatinga", "SAD Caatinga"),
            ("SadCerrado", "SAD Cerrado"),
            ("SadMataAtlantica", "SAD Mata Atlântica"),
            ("SadPampa", "SAD Pampa"),
            ("SadPantanal", "SAD Pantanal"),
            ("SipamSar", "SIPAM-SAR"),
            ("SiradX", "SIRAD X"),
            ("SosAtlas", "SOS Atlas"),
            ("SosInpe", "SOS/INPE"),
        ),
        "fields": COMMON_FIELDS,
    },
    "BO": {
        "name": "Bolívia",
        "platform": "MapBiomas Alerta Bolívia",
        "platform_url": "https://plataforma.bolivia.alerta.mapbiomas.org/",
        "enabled": True,
        "api_url": "https://plataforma.bolivia.alerta.mapbiomas.org/api/v2/graphql",
        "api_crs": "EPSG:4326",
        # Excludes Brazil-only and unverifiable fields; everything else
        # is discovered via introspection.
        "crossing_fields_exclude": (
            BRAZIL_ONLY_CROSSING_FIELDS + UNVERIFIABLE_CROSSING_FIELDS
            + NO_RURAL_REGISTRY_CROSSING_FIELDS
        ),
        "analytic_fields_exclude": (
            BRAZIL_ONLY_ANALYTIC_FIELDS
            + NO_RURAL_REGISTRY_ANALYTIC_FIELDS
        ),
        "intersection_labels": INTERSECTION_LABELS_BO,
        # Administrative terms follow Bolivia's official data dictionary.
        "region_label": "Departamento",
        "municipality_label": "Município",
        "area_category": AREA_CATEGORY_BIOME,
        "has_biome": True,
        # No rural property registry integrated with Bolivia's platform.
        "has_rural_property_search": False,
        "sources": (
            ("Fan", "FAN"),
            ("Glad", "GLAD"),
        ),
        "fields": COMMON_FIELDS,
    },
    "CO": {
        "name": "Colômbia",
        "platform": "MapBiomas Alerta Colômbia",
        "platform_url": "https://plataforma.colombia.alerta.mapbiomas.org/",
        "enabled": True,
        "api_url": "https://plataforma.colombia.alerta.mapbiomas.org/api/v2/graphql",
        "api_crs": "EPSG:4326",
        # Same logic as "BO" above.
        "crossing_fields_exclude": (
            BRAZIL_ONLY_CROSSING_FIELDS + UNVERIFIABLE_CROSSING_FIELDS
        ),
        "analytic_fields_exclude": (
            BRAZIL_ONLY_ANALYTIC_FIELDS
        ),
        "intersection_labels": INTERSECTION_LABELS_CO,
        # Administrative terms follow Colombia's official data dictionary.
        "region_label": "Departamento",
        "municipality_label": "Município",
        "area_category": AREA_CATEGORY_BIOME,
        "has_biome": True,
        # Cadastre search uses Colombia's 30-digit Número Predial Nacional.
        # The TPR intersection type is labeled "Catastro Rural".
        "has_rural_property_search": True,
        "rural_property_code_pattern": r"\d{30}",
        "sources": (
            ("Dist", "DIST"),
            ("Gaia", "GAIA"),
            ("GladL", "GLAD-L"),
            ("GladS", "GLAD-S"),
            ("Ideam", "IDEAM"),
            ("JjFast", "JJ-FAST"),
            ("Luca", "LUCA"),
            ("Radd", "RADD"),
        ),
        "fields": COMMON_FIELDS,
    },
    "PE": {
        "name": "Peru",
        "platform": "MapBiomas Alerta Peru",
        "platform_url": "https://plataforma.peru.alerta.mapbiomas.org/",
        "enabled": True,
        "api_url": "https://plataforma.peru.alerta.mapbiomas.org/api/v2/graphql",
        "api_crs": "EPSG:4326",
        # Same logic as "BO"/"CO" above.
        "crossing_fields_exclude": (
            BRAZIL_ONLY_CROSSING_FIELDS + UNVERIFIABLE_CROSSING_FIELDS
            + NO_RURAL_REGISTRY_CROSSING_FIELDS
        ),
        "analytic_fields_exclude": (
            BRAZIL_ONLY_ANALYTIC_FIELDS
            + NO_RURAL_REGISTRY_ANALYTIC_FIELDS
        ),
        "intersection_labels": INTERSECTION_LABELS_PE,
        # crossedCities represents the PROVINCE level, below Departamento.
        "region_label": "Departamento",
        "municipality_label": "Província",
        "area_category": AREA_CATEGORY_ECOZONE,
        "has_biome": False,
        "has_rural_property_search": False,
        "sources": (
            ("Geobosque", "GEOBOSQUE"),
            ("Glad", "GLAD"),
        ),
        "fields": COMMON_FIELDS,
    },
    "ID": {
        "name": "Indonésia",
        "platform": "MapBiomas Alerta Indonésia",
        "platform_url": "https://platform.idn.alerta.mapbiomas.org/",
        "enabled": True,
        "api_url": "https://platform.idn.alerta.mapbiomas.org/api/v2/graphql",
        "api_crs": "EPSG:4326",
        # Same logic as "BO"/"CO" above.
        "crossing_fields_exclude": (
            BRAZIL_ONLY_CROSSING_FIELDS + UNVERIFIABLE_CROSSING_FIELDS
            + NO_RURAL_REGISTRY_CROSSING_FIELDS
        ),
        "analytic_fields_exclude": (
            BRAZIL_ONLY_ANALYTIC_FIELDS
            + NO_RURAL_REGISTRY_ANALYTIC_FIELDS
        ),
        "intersection_labels": INTERSECTION_LABELS_ID,
        # Indonesia's province maps to the API "state" level; the lower
        # administrative level uses the default label.
        "region_label": "Província",
        "municipality_label": "Município",
        "has_rural_property_search": False,
        "area_category": AREA_CATEGORY_PROVINCE,
        "has_biome": False,
        "sources": (
            ("Glad", "GLAD"),
        ),
        "fields": COMMON_FIELDS,
    },
}


def country_items():
    """Return countries in the order shown in the UI."""
    return tuple(COUNTRIES.items())


def country_config(code):
    """Return a defensively copied config for the given country code."""
    source = COUNTRIES.get(code)
    if source is None:
        raise ValueError("Unrecognized country: {}".format(code))

    config = dict(source)
    if "fields" in source:
        config["fields"] = dict(source["fields"])
    config["code"] = code
    return config
