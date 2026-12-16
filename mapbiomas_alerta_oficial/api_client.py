# -*- coding: utf-8 -*-
"""MapBiomas Alerta GraphQL v2 API client."""

import json
import re
import os
import secrets
import tempfile
import atexit
import time
from collections import OrderedDict
from datetime import datetime

from qgis.PyQt.QtCore import QEventLoop, QTimer, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.core import QgsGeometry, QgsMessageLog, QgsNetworkAccessManager

from .compat import MSG_INFO, MSG_WARNING
from .country_config import (
    INTERSECTION_CONTEXT_TYPES,
    intersection_group_fields,
)


def _plugin_version():
    """Version from metadata.txt, sent in the User-Agent so the API team
    can identify the plugin (and its version) in their logs."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "metadata.txt")
    try:
        with open(path, encoding="utf-8") as metadata:
            for line in metadata:
                if line.startswith("version="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return "dev"


PLUGIN_VERSION = _plugin_version()
USER_AGENT = (
    "MapBiomas-Alerta-QGIS/{} "
    "(+https://github.com/mapbiomas/alert_QGIS_plugin)".format(PLUGIN_VERSION)
).encode("utf-8")

# Shared by every client while QGIS is open (the panel and its client are
# recreated each time the panel opens or the country changes):
# - _SESSIONS: API token per endpoint, reused for up to TOKEN_REUSE_SECONDS
#   instead of a new signIn each time (API usage policy, token valid 5 h).
#   Kept only in memory, never written to disk.
# - _ALERT_DETAILS / _IMAGES: alert details by alertCode and published
#   images by URL, so opening the same alert again doesn't hit the API.
_SESSIONS = {}
_ALERT_DETAILS = {}
_IMAGES = OrderedDict()


class ApiAuthenticationError(RuntimeError):
    pass


class TransientApiError(RuntimeError):
    """Temporary failure (network, timeout, HTTP 429 or 5xx): worth
    retrying with backoff. Validation errors never use this class."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class QueryCancelledError(RuntimeError):
    pass


class MapBiomasApiClient:
    PERIOD_DETECTION = "detection"
    PERIOD_PUBLICATION = "publication"
    TIMEOUT_MILLISECONDS = 120000
    IMAGE_TIMEOUT_MILLISECONDS = 30000
    # Page size. This does not cap the total amount: ``download_alerts``
    # keeps paginating until it receives exactly the ``metadata.totalCount``
    # reported by the API. 100 is the value recommended by the API usage
    # policy (docs.api.alerta.mapbiomas.org/pt-BR/politica-de-uso-da-api).
    PAGE_SIZE = 100
    # Pages are requested one at a time (never in parallel), with this
    # pause between two requests of the same download, as the policy asks.
    PAGE_PAUSE_SECONDS = 1.0
    # Temporary failures (network, timeout, HTTP 429/5xx) are retried with
    # exponential backoff plus jitter: 1 s, 2 s, 4 s (+ random), at most
    # MAX_ATTEMPTS requests in total. Retry-After from the server wins.
    MAX_ATTEMPTS = 4
    BACKOFF_BASE_SECONDS = 1.0
    BACKOFF_MAX_SECONDS = 60.0
    SIGN_OUT_TIMEOUT_MILLISECONDS = 5000
    # The token lasts 5 h; reuse it for 4 h 30 min (safety margin).
    TOKEN_REUSE_SECONDS = 4.5 * 3600
    # Schema catalogs and the login-time samplings change little: kept on
    # disk for up to 7 days (API usage policy, section 5).
    CATALOG_CACHE_SECONDS = 7 * 24 * 3600
    CATALOG_CACHE_FORMAT = 1
    # Alert details (query alert) reused for 12 h within a QGIS session.
    ALERT_DETAILS_SECONDS = 12 * 3600
    # Published images kept in memory (most recent first).
    IMAGE_CACHE_MAX_ITEMS = 80
    IMAGE_CACHE_MAX_BYTES = 80 * 1024 * 1024
    # Attributes filled by schema introspection / login samplings that
    # are saved in the disk cache, with their JSON conversion back.
    CATALOG_ATTRIBUTES = {
        "_supported_analytic_fields": list,
        "_supports_alert_intersections": bool,
        "_alert_data_fields": set,
        "_crossing_availability": dict,
        "_discovered_intersection_types": (
            lambda value: [tuple(item) for item in value]
        ),
        "_supported_summary_fields": list,
        "_rural_property_schema": tuple,
        "_source_types": lambda value: [tuple(item) for item in value],
        "_territory_options": list,
    }
    # Raw values of deforestationClasses (lowercase, e.g. "agriculture")
    # normalized to the enum's own casing (confirmed against the
    # DeforestationTypes enum: All, Agriculture, Mining, NaturalCause,
    # Others, Roads, UrbanExpansion).
    DEFORESTATION_CLASS_LABELS = {
        "all": "All",
        "agriculture": "Agriculture",
        "mining": "Mining",
        "naturalcause": "NaturalCause",
        "others": "Others",
        "roads": "Roads",
        "urbanexpansion": "UrbanExpansion",
    }

    @staticmethod
    def translate_deforestation_classes(value):
        if not isinstance(value, (list, tuple)):
            return value
        return [
            MapBiomasApiClient.DEFORESTATION_CLASS_LABELS.get(
                str(item or "").replace("_", "").casefold(), str(item)
            )
            for item in value
        ]

    ANALYTIC_FIELDS = {
        # List of category keys (for example, ["agriculture"]), not an area.
        "deforestationClasses": ("VetorPressao", False),
        "crossedBiomesArea": ("BiomaAreaHa", True),
        "crossedStatesArea": ("EstadoAreaHa", True),
        "crossedCitiesArea": ("MunicAreaHa", True),
        "crossedConservationUnits": ("UnidConserv", False),
        "crossedConservationUnitsArea": ("UCAreaHa", True),
        "crossedIndigenousLands": ("TerraIndig", False),
        "crossedIndigenousLandsArea": ("TIAreaHa", True),
        "crossedSettlements": ("Assentamento", False),
        "crossedSettlementsArea": ("AssentArea", True),
        "crossedQuilombos": ("Quilombo", False),
        "crossedQuilombosArea": ("QuilombArea", True),
        "crossedBiosphereReserves": ("ReservaBio", False),
        "crossedBiosphereReservesArea": ("ResBioArea", True),
        "crossedForestManagementsActivities": ("ManFlorest", False),
        "crossedForestManagementsArea": ("ManFlorArea", True),
        "crossedFederalProtectedAreaIntegralProtections": ("ProtIntegral", False),
        "crossedFederalProtectedAreaIntegralProtectionsArea": ("ProtIntArea", True),
        "crossedFederalProtectedAreaSustainableUses": ("UsoSustent", False),
        "crossedFederalProtectedAreaSustainableUsesArea": ("UsoSustArea", True),
        "crossedPermanentProtectedArea": ("APPAreaHa", True),
        "crossedPermanentProtectedAreaTotal": ("APPQtd", True),
        "crossedLegalReservesArea": ("RLAreaHa", True),
        "crossedLegalReservesTotal": ("RLQtd", True),
        "crossedSpecialTerritories": ("TerrEspecial", False),
        "crossedSpecialTerritoriesArea": ("TerrEspArea", True),
        "ruralPropertiesCodes": ("ImovelCod", False),
        "ruralPropertiesTotal": ("ImovelQtd", True),
        "crossedGeoparks": ("Geoparque", False),
        "crossedGeoparksArea": ("GeoparqueArea", True),
        "crossedMunicipalityProtectedAreaIntegralProtections": (
            "ProtMunIntegral", False,
        ),
        "crossedMunicipalityProtectedAreaIntegralProtectionsArea": (
            "ProtMunIntArea", True,
        ),
        "crossedMunicipalityProtectedAreaSustainableUses": (
            "UsoMunSust", False,
        ),
        "crossedMunicipalityProtectedAreaSustainableUsesArea": (
            "UsoMunSustArea", True,
        ),
        "crossedStateProtectedAreaIntegralProtections": (
            "ProtEstIntegral", False,
        ),
        "crossedStateProtectedAreaIntegralProtectionsArea": (
            "ProtEstIntArea", True,
        ),
        "crossedStateProtectedAreaSustainableUses": ("UsoEstSust", False),
        "crossedStateProtectedAreaSustainableUsesArea": (
            "UsoEstSustArea", True,
        ),
    }
    AREA_MAP_FIELDS = {
        "crossedForestManagementsList": ("ManFlorest", "ManFlorestAreas"),
        "crossedPermanentProtectedAreaList": ("APP", "APPAreas"),
        "crossedLegalReservesList": ("ReservaLegal", "RLAreas"),
        # Optional schema fields are included only when introspection finds them.
        "crossedIndigenousLandsList": ("TerraIndig", "TerraIndigAreas"),
        "crossedSettlementsList": ("Assentamento", "AssentamentoAreas"),
        "crossedQuilombosList": ("Quilombo", "QuilomboAreas"),
        "crossedConservationUnitsList": ("UnidConserv", "UnidConservAreas"),
        # Biosphere Reserve and Geopark have no "...List" variant in the
        # schema (only crossedBiosphereReserves/Area/Ids and
        # crossedGeoparks/Area/Ids exist) — so they get no per-territory
        # area breakdown when an alert crosses more than one.
    }
    # Per the platform itself (a note shown on the alert report), the
    # crossing list counts each declaration's area individually, WITHOUT
    # removing overlaps between different declarations — so the sum of
    # individual values for Conservation Unit/Indigenous Land/Settlement/
    # Quilombo/Biosphere Reserve/Geopark/Permanent Protected Area/Legal
    # Reserve can legitimately EXCEED the aggregate total when the crossed
    # territories overlap each other. That's why the consistency check
    # below (AREA_MAP_AUTHORITATIVE_TOTALS) is just an informational log
    # warning — it never discards the individual values, which keep being
    # shown normally even when the sum diverges.
    #
    # The API doesn't expose a list with each Conservation Unit's
    # individual area (unlike Biome/State/City). But each Conservation
    # Unit also appears, separately, in one of the 6 sublayers below
    # (integral protection x sustainable use, per federal/state/municipal
    # sphere — SNUC classification). When each sublayer resolves to
    # exactly 1 name, the per-unit breakdown can be reconstructed by
    # crossing those 6 sublayers. Used only as a fallback when
    # crossedConservationUnitsList (above) isn't available — see
    # reconcile_conservation_unit_areas().
    CONSERVATION_UNIT_SUBLAYERS = (
        (
            "crossedFederalProtectedAreaIntegralProtections",
            "crossedFederalProtectedAreaIntegralProtectionsArea",
        ),
        (
            "crossedFederalProtectedAreaSustainableUses",
            "crossedFederalProtectedAreaSustainableUsesArea",
        ),
        (
            "crossedStateProtectedAreaIntegralProtections",
            "crossedStateProtectedAreaIntegralProtectionsArea",
        ),
        (
            "crossedStateProtectedAreaSustainableUses",
            "crossedStateProtectedAreaSustainableUsesArea",
        ),
        (
            "crossedMunicipalityProtectedAreaIntegralProtections",
            "crossedMunicipalityProtectedAreaIntegralProtectionsArea",
        ),
        (
            "crossedMunicipalityProtectedAreaSustainableUses",
            "crossedMunicipalityProtectedAreaSustainableUsesArea",
        ),
    )
    # Of the keys above, only these have an equivalent total-area (Float)
    # field in the API schema to check against. crossedForestManagementsList
    # is of type [String!] — names only, no per-item area — so it never
    # produces an area map (the parser requires name+area pairs in an object).
    AREA_MAP_AUTHORITATIVE_TOTALS = {
        "crossedPermanentProtectedAreaList": "crossedPermanentProtectedArea",
        "crossedLegalReservesList": "crossedLegalReservesArea",
        "crossedIndigenousLandsList": "crossedIndigenousLandsArea",
        "crossedSettlementsList": "crossedSettlementsArea",
        "crossedQuilombosList": "crossedQuilombosArea",
        "crossedConservationUnitsList": "crossedConservationUnitsArea",
    }
    TERRITORY_AREA_PAIRS = {
        "Bioma": ("BiomaAreaHa", "BiomaAreas"),
        "Estado": ("EstadoAreaHa", "EstadoAreas"),
        "Municipio": ("MunicAreaHa", "MunicAreas"),
        "UnidConserv": ("UCAreaHa", "UnidConservAreas"),
        "TerraIndig": ("TIAreaHa", "TerraIndigAreas"),
        "Assentamento": ("AssentArea", "AssentamentoAreas"),
        "Quilombo": ("QuilombArea", "QuilomboAreas"),
        "ReservaBio": ("ResBioArea", "ReservaBioAreas"),
        "ManFlorest": ("ManFlorArea", "ManFlorestAreas"),
        "ProtIntegral": ("ProtIntArea", "ProtIntegralAreas"),
        "UsoSustent": ("UsoSustArea", "UsoSustentAreas"),
        "APP": ("APPAreaHa", "APPAreas"),
        "ReservaLegal": ("RLAreaHa", "RLAreas"),
        "TerrEspecial": ("TerrEspArea", "TerrEspecialAreas"),
        "Geoparque": ("GeoparqueArea", "GeoparqueAreas"),
        "ProtMunIntegral": ("ProtMunIntArea", "ProtMunIntegralAreas"),
        "UsoMunSust": ("UsoMunSustArea", "UsoMunSustAreas"),
        "ProtEstIntegral": ("ProtEstIntArea", "ProtEstIntegralAreas"),
        "UsoEstSust": ("UsoEstSustArea", "UsoEstSustAreas"),
    }
    CROSSING_OPTIONS = (
        ("crossedConservationUnits", "Unidades de Conservação (todas)"),
        (
            "crossedFederalProtectedAreaIntegralProtections",
            "Proteção integral federal",
        ),
        (
            "crossedFederalProtectedAreaSustainableUses",
            "Uso sustentável federal",
        ),
        (
            "crossedStateProtectedAreaIntegralProtections",
            "Proteção integral estadual",
        ),
        (
            "crossedStateProtectedAreaSustainableUses",
            "Uso sustentável estadual",
        ),
        (
            "crossedMunicipalityProtectedAreaIntegralProtections",
            "Proteção integral municipal",
        ),
        (
            "crossedMunicipalityProtectedAreaSustainableUses",
            "Uso sustentável municipal",
        ),
        ("crossedIndigenousLands", "Terras Indígenas"),
        ("crossedSettlements", "Assentamentos"),
        ("crossedQuilombos", "Territórios quilombolas"),
        ("crossedBiosphereReserves", "Reservas da Biosfera"),
        ("crossedForestManagementsArea", "Manejo florestal"),
        ("crossedPermanentProtectedArea", "APP"),
        ("crossedLegalReservesArea", "Reserva Legal"),
        ("crossedSpecialTerritories", "Territórios especiais"),
        ("ruralPropertiesTotal", "Imóveis rurais"),
    )

    # Counters from the API's statistical summary (QuerySummary) used to
    # confirm, with real data, whether the currently connected country
    # actually has alerts crossing that category — unlike schema
    # introspection (supported_analytic_fields), which only confirms the
    # field NAME exists (the schema is the same for all countries; a
    # counter at zero is a real sign of no data, not a query limitation).
    # Not every CROSSING_OPTIONS category has a matching counter — the
    # ones that don't (Biosphere Reserves, Quilombola, SNUC subdivisions,
    # Special Territory) are left out of the automatic check and handled
    # separately in country_config.py.
    CROSSING_AVAILABILITY_COUNTS = {
        "conservationUnitsCount": "crossedConservationUnits",
        "indigenousLandCount": "crossedIndigenousLands",
        "settlementsCount": "crossedSettlements",
        "ruralPropertiesCount": "ruralPropertiesTotal",
        "forestManagementsCount": "crossedForestManagementsArea",
        "legalReservesCount": "crossedLegalReservesArea",
        "permanentProtectedAreasCount": "crossedPermanentProtectedArea",
    }

    # QuerySummary counters requested when they exist in the active schema.
    SUMMARY_COUNT_FIELDS = tuple(CROSSING_AVAILABILITY_COUNTS)

    def supported_summary_fields(self):
        """Introspects the QuerySummary schema (type of the "summary" field
        inside alerts{}), same as supported_analytic_fields() does for
        AlertData. Only requests the SUMMARY_COUNT_FIELDS counters that
        actually exist in this country's schema — avoids a single
        nonexistent field failing the whole query with a GraphQL error.

        If the intersection comes back empty with no exception, logs the
        real fields introspection found, for comparison against
        SUMMARY_COUNT_FIELDS."""
        if self._supported_summary_fields is not None:
            return self._supported_summary_fields
        query = """
            query QuerySummaryFields {
              __type(name: "QuerySummary") {
                fields { name }
              }
            }
        """
        try:
            data = self.graphql(query)
            type_info = data.get("__type")
            if type_info is None:
                raise RuntimeError(
                    "O schema desta API não tem um tipo chamado "
                    "\"QuerySummary\" — o nome do tipo do campo "
                    "summary{} pode ser diferente aqui."
                )
            available = {
                item.get("name")
                for item in (type_info.get("fields") or [])
            }
            self._supported_summary_fields = [
                field for field in self.SUMMARY_COUNT_FIELDS
                if field in available
            ]
            if not self._supported_summary_fields:
                # None of the expected counters showed up in the schema —
                # log the real available fields, for comparison against
                # SUMMARY_COUNT_FIELDS.
                QgsMessageLog.logMessage(
                    "QuerySummary exists at {}, but none of the "
                    "expected counters ({}) was found. Available "
                    "fields: {}".format(
                        self.endpoint,
                        sorted(self.SUMMARY_COUNT_FIELDS),
                        sorted(available),
                    ),
                    "MapBiomas Alerta Oficial",
                    MSG_WARNING,
                )
        except (ApiAuthenticationError, QueryCancelledError):
            # Expired session / user cancel must reach the caller, not
            # be turned into "field not supported" or an empty list.
            raise
        except Exception as error:
            self._supported_summary_fields = None
            QgsMessageLog.logMessage(
                "Failed to query the QuerySummary schema at {}: "
                "{}".format(self.endpoint, error),
                "MapBiomas Alerta Oficial",
                MSG_WARNING,
            )
        return self._supported_summary_fields or []

    def intersection_label(self, entry):
        return self.intersection_label_for(
            entry, self.country.get("intersection_labels")
        )

    @staticmethod
    def intersection_label_for(entry, labels):
        """Label of an alertIntersections entry. Outside Brazil the API's
        "name" is the data source (e.g. "IBC", "SERNANP"), so the label
        comes from the country's own table (intersection_labels in
        country_config.py). A type the table doesn't have yet (the API
        added a new crossing type) is humanized instead of shown as a
        raw key, so it still reads like the other labels until the
        table is updated."""
        type_key = str(entry.get("type") or "").strip()
        if labels is not None:
            label = labels.get(type_key)
            if label:
                return label
            if type_key:
                QgsMessageLog.logMessage(
                    "Crossing type '{}' has no label in intersection_labels "
                    "— add it to country_config.py.".format(type_key),
                    "MapBiomas Alerta Oficial",
                    MSG_WARNING,
                )
                return type_key.replace("_", " ").title()
            return type_key
        return str(entry.get("name") or type_key).strip()

    def discover_intersection_types(self, sample_size=100):
        """Samples a real set of alerts (wide date range, no crossing
        filter) and collects which crossing types (alertIntersections)
        actually appear for the connected country.

        Unlike crossing_availability() (which checks a fixed, known set
        of QuerySummary counters, covering only categories used in
        Brazil), this method observes real data through the
        alertIntersections field — so it also discovers categories
        configurable per country/initiative with no equivalent
        `crossed*` field.

        Caches the result per instance (one sampling per connected
        country/session)."""
        if self._discovered_intersection_types is not None:
            return self._discovered_intersection_types
        self.intersection_discovery_error = None
        if not self.supports_alert_intersections():
            self._discovered_intersection_types = []
            return self._discovered_intersection_types
        query = """
            query DiscoverIntersectionTypes(
              $page: Int, $limit: Int,
              $startDate: BaseDate, $endDate: BaseDate
            ) {
              alerts(
                page: $page, limit: $limit,
                startDate: $startDate, endDate: $endDate
              ) {
                collection {
                  __ALERT_INTERSECTIONS__
                }
              }
            }
        """.replace(
            "__ALERT_INTERSECTIONS__",
            self.ALERT_INTERSECTIONS_DISCOVERY_FIELDS,
        )
        try:
            data = self.graphql(query, {
                "page": 1,
                "limit": sample_size,
                "startDate": "2018-01-01",
                "endDate": "2030-12-31",
            })
            collected = {}
            for alert in (
                (data.get("alerts") or {}).get("collection") or []
            ):
                for entry in alert.get("alertIntersections") or []:
                    type_key = entry.get("type")
                    if not type_key:
                        continue
                    total_area = entry.get("totalAreaHa")
                    if total_area in (None, 0, 0.0):
                        continue
                    collected.setdefault(
                        str(type_key), self.intersection_label(entry)
                    )
            self._discovered_intersection_types = sorted(
                collected.items(), key=lambda item: item[1]
            )
        except (ApiAuthenticationError, QueryCancelledError):
            # Expired session / user cancel must reach the caller, not
            # be turned into "field not supported" or an empty list.
            raise
        except Exception as error:
            # Don't cache on failure (e.g. session not yet authenticated
            # during a country/language switch): an exception here doesn't
            # mean "sampled and found nothing", so the next call should
            # retry.
            self.intersection_discovery_error = str(error)
            QgsMessageLog.logMessage(
                "Could not sample crossing types "
                "(alertIntersections) at {}: {}".format(
                    self.endpoint, error
                ),
                "MapBiomas Alerta Oficial",
                MSG_WARNING,
            )
            return []
        return self._discovered_intersection_types

    def crossing_availability(self):
        """Checks with real data — via the API's own statistical summary
        counters — which CROSSING_AVAILABILITY_COUNTS categories actually
        have alerts for the currently connected country. Runs a single
        wide query (2018-2030, no other filters) and caches the result on
        this instance (one check per country/session, not per search).

        Uses its OWN minimal query (not the whole ALERTS_SUMMARY_QUERY),
        requesting only the counters confirmed by introspection via
        supported_summary_fields() — see the comment there for why."""
        if self._crossing_availability is not None:
            return self._crossing_availability
        availability = {}
        self.crossing_availability_error = None
        all_safe_fields = self.supported_summary_fields()
        # supported_summary_fields() covers SUMMARY_COUNT_FIELDS (a
        # superset, also used by alerts_statistics()) — here only the
        # actual crossing categories matter.
        safe_fields = [
            field for field in all_safe_fields
            if field in self.CROSSING_AVAILABILITY_COUNTS
        ]
        if self._supported_summary_fields is None:
            # Real failure checking the schema (e.g. session not yet
            # authenticated during a country/language switch) — not
            # "confirmed there's nothing", so don't cache. The next call
            # (e.g. right after login_api() finishes) redoes the check
            # instead of reusing an incorrect empty result.
            self.crossing_availability_error = (
                "Não foi possível confirmar os contadores de "
                "cruzamento (sessão não autenticada ou falha de "
                "conexão no momento da checagem)."
            )
            return availability
        if not safe_fields:
            # Different from the case above: introspection RAN
            # successfully, it's just that none of the expected counters
            # exist in the schema — this result is genuine, safe to
            # cache. supported_summary_fields() already logged the real
            # list of fields found, for future investigation.
            self.crossing_availability_error = (
                "Nenhum contador de cruzamento confirmado no schema "
                "QuerySummary desta API."
            )
            self._crossing_availability = availability
            return availability
        query = (
            "query CrossingAvailability(\n"
            "  $startDate: BaseDate, $endDate: BaseDate,\n"
            "  $dateType: DateTypes!\n"
            ") {\n"
            "  alerts(\n"
            "    startDate: $startDate, endDate: $endDate,\n"
            "    dateType: $dateType\n"
            "  ) {\n"
            "    summary {\n"
            "      " + "\n      ".join(safe_fields) + "\n"
            "    }\n"
            "  }\n"
            "}"
        )
        try:
            data = self.graphql(
                query,
                {
                    "startDate": "2018-01-01",
                    "endDate": "2030-12-31",
                    "dateType": "DetectedAt",
                },
            )
            summary = (data.get("alerts") or {}).get("summary") or {}
            for count_field in safe_fields:
                crossing_field = self.CROSSING_AVAILABILITY_COUNTS[
                    count_field
                ]
                try:
                    availability[crossing_field] = (
                        float(summary.get(count_field) or 0) > 0
                    )
                except (TypeError, ValueError):
                    availability[crossing_field] = False
        except (ApiAuthenticationError, QueryCancelledError):
            # Expired session / user cancel must reach the caller, not
            # be turned into "field not supported" or an empty list.
            raise
        except Exception as error:
            self.crossing_availability_error = str(error)
            QgsMessageLog.logMessage(
                "Could not check which crossings have real "
                "data for {}: {}".format(
                    self.country.get("name", "?"), error
                ),
                "MapBiomas Alerta Oficial",
                MSG_WARNING,
            )
            # Same reason as the introspection block above: a failure
            # here (network, session not yet authenticated, etc.) isn't
            # a "confirmed there's nothing" — don't cache, to allow a
            # retry the next time populate_crossing_options() runs.
            return {}
        self._crossing_availability = availability
        return availability

    LOGIN_MUTATION = """
        mutation SignIn($email: String!, $password: String!) {
          signIn(email: $email, password: $password) { token }
        }
    """

    ALERTS_QUERY = """
        query Alerts(
          $page: Int, $limit: Int, $startDate: BaseDate,
          $endDate: BaseDate, $dateType: DateTypes,
          $startSize: Float, $endSize: Float,
          $sources: [SourceTypes!], $alertCodes: [ID!],
          $propertyCodes: [ID!], $boundingBox: [Float!],
          $territoryIds: [Int!] = [], $territoryCategory: String,
          $statusName: String,
          $sortField: AlertSortField, $sortDirection: SortDirection
        ) {
          alerts(
            page: $page, limit: $limit,
            startDate: $startDate, endDate: $endDate,
            dateType: $dateType, startSize: $startSize, endSize: $endSize,
            sources: $sources, alertCodes: $alertCodes,
            propertyCodes: $propertyCodes,
            boundingBox: $boundingBox,
            territoryIds: $territoryIds,
            territoryCategory: $territoryCategory,
            statusName: $statusName,
            sortField: $sortField, sortDirection: $sortDirection
          ) {
            collection {
              alertCode
              areaHa
              detectedAt
              publishedAt
              geometryWkt
              sources
              __LEGACY_TERRITORY_NAMES__
              imageAcquiredBeforeAt
              imageAcquiredAfterAt
              __ALERT_INTERSECTIONS__
              __ANALYTIC_FIELDS__
            }
            metadata {
              currentPage
              totalCount
              totalPages
            }
          }
        }
    """

    # Uses the platform query arguments and rankings without locally
    # reconstructing areas by city, state or biome.
    ALERTS_SUMMARY_QUERY = """
        query GetAlertsSummary(
          $alertCodes: [ID!] = [], $propertyCodes: [ID!] = [],
          $startDate: BaseDate, $endDate: BaseDate,
          $dateType: DateTypes!, $startSize: Float = 0.0,
          $endSize: Float = 9999999.0, $territoryIds: [Int!] = [],
          $territoryCategory: String, $sources: [SourceTypes!],
          $intersectWithCar: Boolean,
          $isInAuthorizedArea: Boolean,
          $deforestationClasses: [DeforestationTypes!] = [All],
          $actionTypesIds: [Int!] = [], $boundingBox: [Float!]
        ) {
          alerts(
            alertCodes: $alertCodes, propertyCodes: $propertyCodes,
            startDate: $startDate, endDate: $endDate,
            dateType: $dateType, startSize: $startSize, endSize: $endSize,
            territoryIds: $territoryIds,
            territoryCategory: $territoryCategory, sources: $sources,
            intersectWithCar: $intersectWithCar,
            isInAuthorizedArea: $isInAuthorizedArea,
            deforestationClasses: $deforestationClasses,
            actionTypesIds: $actionTypesIds, boundingBox: $boundingBox
          ) {
            summary {
              total
              area
              averageDeforestationSpeed
              biggestDeforestationSpeed
              biggestDeforestationSpeedAlert {
                alertCode
                __SUMMARY_ALERT_TERRITORIES__
                __typename
              }
              __SUMMARY_COUNT_FIELDS__
              boundingBox {
                simplified
                __typename
              }
              alertsByYear {
                year
                value
                __typename
              }
              alertsByMonth {
                date
                value
                __typename
              }
              deforestationAreaByYear {
                year
                value
                __typename
              }
              deforestationAreaByMonth {
                date
                value
                __typename
              }
              biggestAlertArea
              biggestAlert {
                alertCode
                __SUMMARY_ALERT_TERRITORIES__
                __typename
              }
              lowestAlertArea
              lowestAlert {
                alertCode
                __SUMMARY_ALERT_TERRITORIES__
                __typename
              }
              __typename
            }
            rankingByBiome {
              alertsTotal
              areaTotal
              biome
              __typename
            }
            rankingByCity {
              alertsTotal
              areaTotal
              city
              __typename
            }
            rankingByState {
              alertsTotal
              areaTotal
              state
              __typename
            }
            __typename
          }
        }
    """

    ALERT_DETAIL_QUERY = """
        query AlertDetail($alertCode: Int!) {
          alert(alertCode: $alertCode) {
            alertCode
            geometryWkt
            areaHa
            detectedAt
            publishedAt
            sources
            __LEGACY_TERRITORY_NAMES__
            __LEGACY_TERRITORY_LISTS__
            imageAcquiredBeforeAt
            imageAcquiredAfterAt
            publishedImages {
              reference
              acquiredAt
              constellation
              satellite
              url
              urlMedium
            }
            __ALERT_INTERSECTIONS__
            __ANALYTIC_FIELDS__
          }
        }
    """

    # Introspection selects the ruralProperty code argument supported by
    # the active schema; the GraphQL variable remains $propertyCode.
    RURAL_PROPERTY_QUERY = """
        query RuralProperty($propertyCode: String!) {
          ruralProperty(__RURAL_PROPERTY_ARGUMENT__: $propertyCode) {
            propertyCode
            areaHa
            __RURAL_PROPERTY_FIELDS__
            alerts {
              alertCode
            }
          }
        }
    """

    # Optional RuralPropertyData field alternatives, selected by schema
    # introspection so only one name from each pair is requested.
    RURAL_PROPERTY_OPTIONAL_FIELDS = (
        ("propertyType", "carType"),
        ("stateAcronym", "state"),
    )

    def rural_property_schema(self):
        """(argument name, optional fields) for the ruralProperty query,
        confirmed by introspection of RuralPropertyData (the query's
        return type) and of the query's own arguments. Cached; on failure
        falls back to the documented argument and no optional fields."""
        if self._rural_property_schema is not None:
            return self._rural_property_schema
        query = """
            query RuralPropertySchema {
              data: __type(name: "RuralPropertyData") {
                fields { name }
              }
              root: __type(name: "Query") {
                fields { name args { name } }
              }
            }
        """
        try:
            data = self.graphql(query)
        except (ApiAuthenticationError, QueryCancelledError):
            # Expired session / user cancel must reach the caller, not
            # be turned into "field not supported" or an empty list.
            raise
        except Exception as error:
            QgsMessageLog.logMessage(
                "Failed to query the RuralPropertyData schema at {}: "
                "{}".format(self.endpoint, error),
                "MapBiomas Alerta Oficial",
                MSG_WARNING,
            )
            return "propertyCode", []
        available = {
            item.get("name")
            for item in ((data.get("data") or {}).get("fields") or [])
        }
        fields = []
        for current, deprecated in self.RURAL_PROPERTY_OPTIONAL_FIELDS:
            if current in available:
                fields.append(current)
            elif deprecated in available:
                fields.append(deprecated)
        argument = "propertyCode"
        for field in (data.get("root") or {}).get("fields") or []:
            if field.get("name") != "ruralProperty":
                continue
            names = {arg.get("name") for arg in field.get("args") or []}
            if "propertyCode" not in names and "carCode" in names:
                argument = "carCode"
        self._rural_property_schema = (argument, fields)
        return self._rural_property_schema

    def __init__(self, country):
        self.country = dict(country)
        self.endpoint = country.get("api_url", "")
        self.CRS = country.get("api_crs", "EPSG:4326")
        self.token = None
        self._supported_analytic_fields = None
        self._supports_alert_intersections = None
        self._alert_data_fields = None
        # Cache of the check for which crossing categories have real data
        # (not just the field name existing in the schema) for the
        # connected country — see crossing_availability().
        self._crossing_availability = None
        self.crossing_availability_error = None
        self._discovered_intersection_types = None
        self.intersection_discovery_error = None
        self._supported_summary_fields = None
        self.analytic_fields_error = None
        self._rural_property_schema = None
        self._source_types = None
        self._territory_options = None
        # type name → fields list from __type introspection (see
        # _type_fields / prefetch_login_catalogs).
        self._type_fields_cache = {}
        self._rural_property_cache = {}
        self._image_host_failures = {}
        self._active_replies = []
        self._cancel_requested = False
        self._download_running = False
        self.session_email = None
        self._catalog_cache_loaded = {}
        self.load_catalog_cache()
        session = _SESSIONS.get(self.endpoint)
        if session and (
            time.monotonic() - session["created"] < self.TOKEN_REUSE_SECONDS
        ):
            # Session opened earlier while the panel is open (country
            # switched back): reuse it instead of a new signIn.
            self.token = session["token"]
            self.session_email = session.get("email")
        elif session:
            _SESSIONS.pop(self.endpoint, None)

    # ------------------------------------------------------------------
    # Disk cache of catalogs (7 days)
    # ------------------------------------------------------------------
    def _catalog_cache_path(self):
        try:
            from qgis.core import QgsApplication
            base = QgsApplication.qgisSettingsDirPath()
        except Exception:
            base = ""
        if not base or not isinstance(base, str):
            base = tempfile.gettempdir()
        code = re.sub(
            r"[^A-Za-z0-9_-]", "", str(self.country.get("code") or "api")
        ) or "api"
        return os.path.join(
            base, "cache", "mapbiomas_alerta_oficial",
            "catalogos_{}.json".format(code),
        )

    def load_catalog_cache(self):
        """Fills the catalog attributes from the disk cache, entry by
        entry, when the entry is less than CATALOG_CACHE_SECONDS old and
        was saved for the same endpoint. Any problem just means no cache."""
        path = self._catalog_cache_path()
        try:
            with open(path, encoding="utf-8") as cache_file:
                document = json.load(cache_file)
        except (OSError, ValueError):
            return
        if (
            not isinstance(document, dict)
            or document.get("format") != self.CATALOG_CACHE_FORMAT
            or document.get("endpoint") != self.endpoint
        ):
            return
        now = time.time()
        for key, entry in (document.get("entries") or {}).items():
            try:
                saved_at = float(entry.get("saved_at") or 0)
                value = entry.get("value")
            except (AttributeError, TypeError, ValueError):
                continue
            if not 0 <= now - saved_at < self.CATALOG_CACHE_SECONDS:
                continue
            try:
                if key.startswith("type:"):
                    self._type_fields_cache[key[5:]] = list(value)
                elif key in self.CATALOG_ATTRIBUTES:
                    setattr(self, key, self.CATALOG_ATTRIBUTES[key](value))
                else:
                    continue
            except (TypeError, ValueError):
                continue
            self._catalog_cache_loaded[key] = (saved_at, value)

    def _catalog_entries(self):
        entries = {}
        for key in self.CATALOG_ATTRIBUTES:
            value = getattr(self, key, None)
            if value is None:
                continue
            if isinstance(value, set):
                value = sorted(value)
            elif isinstance(value, tuple):
                value = list(value)
            entries[key] = value
        for type_name, fields in self._type_fields_cache.items():
            entries["type:" + type_name] = fields
        # Round-trip through JSON so the comparison with what was loaded
        # (lists vs tuples) is exact.
        return json.loads(json.dumps(entries, ensure_ascii=False))

    def save_catalog_cache(self):
        """Writes the catalogs to disk. An entry keeps its original date
        while unchanged, so it really expires after 7 days."""
        try:
            entries = self._catalog_entries()
        except (TypeError, ValueError):
            return
        if not entries:
            return
        now = time.time()
        stored = {}
        changed = False
        for key, value in entries.items():
            loaded = self._catalog_cache_loaded.get(key)
            if loaded is not None and loaded[1] == value:
                stored[key] = {"saved_at": loaded[0], "value": value}
            else:
                stored[key] = {"saved_at": now, "value": value}
                changed = True
        if not changed:
            return
        path = self._catalog_cache_path()
        temporary_path = path + ".tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(temporary_path, "w", encoding="utf-8") as cache_file:
                json.dump(
                    {
                        "format": self.CATALOG_CACHE_FORMAT,
                        "endpoint": self.endpoint,
                        "plugin_version": PLUGIN_VERSION,
                        "entries": stored,
                    },
                    cache_file,
                    ensure_ascii=False,
                )
            os.replace(temporary_path, path)
        except OSError as error:
            QgsMessageLog.logMessage(
                "Could not save the catalog cache: {}".format(error),
                "MapBiomas Alerta Oficial",
                MSG_INFO,
            )
            return
        self._catalog_cache_loaded = {
            key: (entry["saved_at"], entry["value"])
            for key, entry in stored.items()
        }

    def clear_catalog_cache(self):
        try:
            os.remove(self._catalog_cache_path())
        except OSError:
            pass

    @property
    def authenticated(self):
        return bool(self.token)

    def login(self, email, password):
        email = str(email or "").strip()
        password = str(password or "")
        if not email or not password:
            raise ValueError("Informe o e-mail e a senha.")

        data = self.graphql(
            self.LOGIN_MUTATION,
            {"email": email, "password": password},
            authenticated=False,
        )
        token = (data.get("signIn") or {}).get("token")
        if not token:
            raise RuntimeError("A API não retornou um token de acesso.")
        self.token = token
        self.session_email = email
        _SESSIONS[self.endpoint] = {
            "token": token,
            "email": email,
            "created": time.monotonic(),
        }
        return True

    def logout(self):
        """Forgets the token locally (used when the server already
        rejected it). To also end the session on the server, use
        sign_out()."""
        if self.token and (
            (_SESSIONS.get(self.endpoint) or {}).get("token") == self.token
        ):
            _SESSIONS.pop(self.endpoint, None)
        self.token = None
        self.session_email = None

    SIGN_OUT_MUTATION = """
        mutation SignOut($sessionToken: String!) {
          signOut(sessionToken: $sessionToken) { status message }
        }
    """

    def sign_out(self):
        """Ends the session on the server (mutation signOut, as the API
        usage policy asks) and forgets the token. Best effort: a single
        short attempt, never retried; failures are only logged."""
        token = self.token
        if not token:
            return
        if (_SESSIONS.get(self.endpoint) or {}).get("token") == token:
            _SESSIONS.pop(self.endpoint, None)
        try:
            self.graphql_many(
                self.SIGN_OUT_MUTATION,
                [{"sessionToken": token}],
                timeout_milliseconds=self.SIGN_OUT_TIMEOUT_MILLISECONDS,
            )
        except Exception as error:
            QgsMessageLog.logMessage(
                "signOut failed (session ends on its own when the token "
                "expires): {}".format(error),
                "MapBiomas Alerta Oficial",
                MSG_INFO,
            )
        finally:
            self.token = None
            self.session_email = None

    @classmethod
    def sign_out_all(cls):
        """Ends every kept session (panel closed, plugin unloaded or QGIS
        closing)."""
        for endpoint, session in list(_SESSIONS.items()):
            client = cls.__new__(cls)
            client.endpoint = endpoint
            client.country = {"api_url": endpoint}
            client.token = session.get("token")
            client.session_email = None
            client._active_replies = []
            client._cancel_requested = False
            client.sign_out()
        _SESSIONS.clear()

    def download_alerts(self, *args, **kwargs):
        """See _download_alerts. Marks the download as running so a cancel
        clicked between two pages (no reply in flight) still stops it."""
        self._download_running = True
        try:
            return self._download_alerts(*args, **kwargs)
        finally:
            self._download_running = False
            self._cancel_requested = False

    def _download_alerts(
        self,
        start_date,
        end_date,
        period_type=PERIOD_DETECTION,
        alert_code=None,
        alert_codes=None,
        property_codes=None,
        minimum_area=0.0,
        sources=None,
        bbox=None,
        territory_ids=None,
        territory_category=None,
        crossing_field=None,
        crossing_mode="all",
        crossing_any_types=None,
        include_analytics=True,
        fetch_statistics=True,
        precomputed_statistics=None,
        progress_callback=None,
    ):
        self._cancel_requested = False
        if not self.authenticated:
            raise RuntimeError("Faça login na API antes de buscar alertas.")

        variables = {
            "limit": self.PAGE_SIZE,
            "startSize": float(minimum_area or 0),
            "endSize": 9999999.0,
            "statusName": "published",
            "sortField": "ALERT_CODE",
            "sortDirection": "ASC",
            "territoryIds": [int(value) for value in (territory_ids or [])],
            "territoryCategory": territory_category,
            "dateType": (
                "PublishedAt"
                if period_type == self.PERIOD_PUBLICATION
                else "DetectedAt"
            ),
        }
        if start_date and end_date:
            variables.update({
                "startDate": start_date,
                "endDate": end_date,
            })
        if alert_code:
            variables["alertCodes"] = [str(alert_code)]
        elif alert_codes:
            variables["alertCodes"] = [str(code) for code in alert_codes]
        if property_codes:
            variables["propertyCodes"] = [str(code) for code in property_codes]
        if sources:
            variables["sources"] = list(sources)
        if bbox is not None:
            variables["boundingBox"] = [float(value) for value in bbox]

        features = []
        skipped_geometry_codes = []
        seen_alert_codes = set()
        server_feature_count = 0
        server_area_total = 0.0
        filtered_feature_count = 0
        page = 1
        total_pages = 1
        expected_total_count = None
        downloaded_pages = 0
        api_statistics = {}
        if fetch_statistics:
            if precomputed_statistics is not None:
                # Already fetched before the geometry, for the "large
                # query" warning in main_dialog.py — avoids repeating the
                # same summary query here.
                api_statistics = precomputed_statistics
            else:
                if progress_callback is not None:
                    progress_callback(0, 0, "summary")
                api_statistics = self.alerts_statistics(
                    alert_codes=(
                        [] if property_codes else (
                            [str(alert_code)] if alert_code else alert_codes
                        )
                    ),
                    property_codes=property_codes,
                    start_date=start_date,
                    end_date=end_date,
                    period_type=period_type,
                    minimum_area=minimum_area,
                    sources=sources,
                    bbox=bbox,
                    territory_ids=territory_ids,
                    territory_category=territory_category,
                )

        needs_crossing_fields = (
            crossing_mode in ("with", "without") and bool(crossing_field)
        )
        supported_fields = set(
            self.supported_analytic_fields()
            if include_analytics or needs_crossing_fields
            else []
        )
        analytic_fields = []
        if include_analytics:
            legacy_fields = self.supported_legacy_territory_fields()
            analytic_fields.extend(
                field for field in self.LEGACY_TERRITORY_LISTS
                if field in legacy_fields
            )
            analytic_fields.extend(
                field for field in (
                    list(self.ANALYTIC_FIELDS) + list(self.AREA_MAP_FIELDS)
                )
                if field in supported_fields
                and field not in (
                    "ruralPropertiesCodes", "ruralPropertiesTotal"
                )
            )
        is_new_style_crossing_field = (
            isinstance(crossing_field, str)
            and crossing_field.startswith("intersection:")
        )
        if (
            needs_crossing_fields
            and crossing_field != "__any__"
            and not is_new_style_crossing_field
        ):
            if crossing_field in supported_fields:
                analytic_fields.append(crossing_field)
            companion = crossing_field + "Area"
            if companion in supported_fields:
                analytic_fields.append(companion)
        elif (
            needs_crossing_fields
            and crossing_field == "__any__"
            and not self.supports_alert_intersections()
        ):
            # If the API already supports alertIntersections, "any
            # crossing" is resolved entirely by has_any_intersection() on
            # that field — no need (or sense) to request the crossed*
            # fields here.
            analytic_fields.extend(
                field for field, _label in self.CROSSING_OPTIONS
                if field in supported_fields
            )
        analytic_fields = list(dict.fromkeys(analytic_fields))
        # Pages are fetched one at a time, with PAGE_PAUSE_SECONDS between
        # two requests (API usage policy). Page 1 provides totalCount and
        # may renegotiate the page size.
        first_request = True
        while True:
            if self._cancel_requested:
                self._cancel_requested = False
                raise QueryCancelledError("Consulta cancelada pelo usuário.")
            variables["page"] = page
            if progress_callback is not None:
                progress_callback(page, total_pages, "download")
            query = self.query_with_analytic_fields(
                self.ALERTS_QUERY,
                analytic_fields,
                include_intersections=(
                    include_analytics or needs_crossing_fields
                ),
            )
            if not first_request:
                self._wait(self.PAGE_PAUSE_SECONDS)
            first_request = False
            data = self.graphql(query, variables)
            result = data.get("alerts") or {}
            batch = result.get("collection") or []
            metadata = result.get("metadata") or {}

            metadata_total = metadata.get("totalCount")
            if metadata_total is None and not batch and expected_total_count is None:
                # Some servers send metadata: null for an empty result.
                metadata_total = 0
            if metadata_total is None:
                raise RuntimeError(
                    "A API não informou metadata.totalCount; não é "
                    "possível garantir que todos os alertas foram recebidos."
                )
            metadata_total = int(metadata_total)
            if expected_total_count is None:
                expected_total_count = metadata_total
            elif metadata_total != expected_total_count:
                raise RuntimeError(
                    "A quantidade total informada pela API mudou durante a "
                    "paginação ({} para {}). Refaça a consulta.".format(
                        expected_total_count,
                        metadata_total,
                    )
                )

            metadata_pages = int(metadata.get("totalPages") or 0)
            returned_count = len(batch)

            # Some API configurations accept the requested pagination limit
            # but return a smaller page. When totalPages was computed with
            # the requested limit, stopping based on that field loses
            # records. We renegotiate the actually-returned page size
            # before processing the first page.
            if (
                page == 1
                and expected_total_count > returned_count > 0
                and metadata_pages > 0
            ):
                pages_for_returned_size = (
                    expected_total_count + returned_count - 1
                ) // returned_count
                if metadata_pages < pages_for_returned_size:
                    requested_size = int(variables.get("limit") or 0)
                    if returned_count >= requested_size:
                        raise RuntimeError(
                            "A paginação informada pela API é inconsistente."
                        )
                    variables["limit"] = returned_count
                    total_pages = pages_for_returned_size
                    continue

            downloaded_pages += 1
            unique_batch = []
            for alert in batch:
                alert_code_value = str(alert.get("alertCode") or "")
                if alert_code_value and alert_code_value in seen_alert_codes:
                    continue
                if alert_code_value:
                    seen_alert_codes.add(alert_code_value)
                unique_batch.append(self.fill_legacy_territory_fields(alert))
            server_feature_count += len(unique_batch)
            for alert in unique_batch:
                try:
                    server_area_total += float(alert.get("areaHa") or 0)
                except (TypeError, ValueError):
                    pass
            page_size = int(variables.get("limit") or returned_count or 1)
            if expected_total_count:
                effective_pages = (
                    expected_total_count + page_size - 1
                ) // page_size
                total_pages = max(page, metadata_pages, effective_pages)
            else:
                total_pages = max(page, metadata_pages)

            # Validate, filter and convert each page immediately. Besides using
            # less memory, this distributes the CPU work across the download
            # and removes the long, apparently idle step after the last page.
            self.validate_downloaded_alerts(
                unique_batch,
                start_date,
                end_date,
                period_type,
                alert_code,
                minimum_area,
            )
            if crossing_mode in ("with", "without"):
                filtered_batch = []
                is_new_style = (
                    isinstance(crossing_field, str)
                    and crossing_field.startswith("intersection:")
                )
                # Hoisted out of the per-alert loop: it's a cached value
                # (no network cost), but there's no reason to re-evaluate
                # the same condition hundreds/thousands of times.
                intersections_supported = self.supports_alert_intersections()
                for alert in unique_batch:
                    if crossing_field == "__any__":
                        has_crossing = (
                            self.has_any_intersection(
                                alert, crossing_any_types
                            )
                            if intersections_supported
                            else any(
                                self.has_crossing(alert.get(field))
                                for field, _label in self.CROSSING_OPTIONS
                                if field in supported_fields
                            )
                        )
                    elif is_new_style:
                        type_key = crossing_field.split(":", 1)[1]
                        has_crossing = self.has_intersection_type(
                            alert, type_key
                        )
                    else:
                        has_crossing = self.has_crossing(
                            alert.get(crossing_field)
                        )
                    if (
                        (crossing_mode == "with" and has_crossing)
                        or (crossing_mode == "without" and not has_crossing)
                    ):
                        filtered_batch.append(alert)
            else:
                filtered_batch = unique_batch
            filtered_feature_count += len(filtered_batch)
            page_document, page_skipped_codes = self.to_geojson(
                filtered_batch, period_type, return_stats=True,
                intersection_labels=self.country.get("intersection_labels"),
                has_biome=self.country.get("has_biome", True),
            )
            features.extend(page_document.get("features") or [])
            skipped_geometry_codes.extend(page_skipped_codes)
            if progress_callback is not None:
                progress_callback(page, total_pages, "process")
            if server_feature_count == expected_total_count:
                break
            if server_feature_count > expected_total_count:
                raise RuntimeError(
                    "A API entregou mais alertas do que metadata.totalCount. "
                    "A consulta foi interrompida para evitar dados incorretos."
                )
            if not batch:
                raise RuntimeError(
                    "A API interrompeu a paginação após {} de {} "
                    "alerta(s). Nenhuma camada incompleta foi criada.".format(
                        server_feature_count,
                        expected_total_count,
                    )
                )
            if not unique_batch:
                raise RuntimeError(
                    "A API repetiu uma página sem entregar novos alertas "
                    "({} de {}). Nenhuma camada incompleta foi criada.".format(
                        server_feature_count,
                        expected_total_count,
                    )
                )
            page += 1

        if server_feature_count != expected_total_count:
            raise RuntimeError(
                "A API informou {} alerta(s), mas entregou {}. Nenhuma "
                "camada incompleta foi criada.".format(
                    expected_total_count,
                    server_feature_count,
                )
            )
        if fetch_statistics:
            summary = (api_statistics or {}).get("summary") or {}
            summary_total = summary.get("total")
            if summary_total is None:
                raise RuntimeError(
                    "A consulta estatística da plataforma não informou o "
                    "total de alertas. Nenhuma camada foi criada sem essa "
                    "validação."
                )
            if int(summary_total) != expected_total_count:
                raise RuntimeError(
                    "Os resultados da própria API divergiram: o resumo da "
                    "plataforma informou {} alerta(s), enquanto a paginação "
                    "informou {}. Nenhuma camada incorreta foi criada.".format(
                        int(summary_total),
                        expected_total_count,
                    )
                )
            summary_area = summary.get("area")
            if summary_area is not None:
                try:
                    summary_area = float(summary_area)
                except (TypeError, ValueError) as error:
                    raise RuntimeError(
                        "A consulta estatística retornou uma área inválida."
                    ) from error
                # Tolerance instead of comparing values rounded to 0.1 ha:
                # the summary is aggregated on the server and the per-alert
                # areas are summed here, so tiny float/rounding differences
                # (e.g. 1234.45 vs 1234.4499) must not abort a valid
                # download. The alert COUNT above is still checked exactly.
                tolerance = max(0.1, abs(summary_area) * 1e-4)
                if abs(summary_area - server_area_total) > tolerance:
                    raise RuntimeError(
                        "Os resultados da própria API divergiram: o resumo "
                        "da plataforma informou {:.1f} ha, mas a soma dos "
                        "alertas recebidos foi {:.1f} ha. Nenhuma camada "
                        "incorreta foi criada.".format(
                            summary_area,
                            server_area_total,
                        )
                    )
        document = {"type": "FeatureCollection", "features": features}
        loaded_feature_count = len(features)
        skipped_geometry_count = len(skipped_geometry_codes)
        if progress_callback is not None:
            progress_callback(total_pages, total_pages, "finalize")
        output_path = self.save_temporary_geojson(document)
        return {
            "path": output_path,
            "api_feature_count": filtered_feature_count,
            "feature_count": loaded_feature_count,
            "skipped_geometry_count": skipped_geometry_count,
            "skipped_geometry_codes": skipped_geometry_codes,
            "server_feature_count": server_feature_count,
            "pages": downloaded_pages,
            "pagination_warning": None,
            "api_statistics": api_statistics or {},
        }

    def alerts_statistics(
        self,
        alert_codes=None,
        property_codes=None,
        start_date=None,
        end_date=None,
        period_type=PERIOD_DETECTION,
        minimum_area=0.0,
        sources=None,
        bbox=None,
        territory_ids=None,
        territory_category=None,
    ):
        """Returns the platform summary without downloading the alerts."""
        variables = {
            "alertCodes": [str(code) for code in (alert_codes or [])],
            "propertyCodes": [str(code) for code in (property_codes or [])],
            "startDate": start_date,
            "endDate": end_date,
            "dateType": (
                "PublishedAt"
                if period_type == self.PERIOD_PUBLICATION
                else "DetectedAt"
            ),
            "startSize": float(minimum_area or 0),
            "endSize": 9999999.0,
            "territoryIds": [int(value) for value in (territory_ids or [])],
            "territoryCategory": territory_category,
            "sources": list(sources or ["All"]),
            "intersectWithCar": None,
            "isInAuthorizedArea": None,
            "deforestationClasses": ["All"],
            "actionTypesIds": [],
            "boundingBox": (
                [float(value) for value in bbox] if bbox is not None else None
            ),
        }
        legacy = self.supported_legacy_territory_fields()
        if "crossedCities" in legacy and "crossedStates" in legacy:
            summary_territories = "crossedCities\ncrossedStates"
        elif self.supports_alert_intersections():
            summary_territories = self.SUMMARY_ALERT_INTERSECTIONS_FIELDS
        else:
            summary_territories = ""
        query = self.ALERTS_SUMMARY_QUERY.replace(
            "__SUMMARY_COUNT_FIELDS__",
            "\n".join(self.supported_summary_fields()),
        ).replace("__SUMMARY_ALERT_TERRITORIES__", summary_territories)
        data = self.graphql(query, variables)
        result = data.get("alerts") or {}
        summary = result.get("summary") or {}
        for key in (
            "biggestAlert", "lowestAlert", "biggestDeforestationSpeedAlert",
        ):
            self.fill_legacy_territory_fields(summary.get(key))
        return {
            "summary": result.get("summary") or {},
            "rankingByBiome": result.get("rankingByBiome") or [],
            "rankingByCity": result.get("rankingByCity") or [],
            "rankingByState": result.get("rankingByState") or [],
        }

    @classmethod
    def validate_downloaded_alerts(
        cls,
        alerts,
        start_date,
        end_date,
        period_type,
        alert_code,
        minimum_area,
    ):
        start = cls.parse_date(start_date)
        end = cls.parse_date(end_date)
        date_field = (
            "publishedAt"
            if period_type == cls.PERIOD_PUBLICATION
            else "detectedAt"
        )
        for alert in alerts:
            code = str(alert.get("alertCode") or "")
            reference = cls.parse_date(alert.get(date_field))
            if (
                start is not None
                and end is not None
                and (
                    reference is None
                    or reference < start
                    or reference > end
                )
            ):
                raise RuntimeError(
                    "A API devolveu o alerta {} fora do período solicitado."
                    .format(code or "sem código")
                )
            try:
                area = float(alert.get("areaHa") or 0)
            except (TypeError, ValueError):
                area = 0.0
            if area + 1e-9 < float(minimum_area or 0):
                raise RuntimeError(
                    "A API devolveu o alerta {} abaixo da área mínima."
                    .format(code or "sem código")
                )
            if alert_code and code != str(alert_code):
                raise RuntimeError(
                    "A API devolveu um código diferente do solicitado."
                )

    def alert_details(self, alert_code):
        """Alert details (query alert), kept for ALERT_DETAILS_SECONDS by
        alertCode: opening the same alert again doesn't query the API."""
        key = (self.endpoint, str(alert_code))
        cached = _ALERT_DETAILS.get(key)
        if cached and time.monotonic() - cached[0] < self.ALERT_DETAILS_SECONDS:
            return json.loads(cached[1])
        data = self.graphql(
            self.query_with_analytic_fields(self.ALERT_DETAIL_QUERY),
            {"alertCode": int(alert_code)},
        )
        alert = data.get("alert")
        if not alert:
            raise RuntimeError("A API não encontrou o alerta informado.")
        alert = self.fill_legacy_territory_fields(alert)
        try:
            _ALERT_DETAILS[key] = (
                time.monotonic(), json.dumps(alert, ensure_ascii=False)
            )
        except (TypeError, ValueError):
            pass
        return alert

    def wms_layer_names(self, wms_url):
        """Names published by the map server (GetCapabilities), cached."""
        cache = getattr(self, "_wms_layer_names", None)
        if cache is None:
            cache = self._wms_layer_names = {}
        if wms_url in cache:
            return cache[wms_url]
        from qgis.core import QgsBlockingNetworkRequest

        request = QgsBlockingNetworkRequest()
        error = request.get(QNetworkRequest(QUrl(
            wms_url + "?service=WMS&version=1.3.0&request=GetCapabilities"
        )))
        if error != QgsBlockingNetworkRequest.ErrorCode.NoError:
            raise RuntimeError(request.errorMessage() or "GetCapabilities")
        content = bytes(request.reply().content()).decode(
            "utf-8", errors="replace"
        )
        names = set(re.findall(r"<Name>\s*([^<\s]+)\s*</Name>", content))
        cache[wms_url] = names
        return names

    TERRITORY_ID_FIELDS = ("id", "territoryId", "value", "code", "key")
    TERRITORY_NAME_FIELDS = (
        "name", "label", "text", "territoryName", "description", "title",
    )

    TYPE_FIELDS_SELECTION = (
        "fields { name type { name kind "
        "ofType { name kind ofType { name kind ofType { name kind } } } "
        "} }"
    )

    def _type_fields(self, type_name):
        if type_name in self._type_fields_cache:
            return self._type_fields_cache[type_name]
        try:
            data = self._type_fields_query(type_name)
        except (ApiAuthenticationError, QueryCancelledError):
            # Expired session / user cancel must reach the caller, not
            # be turned into "field not supported" or an empty list.
            raise
        except RuntimeError:
            return []
        fields = (data.get("__type") or {}).get("fields") or []
        self._type_fields_cache[type_name] = fields
        return fields

    def _type_fields_query(self, type_name):
        return self.graphql(
            "query { __type(name: %s) { %s } }"
            % (json.dumps(type_name), self.TYPE_FIELDS_SELECTION)
        )

    def prefetch_login_catalogs(self):
        """Fetch the login schema catalogs in one request and fill their
        caches. On failure, leave the regular methods to fetch them."""
        if self._source_types is not None and (
            self._territory_options is not None
            or "TerritoryCategory" in self._type_fields_cache
        ):
            return
        query = (
            "query LoginCatalogs {\n"
            "  sourceTypes: __type(name: \"SourceTypes\") {\n"
            "    enumValues { name description }\n"
            "  }\n"
            "  territoryCategory: __type(name: \"TerritoryCategory\") {\n"
            "    " + self.TYPE_FIELDS_SELECTION + "\n"
            "  }\n"
            "}"
        )
        try:
            data = self.graphql(query)
        except (ApiAuthenticationError, QueryCancelledError):
            raise
        except Exception as error:
            QgsMessageLog.logMessage(
                "Combined catalog request failed, falling back to "
                "separate requests: {}".format(error),
                "MapBiomas Alerta Oficial",
                MSG_INFO,
            )
            return
        if self._source_types is None:
            source_info = data.get("sourceTypes")
            if source_info is not None:
                self._source_types = self._parse_source_types(source_info)
        if "TerritoryCategory" not in self._type_fields_cache:
            self._type_fields_cache["TerritoryCategory"] = (
                (data.get("territoryCategory") or {}).get("fields") or []
            )

    @staticmethod
    def _named_type(type_info):
        while type_info and not type_info.get("name"):
            type_info = type_info.get("ofType")
        return (type_info or {}).get("name")

    def territory_options(self):
        """Territory categories of the platform (territoryOptions), cached
        per client/country. The documentation doesn't list the fields of
        each territory, so they are discovered by introspection first
        (asking for a field that doesn't exist fails the whole query)."""
        if self._territory_options is not None:
            return self._territory_options
        item_type = "TerritoryOption"
        for field in self._type_fields("TerritoryCategory"):
            if field.get("name") == "territories":
                item_type = self._named_type(field.get("type")) or item_type
        item_fields = {
            field.get("name") for field in self._type_fields(item_type)
        }
        id_field = next(
            (name for name in self.TERRITORY_ID_FIELDS if name in item_fields),
            None,
        )
        name_field = next(
            (name for name in self.TERRITORY_NAME_FIELDS if name in item_fields),
            None,
        )
        if id_field is None and item_fields:
            raise RuntimeError(
                "campos de território não reconhecidos: {}".format(
                    ", ".join(sorted(item_fields))
                )
            )
        if id_field is not None:
            attempts = [(id_field, name_field)]
        else:
            # Introspection disabled on the server: try the usual shapes.
            attempts = [
                ("id", "name"), ("value", "label"), ("id", "label"),
                ("code", "name"), ("id", None),
            ]
        data = None
        last_error = None
        for id_field, name_field in attempts:
            wanted = [id_field] + ([name_field] if name_field else [])
            try:
                data = self.graphql(
                    "query TerritoryOptions { territoryOptions { category "
                    "categoryName territories { %s } } }" % " ".join(wanted)
                )
                break
            except (ApiAuthenticationError, QueryCancelledError):
                # Expired session / user cancel must reach the caller, not
                # be turned into "field not supported" or an empty list.
                raise
            except RuntimeError as error:
                last_error = error
        if data is None:
            raise RuntimeError(str(last_error))
        options = []
        for option in data.get("territoryOptions") or []:
            options.append({
                "category": option.get("category"),
                "categoryName": option.get("categoryName"),
                "territories": [
                    {
                        "id": item.get(id_field),
                        "name": item.get(name_field) if name_field else None,
                    }
                    for item in (option.get("territories") or [])
                ],
            })
        self._territory_options = options
        QgsMessageLog.logMessage(
            "territoryOptions: {} category(ies) ({})".format(
                len(options),
                ", ".join(
                    str(o.get("category") or o.get("categoryName"))
                    for o in options
                ),
            ),
            "MapBiomas Alerta Oficial",
            MSG_INFO,
        )
        return self._territory_options

    def biome_territories(self, category_match="biom", not_found_label="bioma"):
        """(category, [(id, name), ...], error) for the territory category
        matching `category_match`. ``error`` explains an empty list, for
        the panel's hint."""
        try:
            options = self.territory_options()
        except (ApiAuthenticationError, QueryCancelledError):
            # Expired session / user cancel must reach the caller, not
            # be turned into "field not supported" or an empty list.
            raise
        except Exception as error:
            QgsMessageLog.logMessage(
                "territoryOptions unavailable: {}".format(error),
                "MapBiomas Alerta Oficial",
                MSG_WARNING,
            )
            return None, [], str(error)
        for option in options:
            key = "{} {}".format(
                option.get("category") or "", option.get("categoryName") or ""
            ).casefold()
            if category_match not in key:
                continue
            territories = []
            for item in option.get("territories") or []:
                try:
                    territory_id = int(item.get("id"))
                except (TypeError, ValueError):
                    continue
                territories.append(
                    (territory_id, str(item.get("name") or territory_id))
                )
            if not territories:
                return None, [], {"reason": "empty"}
            return option.get("category"), sorted(
                territories, key=lambda value: value[1]
            ), None
        return None, [], {
            "reason": "missing",
            "available": [
                str(o.get("categoryName") or o.get("category"))
                for o in options
            ],
        }

    def rural_property(self, property_code):
        code = str(property_code or "").strip()
        if not code:
            return {}
        if code not in self._rural_property_cache:
            argument, fields = self.rural_property_schema()
            query = self.RURAL_PROPERTY_QUERY.replace(
                "__RURAL_PROPERTY_ARGUMENT__", argument
            ).replace(
                "__RURAL_PROPERTY_FIELDS__", "\n".join(fields)
            )
            data = self.graphql(query, {"propertyCode": code})
            self._rural_property_cache[code] = data.get("ruralProperty") or {}
        return self._rural_property_cache[code]

    @staticmethod
    def has_crossing(value):
        if value is None:
            return False
        if isinstance(value, (list, tuple, dict, str)):
            return bool(value)
        try:
            return float(value) > 0
        except (TypeError, ValueError):
            return bool(value)

    @staticmethod
    def has_intersection_type(alert, type_key):
        """Checks, within the alertIntersections field, whether an entry
        of the requested type (type_key) with a real crossing exists
        (totalAreaHa > 0 or at least one territory in names) — used by the
        "Crossing type" filter when the API supports alertIntersections
        (see ALERT_INTERSECTIONS_FIELDS)."""
        for entry in alert.get("alertIntersections") or []:
            if entry.get("type") != type_key:
                continue
            total_area = entry.get("totalAreaHa")
            if total_area not in (None, 0, 0.0):
                return True
            if entry.get("names"):
                return True
        return False

    @staticmethod
    def has_any_intersection(alert, allowed_types=None):
        """True when an alert crosses an allowed non-contextual type.

        Territorial context types such as country, department, municipality,
        biome and watershed do not count as selectable crossings."""
        allowed = set(allowed_types) if allowed_types else None
        for entry in alert.get("alertIntersections") or []:
            type_key = str(entry.get("type") or "")
            if type_key in INTERSECTION_CONTEXT_TYPES:
                continue
            if allowed is not None and type_key not in allowed:
                continue
            total_area = entry.get("totalAreaHa")
            if total_area not in (None, 0, 0.0):
                return True
            if entry.get("names"):
                return True
        return False

    ALERT_INTERSECTIONS_FIELDS = """
        alertIntersections {
          type
          name
          names
          codes
          category
          totalAreaHa
          units {
            code
            name
            areaHa
            crossAreaHa
            version
          }
        }
    """

    # Compact intersection fields used when sampling only the available
    # crossing types, without the heavier per-territory units breakdown.
    ALERT_INTERSECTIONS_DISCOVERY_FIELDS = """
        alertIntersections {
          type
          name
          category
          totalAreaHa
        }
    """

    # Biome/state/city names and per-territory areas are requested when
    # available; otherwise they are derived from alertIntersections.
    LEGACY_TERRITORY_NAMES = ("crossedBiomes", "crossedStates", "crossedCities")
    LEGACY_TERRITORY_LISTS = (
        "crossedBiomesList", "crossedStatesList", "crossedCitiesList",
    )
    # alertIntersections types for each field, in order of preference
    # (Brazil's type first, then the equivalent level in other countries:
    # department/province for state, municipality/district for city).
    LEGACY_TERRITORY_TYPES = {
        "crossedBiomes": ("BIOME", "REFINED_BIOME"),
        "crossedStates": ("STATE", "DEPARTMENT", "PROVINCE"),
        "crossedCities": ("CITY", "MUNICIPALITY", "DISTRICT"),
    }
    SUMMARY_ALERT_INTERSECTIONS_FIELDS = (
        "alertIntersections { type names }"
    )

    def supported_legacy_territory_fields(self):
        """The LEGACY_TERRITORY_* fields AlertData still has. If the
        introspection failed, assumes all of them."""
        self.supported_analytic_fields()
        available = self._alert_data_fields
        fields = self.LEGACY_TERRITORY_NAMES + self.LEGACY_TERRITORY_LISTS
        if available is None:
            return list(fields)
        return [field for field in fields if field in available]

    def legacy_territory_fields_missing(self):
        return len(self.supported_legacy_territory_fields()) < len(
            self.LEGACY_TERRITORY_NAMES + self.LEGACY_TERRITORY_LISTS
        )

    @classmethod
    def fill_legacy_territory_fields(cls, alert):
        """Fills crossedBiomes/States/Cities (and their ...List areas)
        from alertIntersections when the API didn't return them. Fields
        the API did return are never touched."""
        if not isinstance(alert, dict):
            return alert
        by_type = {}
        for entry in alert.get("alertIntersections") or []:
            by_type.setdefault(
                str(entry.get("type") or "").upper(), []
            ).append(entry)
        if not by_type:
            return alert
        for field, types in cls.LEGACY_TERRITORY_TYPES.items():
            list_field = field + "List"
            if field in alert and list_field in alert:
                continue
            type_key = next((key for key in types if key in by_type), None)
            if type_key is None:
                continue
            names = []
            units = []
            for entry in by_type[type_key]:
                names.extend(
                    name for name in entry.get("names") or [] if name
                )
                units.extend(
                    {"name": unit.get("name"), "areaHa": unit.get("crossAreaHa")}
                    for unit in entry.get("units") or []
                    if unit.get("name")
                )
            if field not in alert:
                alert[field] = list(dict.fromkeys(names))
            if list_field not in alert and units:
                alert[list_field] = units
        return alert

    def query_with_analytic_fields(
        self, query, fields=None, include_intersections=True
    ):
        if fields is None:
            fields = self.supported_analytic_fields()
        query = query.replace(
            "__ANALYTIC_FIELDS__",
            "\n".join(fields),
        )
        legacy = self.supported_legacy_territory_fields()
        query = query.replace(
            "__LEGACY_TERRITORY_NAMES__",
            "\n".join(
                field for field in self.LEGACY_TERRITORY_NAMES
                if field in legacy
            ),
        ).replace(
            "__LEGACY_TERRITORY_LISTS__",
            "\n".join(
                field for field in self.LEGACY_TERRITORY_LISTS
                if field in legacy
            ),
        )
        # Without the legacy fields, biome/state/city come only from
        # alertIntersections — so it's needed even when the caller
        # didn't ask for it.
        if self.legacy_territory_fields_missing():
            include_intersections = True
        # alertIntersections is included only when supported by the active
        # schema and requested by the caller.
        query = query.replace(
            "__ALERT_INTERSECTIONS__",
            self.ALERT_INTERSECTIONS_FIELDS
            if include_intersections and self.supports_alert_intersections()
            else "",
        )
        return query

    def supported_analytic_fields(self):
        if self._supported_analytic_fields is not None:
            return self._supported_analytic_fields
        query = """
            query AlertDataFields {
              __type(name: "AlertData") {
                fields { name }
              }
            }
        """
        try:
            data = self.graphql(query)
            available = {
                item.get("name")
                for item in (
                    data.get("__type", {}).get("fields") or []
                )
            }
            # The schema is the same in every country, so Brazil-only
            # categories (see country_config.BRAZIL_ONLY_ANALYTIC_FIELDS)
            # are left out elsewhere instead of becoming empty columns.
            excluded = set(self.country.get("analytic_fields_exclude") or ())
            self._supported_analytic_fields = [
                field for field in (
                    list(self.ANALYTIC_FIELDS) + list(self.AREA_MAP_FIELDS)
                )
                if field in available and field not in excluded
            ]
            # Reuses AlertData introspection to include alertIntersections
            # only when the field is supported.
            self._supports_alert_intersections = (
                "alertIntersections" in available
            )
            self._alert_data_fields = available
            self.analytic_fields_error = None
        except (ApiAuthenticationError, QueryCancelledError):
            # Expired session / user cancel must reach the caller, not
            # be turned into "field not supported" or an empty list.
            raise
        except Exception as error:
            self._supported_analytic_fields = None
            self._supports_alert_intersections = None
            self._alert_data_fields = None
            self.analytic_fields_error = str(error)
            QgsMessageLog.logMessage(
                "Failed to query analytic fields at {}: {}".format(
                    self.endpoint, error
                ),
                "MapBiomas Alerta Oficial",
                MSG_WARNING,
            )
        return self._supported_analytic_fields or []

    def supports_alert_intersections(self):
        """True if this API's schema already has the unified
        alertIntersections field (recommended replacement for the
        crossed* fields, see comment above). Calls
        supported_analytic_fields() if it hasn't run yet, since both use
        the same AlertData introspection."""
        if self._supports_alert_intersections is None:
            self.supported_analytic_fields()
        return bool(self._supports_alert_intersections)

    def source_types(self):
        if self._source_types is not None:
            return self._source_types
        query = """
            query SourceTypes {
              __type(name: "SourceTypes") {
                enumValues { name description }
              }
            }
        """
        data = self.graphql(query)
        self._source_types = self._parse_source_types(
            data.get("__type", {})
        )
        return self._source_types

    @staticmethod
    def _parse_source_types(type_info):
        values = (type_info or {}).get("enumValues") or []
        return [
            (
                item.get("name"),
                item.get("description") or item.get("name"),
            )
            for item in values
            if item.get("name") and item.get("name") != "All"
        ]

    def _is_platform_host(self, host):
        host = str(host or "").casefold()
        if not host:
            return False
        own_hosts = {
            QUrl(str(value)).host().casefold()
            for value in (
                self.endpoint,
                self.country.get("platform_url"),
                self.country.get("api_url"),
            )
            if value
        }
        own_hosts.discard("")
        return host in own_hosts

    def token_allowed_for(self, url):
        """True if an authenticated download of ``url`` would really send
        the token (relative URLs resolve to the platform)."""
        image_url = QUrl(str(url))
        if image_url.isRelative():
            return True
        return self._is_platform_host(image_url.host())

    def download_image(self, url, authenticated=False):
        """Downloads a published image, following redirects."""
        image_url = QUrl(str(url))
        if image_url.isRelative():
            image_url = QUrl(
                self.country.get("platform_url", self.endpoint)
            ).resolved(image_url)
        image_host = image_url.host()
        cache_key = image_url.toString()
        cached_image = _IMAGES.get(cache_key)
        if cached_image is not None:
            _IMAGES.move_to_end(cache_key)
            return cached_image
        failed_at = self._image_host_failures.get(image_host)
        if failed_at is not None and time.monotonic() - failed_at < 60:
            raise RuntimeError(
                "O servidor de imagens está temporariamente indisponível."
            )
        request = QNetworkRequest(image_url)
        request.setRawHeader(b"Accept", b"image/*")
        request.setRawHeader(b"User-Agent", USER_AGENT)
        platform_url = str(self.country.get("platform_url") or "").rstrip("/")
        if platform_url:
            request.setRawHeader(b"Origin", platform_url.encode("utf-8"))
            request.setRawHeader(
                b"Referer",
                (platform_url + "/").encode("utf-8"),
            )
        # The API token only goes to the platform's own hosts — image URLs
        # usually point to a storage/CDN host, which must never receive it.
        send_token = bool(
            authenticated and self.token and self._is_platform_host(image_host)
        )
        try:
            request.setAttribute(
                QNetworkRequest.Attribute.RedirectPolicyAttribute,
                (
                    # Redirects keep the headers: with the token, stay on
                    # the same origin.
                    QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy
                    if send_token
                    else QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy
                ),
            )
        except AttributeError:
            pass
        if send_token:
            request.setRawHeader(
                b"Authorization",
                ("Bearer " + self.token).encode("utf-8"),
            )
        reply = QgsNetworkAccessManager.instance().get(request)
        event_loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(event_loop.quit)
        reply.finished.connect(event_loop.quit)
        timer.start(self.IMAGE_TIMEOUT_MILLISECONDS)
        event_loop.exec()
        if timer.isActive():
            timer.stop()
        if not reply.isFinished():
            reply.abort()
            reply.deleteLater()
            self._image_host_failures[image_host] = time.monotonic()
            raise RuntimeError("O servidor de imagens não respondeu em 30 segundos.")
        data = bytes(reply.readAll())
        error = reply.error()
        message = reply.errorString()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        reply.deleteLater()
        # A non-empty 2xx response is accepted even if Qt also reports a
        # network error.
        succeeded = bool(data) and status and 200 <= int(status) < 300
        if not succeeded and (error or not data):
            if any(
                marker in str(message).casefold()
                for marker in ("expir", "timeout", "timed out")
            ):
                self._image_host_failures[image_host] = time.monotonic()
            raise RuntimeError(
                "Não foi possível baixar a imagem (HTTP {}): {}".format(
                    status or "?",
                    message,
                )
            )
        self._image_host_failures.pop(image_host, None)
        _IMAGES[cache_key] = data
        while _IMAGES and (
            len(_IMAGES) > self.IMAGE_CACHE_MAX_ITEMS
            or sum(len(value) for value in _IMAGES.values())
            > self.IMAGE_CACHE_MAX_BYTES
        ):
            _IMAGES.popitem(last=False)
        return data

    def graphql(self, query, variables=None, authenticated=True):
        """One request, retried on temporary failures (network, timeout,
        HTTP 429/5xx) with exponential backoff plus jitter, at most
        MAX_ATTEMPTS times. Validation/authentication errors are raised at
        once: repeating the same request would not fix them."""
        attempt = 1
        while True:
            try:
                return self.graphql_many(
                    query, [variables], authenticated
                )[0]
            except TransientApiError as error:
                if attempt >= self.MAX_ATTEMPTS:
                    raise RuntimeError(
                        "{} (sem sucesso após {} tentativas)".format(
                            error, attempt
                        )
                    ) from error
                delay = self._backoff_delay(attempt, error.retry_after)
                QgsMessageLog.logMessage(
                    "Temporary API failure ({}); attempt {} of {}, "
                    "retrying in {:.1f} s.".format(
                        error, attempt, self.MAX_ATTEMPTS, delay
                    ),
                    "MapBiomas Alerta Oficial",
                    MSG_INFO,
                )
                self._wait(delay)
                attempt += 1

    def _backoff_delay(self, attempt, retry_after=None):
        """1 s, 2 s, 4 s... plus a random jitter of up to 1 s; never less
        than the server's Retry-After."""
        delay = self.BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
        # Jitter only spreads retries in time; SystemRandom keeps security
        # linters quiet about the standard pseudo-random generator.
        delay += secrets.SystemRandom().uniform(0, self.BACKOFF_BASE_SECONDS)
        if retry_after:
            delay = max(delay, float(retry_after))
        return min(delay, self.BACKOFF_MAX_SECONDS)

    def _wait(self, seconds):
        """Waits without freezing the panel (local event loop) and stops
        early if the user cancels the current download."""
        deadline = time.monotonic() + max(0.0, float(seconds))
        event_loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(100)
        timer.timeout.connect(event_loop.quit)
        timer.start()
        try:
            while time.monotonic() < deadline:
                if self._cancel_requested:
                    self._cancel_requested = False
                    raise QueryCancelledError(
                        "Consulta cancelada pelo usuário."
                    )
                event_loop.exec()
        finally:
            timer.stop()

    @staticmethod
    def _retry_after_seconds(reply):
        try:
            value = bytes(reply.rawHeader(b"Retry-After")).decode().strip()
        except Exception:
            return None
        if value.isdigit():
            return int(value)
        return None

    def graphql_many(
        self, query, variables_list, authenticated=True,
        timeout_milliseconds=None,
    ):
        """Sends one POST per variables dict at the same time and waits for
        all of them in a single event loop (on the UI thread).
        Returns the data dicts in the same order; the first failing reply
        raises exactly as a single graphql() call would."""
        if authenticated and not self.token:
            raise RuntimeError("A sessão da API não está autenticada.")
        manager = QgsNetworkAccessManager.instance()
        replies = [
            manager.post(
                self._graphql_request(authenticated),
                json.dumps(
                    {"query": query, "variables": variables or {}},
                    ensure_ascii=False,
                ).encode("utf-8"),
            )
            for variables in variables_list
        ]
        self._active_replies = list(replies)
        event_loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        state = {"timed_out": False}

        def check_done():
            if all(reply.isFinished() for reply in replies):
                event_loop.quit()

        def timeout():
            state["timed_out"] = True
            for reply in replies:
                if not reply.isFinished():
                    reply.abort()
            event_loop.quit()

        timer.timeout.connect(timeout)
        for reply in replies:
            reply.finished.connect(check_done)
        timer.start(timeout_milliseconds or self.TIMEOUT_MILLISECONDS)
        if not all(reply.isFinished() for reply in replies):
            event_loop.exec()
        self._active_replies = []
        if timer.isActive():
            timer.stop()
        try:
            return [
                self._parse_graphql_reply(
                    reply, state["timed_out"], authenticated
                )
                for reply in replies
            ]
        finally:
            for reply in replies:
                reply.deleteLater()

    def _graphql_request(self, authenticated):
        request = QNetworkRequest(QUrl(self.endpoint))
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/json",
        )
        request.setRawHeader(b"Accept", b"application/json")
        request.setRawHeader(b"User-Agent", USER_AGENT)
        if authenticated:
            request.setRawHeader(
                b"Authorization",
                ("Bearer " + self.token).encode("utf-8"),
            )
        return request

    def _parse_graphql_reply(self, reply, timed_out, authenticated):
        response = bytes(reply.readAll()).decode("utf-8", errors="replace")
        network_error = reply.error()
        error_message = reply.errorString()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)

        if self._cancel_requested:
            self._cancel_requested = False
            raise QueryCancelledError("Consulta cancelada pelo usuário.")
        if timed_out:
            raise TransientApiError("A consulta à API excedeu o tempo limite.")
        if status == 401:
            self.logout()
            raise ApiAuthenticationError(
                "A sessão expirou ou as credenciais são inválidas. "
                "Entre novamente na API."
            )
        if status == 403:
            raise RuntimeError("A API recusou o acesso (HTTP 403).")
        if status == 429:
            raise TransientApiError(
                "O limite de requisições da API foi atingido (HTTP 429). "
                "Aguarde e tente novamente.",
                retry_after=self._retry_after_seconds(reply),
            )
        if status and int(status) >= 500:
            raise TransientApiError(
                "A API está temporariamente indisponível (HTTP {}).".format(
                    status
                ),
                retry_after=self._retry_after_seconds(reply),
            )

        # A 2xx status with a parseable JSON body means the request
        # actually succeeded, even if Qt also reports a network_error
        # (some servers close the connection right after sending the
        # body, which Qt can flag as an error despite the full response
        # having already arrived). Trust the HTTP response over that
        # flag; only fall back to it when there's no usable body.
        document = None
        if status and 200 <= int(status) < 300 and response:
            try:
                document = json.loads(response)
            except json.JSONDecodeError:
                document = None

        if document is None and response and status and 400 <= int(status) < 500:
            # GraphQL validation errors come as HTTP 400 with a JSON
            # "errors" body — keep that message instead of a generic
            # "Erro de rede (HTTP 400)".
            try:
                candidate = json.loads(response)
            except json.JSONDecodeError:
                candidate = None
            if isinstance(candidate, dict) and candidate.get("errors"):
                document = candidate

        if document is None:
            if network_error and not status:
                # No HTTP answer at all (connection refused/reset, DNS,
                # TLS...): temporary, worth a retry with backoff.
                raise TransientApiError(
                    "Erro de rede: {}".format(error_message)
                )
            if network_error:
                raise RuntimeError(
                    "Erro de rede{}: {}".format(
                        " (HTTP {})".format(status) if status else "",
                        error_message,
                    )
                )
            try:
                document = json.loads(response)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    "A API retornou uma resposta inválida."
                ) from error

        errors = document.get("errors") or []
        if errors:
            messages = [
                item.get("message", "Erro não informado")
                for item in errors
            ]
            joined = "\n".join(messages)
            lowered = joined.casefold()
            if authenticated and any(
                term in lowered
                for term in ("unauth", "token", "jwt", "expired", "expir")
            ):
                self.logout()
                raise ApiAuthenticationError(
                    "A sessão da API expirou. Entre novamente."
                )
            raise RuntimeError(joined)
        return document.get("data") or {}

    def cancel_current_request(self):
        active = [
            reply for reply in list(getattr(self, "_active_replies", []))
            if not reply.isFinished()
        ]
        # Set the cancellation flag only while a request is active.
        if active or getattr(self, "_download_running", False):
            self._cancel_requested = True
        for reply in active:
            if not reply.isFinished():
                reply.abort()

    @staticmethod
    def add_intersection_group_columns(properties, entries, labels):
        """One set of columns per crossing type of the country (see
        country_config.intersection_group_fields): names crossed
        (Cz01), total crossed area (Cz01Area) and the area inside each
        territory (Cz01Areas, JSON) — the same layout as Brazil's legacy
        fields (TerraIndig/TIAreaHa/TerraIndigAreas), so charts, the
        specific-value list and the exports handle them the same way."""
        if not labels:
            return
        by_type = {}
        for entry in entries or []:
            by_type.setdefault(str(entry.get("type") or ""), []).append(entry)
        for type_key, field, _label in intersection_group_fields(labels):
            names = []
            areas = {}
            total = 0.0
            for entry in by_type.get(type_key, []):
                try:
                    total += float(entry.get("totalAreaHa") or 0)
                except (TypeError, ValueError):
                    pass
                for unit in entry.get("units") or []:
                    name = str(unit.get("name") or "").strip()
                    if not name:
                        continue
                    try:
                        area = float(
                            unit.get("crossAreaHa")
                            if unit.get("crossAreaHa") is not None
                            else unit.get("areaHa") or 0
                        )
                    except (TypeError, ValueError):
                        area = 0.0
                    areas[name] = areas.get(name, 0.0) + area
                    if name not in names:
                        names.append(name)
                for name in entry.get("names") or []:
                    name = str(name or "").strip()
                    if name and name not in names:
                        names.append(name)
            if not names and total <= 0:
                continue
            if not areas and len(names) == 1 and total > 0:
                areas = {names[0]: total}
            properties[field] = "; ".join(names)
            properties["{}Area".format(field)] = total
            if areas:
                properties["{}Areas".format(field)] = json.dumps(
                    areas, ensure_ascii=False, separators=(",", ":"),
                )

    @staticmethod
    def to_geojson(
        alerts,
        period_type=PERIOD_DETECTION,
        return_stats=False,
        intersection_labels=None,
        has_biome=True,
    ):
        features = []
        skipped_geometry_codes = []
        for alert in alerts:
            geometry = QgsGeometry.fromWkt(alert.get("geometryWkt") or "")
            if geometry.isNull() or geometry.isEmpty():
                skipped_geometry_codes.append(
                    str(alert.get("alertCode") or "no code")
                )
                continue
            source_values = MapBiomasApiClient.value_list(
                alert.get("sources")
            )
            images = sorted(
                alert.get("publishedImages") or [],
                key=lambda item: str(item.get("acquiredAt") or ""),
            )
            before_image = images[0] if images else {}
            after_image = images[-1] if len(images) > 1 else {}
            properties = {
                "CodeAlerta": str(alert.get("alertCode") or ""),
                "AreaHa": alert.get("areaHa"),
                "DataDetec": alert.get("detectedAt"),
                "PubImg": alert.get("publishedAt"),
                "ImgAntes": (
                    before_image.get("acquiredAt")
                    or alert.get("imageAcquiredBeforeAt")
                ),
                "TipoAntes": MapBiomasApiClient.image_type(before_image),
                "ImgDepois": (
                    after_image.get("acquiredAt")
                    or alert.get("imageAcquiredAfterAt")
                ),
                "TipoDepois": MapBiomasApiClient.image_type(after_image),
                "Fonte": MapBiomasApiClient.join_values(source_values),
                "Estado": MapBiomasApiClient.join_values(
                    alert.get("crossedStates")
                ),
                "Municipio": MapBiomasApiClient.join_values(
                    alert.get("crossedCities")
                ),
                "EstadoAreas": MapBiomasApiClient.territory_areas_json(
                    alert.get("crossedStatesList"), min_territories=2
                ),
                "MunicAreas": MapBiomasApiClient.territory_areas_json(
                    alert.get("crossedCitiesList"), min_territories=2
                ),
                "EstadoAreaHa": MapBiomasApiClient.territory_area_total(
                    alert.get("crossedStatesList")
                ),
                "MunicAreaHa": MapBiomasApiClient.territory_area_total(
                    alert.get("crossedCitiesList")
                ),
            }
            # has_biome=False: crossedBiomes returns the wrong territorial
            # level for this country (see country_config.py), so the
            # column is left out instead of exported with bad data.
            if has_biome:
                properties["Bioma"] = MapBiomasApiClient.join_values(
                    alert.get("crossedBiomes")
                )
                properties["BiomaAreas"] = (
                    MapBiomasApiClient.territory_areas_json(
                        alert.get("crossedBiomesList"), min_territories=2
                    )
                )
                properties["BiomaAreaHa"] = (
                    MapBiomasApiClient.territory_area_total(
                        alert.get("crossedBiomesList")
                    )
                )
            reconciled_uc_areas = (
                MapBiomasApiClient.reconcile_conservation_unit_areas(alert)
            )
            if reconciled_uc_areas:
                properties["UnidConservAreas"] = json.dumps(
                    reconciled_uc_areas, ensure_ascii=False,
                    separators=(",", ":"),
                )
            # The per-territory breakdown (BiomaAreas/EstadoAreas/MunicAreas)
            # is reconstructed by parsing opaque BaseJSON fields
            # (crossedBiomesList/crossedStatesList/crossedCitiesList),
            # whose internal format isn't guaranteed by the schema. The
            # alert's official total (crossedBiomesArea/crossedStatesArea/
            # crossedCitiesArea) is reliable; here we check whether the
            # breakdown sum matches that total, to detect (instead of
            # silently assuming) a possible format mismatch.
            reconciliation_categories = [
                ("Estado", "crossedStates", "EstadoAreaHa", "crossedStatesArea"),
                ("Municipio", "crossedCities", "MunicAreaHa", "crossedCitiesArea"),
            ]
            if has_biome:
                reconciliation_categories.insert(
                    0,
                    ("Bioma", "crossedBiomes", "BiomaAreaHa", "crossedBiomesArea"),
                )
            for category_label, names_field, total_field, api_area_field in (
                reconciliation_categories
            ):
                authoritative = alert.get(api_area_field)
                if authoritative is None:
                    continue
                try:
                    authoritative = float(authoritative)
                except (TypeError, ValueError):
                    continue
                territory_names = MapBiomasApiClient.value_list(
                    alert.get(names_field)
                )
                if len(territory_names) <= 1:
                    # With a single territory there's no breakdown to
                    # check; the total is already that territory's area.
                    continue
                divided_sum = properties.get(total_field) or 0.0
                tolerance = max(0.01, 0.005 * authoritative)
                if abs(float(divided_sum) - authoritative) > tolerance:
                    QgsMessageLog.logMessage(
                        (
                            "Alert {}: the split by {} does not match the "
                            "total area reported by the API ({:.4f} ha "
                            "summed vs. {:.4f} ha official). This alert's "
                            "individual values for {} may be "
                            "incorrect.".format(
                                alert.get("alertCode") or "no code",
                                category_label,
                                float(divided_sum),
                                authoritative,
                                category_label,
                            )
                        ),
                        "MapBiomas Alerta Oficial",
                        MSG_WARNING,
                    )
            detected = MapBiomasApiClient.parse_date(alert.get("detectedAt"))
            published = MapBiomasApiClient.parse_date(alert.get("publishedAt"))
            reference = (
                published
                if period_type == MapBiomasApiClient.PERIOD_PUBLICATION
                else detected
            ) or detected or published
            properties["Ano"] = reference.year if reference else None
            properties["Mes"] = reference.month if reference else None
            properties["AnoMes"] = (
                reference.strftime("%Y-%m") if reference else ""
            )
            for api_field, (output_field, numeric) in (
                MapBiomasApiClient.ANALYTIC_FIELDS.items()
            ):
                if api_field not in alert:
                    continue
                value = alert.get(api_field)
                if api_field == "deforestationClasses":
                    value = MapBiomasApiClient.translate_deforestation_classes(
                        value
                    )
                properties[output_field] = (
                    value
                    if numeric
                    else MapBiomasApiClient.join_values(value)
                )
                if not numeric:
                    area_map = MapBiomasApiClient.territory_areas_json(
                        value, min_territories=2
                    )
                    if area_map:
                        properties["{}Areas".format(output_field)] = area_map
            for api_field, (label_field, area_field) in (
                MapBiomasApiClient.AREA_MAP_FIELDS.items()
            ):
                area_map = MapBiomasApiClient.territory_areas_json(
                    alert.get(api_field), category_hint=label_field
                )
                if not area_map:
                    continue
                parsed_area_map = json.loads(area_map)
                properties[label_field] = "; ".join(parsed_area_map.keys())
                # Only worth the per-territory JSON breakdown when there's
                # more than one — a single one just repeats label_field +
                # the alert's own total area.
                if len(parsed_area_map) > 1:
                    properties[area_field] = area_map
                # Unlike Biome/State/City (non-overlapping partitions),
                # the platform itself warns that the crossing list counts
                # each declaration (Conservation Unit, Indigenous Land,
                # Settlement, Quilombo, Biosphere Reserve, Geopark,
                # Permanent Protected Area, Legal Reserve) individually,
                # WITHOUT removing overlaps between different
                # declarations. So the sum can legitimately exceed the
                # total when the crossed territories overlap — that's not
                # an error. This log is purely informational (it never
                # discards the individual values, which keep being used).
                authoritative_field = (
                    MapBiomasApiClient.AREA_MAP_AUTHORITATIVE_TOTALS.get(
                        api_field
                    )
                )
                if authoritative_field and len(parsed_area_map) > 1:
                    authoritative = alert.get(authoritative_field)
                    try:
                        authoritative = (
                            float(authoritative)
                            if authoritative is not None
                            else None
                        )
                    except (TypeError, ValueError):
                        authoritative = None
                    if authoritative is not None:
                        divided_sum = sum(parsed_area_map.values())
                        tolerance = max(0.01, 0.005 * authoritative)
                        if abs(divided_sum - authoritative) > tolerance:
                            QgsMessageLog.logMessage(
                                (
                                    "Alert {}: the sum of the split by {} "
                                    "({:.4f} ha) differs from the total "
                                    "reported by the API ({:.4f} ha). This "
                                    "can be normal when the crossed "
                                    "territories of this category overlap "
                                    "each other (the platform does not "
                                    "remove overlaps between "
                                    "declarations); individual values "
                                    "are still shown.".format(
                                        alert.get("alertCode")
                                        or "no code",
                                        label_field,
                                        divided_sum,
                                        authoritative,
                                    )
                                ),
                                "MapBiomas Alerta Oficial",
                                MSG_INFO,
                            )
            for label_field, (total_field, area_field) in (
                MapBiomasApiClient.TERRITORY_AREA_PAIRS.items()
            ):
                if properties.get(area_field):
                    continue
                labels = MapBiomasApiClient.value_list(
                    properties.get(label_field)
                )
                if len(labels) != 1:
                    continue
                try:
                    total = float(properties.get(total_field) or 0)
                except (TypeError, ValueError):
                    continue
                if total > 0:
                    properties[area_field] = json.dumps(
                        {labels[0]: total}, ensure_ascii=False,
                        separators=(",", ":"),
                    )
            alert_intersections = alert.get("alertIntersections")
            if alert_intersections:
                # Unified crossings field (see ALERT_INTERSECTIONS_FIELDS) —
                # stored as raw JSON, one per alert, also covering the
                # per-country configurable crossing types that the
                # crossed*/AREA_MAP_FIELDS fields above never capture.
                # Available in the "Full attribute table" and used as the
                # basis for the chart grouping by crossing type.
                properties["CruzamentosJson"] = json.dumps(
                    [
                        {
                            "type": entry.get("type"),
                            "name": MapBiomasApiClient.intersection_label_for(
                                entry, intersection_labels
                            ),
                            "totalAreaHa": entry.get("totalAreaHa"),
                            "names": entry.get("names") or [],
                        }
                        for entry in alert_intersections
                        if entry.get("totalAreaHa") not in (None, 0, 0.0)
                        or entry.get("names")
                    ],
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                MapBiomasApiClient.add_intersection_group_columns(
                    properties, alert_intersections, intersection_labels
                )
            features.append(
                {
                    "type": "Feature",
                    "geometry": json.loads(geometry.asJson()),
                    "properties": properties,
                }
            )
        document = {"type": "FeatureCollection", "features": features}
        if return_stats:
            return document, skipped_geometry_codes
        return document

    @staticmethod
    def reconcile_conservation_unit_areas(alert):
        """Fallback when crossedConservationUnitsList is empty for the
        alert. Tries to reconstruct each crossed Conservation Unit's
        individual area by crossing the 6 integral protection/sustainable
        use sublayers (federal/state/municipal). Only returns a result
        when it covers exactly the same names as
        crossedConservationUnits and the sum matches the official total
        area (crossedConservationUnitsArea) — otherwise returns None, and
        the alert stays without a per-unit breakdown (instead of a
        partial or incorrect one). Since AREA_MAP_FIELDS is processed
        after this method in to_geojson(), the direct field takes
        priority and overrides this result whenever it's available."""
        uc_names = set(
            MapBiomasApiClient.value_list(alert.get("crossedConservationUnits"))
        )
        if len(uc_names) <= 1:
            # No ambiguity to resolve; the single-name fallback already
            # handles this case elsewhere.
            return None
        authoritative = alert.get("crossedConservationUnitsArea")
        try:
            authoritative = (
                float(authoritative) if authoritative is not None else None
            )
        except (TypeError, ValueError):
            authoritative = None
        if authoritative is None:
            return None

        candidate = {}
        for names_field, area_field in (
            MapBiomasApiClient.CONSERVATION_UNIT_SUBLAYERS
        ):
            names = MapBiomasApiClient.value_list(alert.get(names_field))
            if len(names) != 1:
                # Ambiguous sublayer (0 or 2+ names) can't be used to
                # assign an area to a specific name.
                continue
            name = names[0]
            if name not in uc_names:
                # Name outside this alert's general Conservation Unit
                # list; shouldn't happen, but we skip it as a safeguard.
                continue
            try:
                area = float(alert.get(area_field))
            except (TypeError, ValueError):
                continue
            candidate[name] = candidate.get(name, 0.0) + area

        if set(candidate.keys()) != uc_names:
            # We didn't cover all crossed names; an incomplete breakdown
            # isn't published.
            return None
        divided_sum = sum(candidate.values())
        tolerance = max(0.01, 0.005 * authoritative)
        if abs(divided_sum - authoritative) > tolerance:
            return None
        return candidate

    @staticmethod
    def join_values(value):
        if value is None:
            return ""
        if not isinstance(value, (list, tuple)):
            return str(value)
        labels = []
        for item in value:
            if isinstance(item, dict):
                label = (
                    item.get("name")
                    or item.get("value")
                    or item.get("label")
                    or item.get("code")
                )
                labels.append(str(label if label is not None else item))
            else:
                labels.append(str(item))
        # Canonical, unambiguous separator for multivalued fields. A comma
        # could be part of a territory's own name.
        return "; ".join(labels)

    @staticmethod
    def value_list(value):
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            result = []
            for item in value:
                rendered = MapBiomasApiClient.join_values([item]).strip()
                if rendered:
                    result.append(rendered)
            return result
        text = str(value).strip()
        if not text:
            return []
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            decoded = None
        if isinstance(decoded, list):
            return MapBiomasApiClient.value_list(decoded)
        # Accept both supported separators when reading multivalued fields.
        separator = ";" if ";" in text else "," if "," in text else None
        if separator is None:
            return [text]
        return [item.strip() for item in text.split(separator) if item.strip()]

    @staticmethod
    def territory_areas_json(value, category_hint=None, min_territories=1):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                return ""

        result = {}

        def add(name, area):
            name = str(name or "").strip()
            if not name:
                return
            try:
                result[name] = result.get(name, 0.0) + float(area)
            except (TypeError, ValueError):
                return

        def visit(item):
            if isinstance(item, list):
                for child in item:
                    visit(child)
                return
            if not isinstance(item, dict):
                return

            name = next(
                (
                    item.get(key)
                    for key in (
                        "name", "label", "territoryName",
                        "city", "state", "biome",
                    )
                    if item.get(key) not in (None, "")
                ),
                None,
            )
            territory = item.get("territory")
            if name is None and isinstance(territory, dict):
                name = next(
                    (
                        territory.get(key)
                        for key in ("name", "label", "city", "state", "biome")
                        if territory.get(key) not in (None, "")
                    ),
                    None,
                )
            area = next(
                (
                    item.get(key)
                    for key in (
                        "areaHa", "area_ha", "area",
                        "crossedArea", "intersectionArea", "alertArea",
                        # Format of Permanent Protected Area/Legal Reserve
                        # items (crossedPermanentProtectedAreaList/
                        # crossedLegalReservesList): comes in snake_case,
                        # doesn't match the camelCase keys above.
                        "intersection_area",
                    )
                    if item.get(key) is not None
                ),
                None,
            )
            if name is None:
                # No readable name (only id + version + area): use the id
                # as identifier, but never let the version become a
                # separate "territory" (see generic fallback below).
                id_key = next(
                    (key for key in item if key.endswith("_id")), None
                )
                if id_key is not None and item.get(id_key) is not None:
                    name = "{} {}".format(category_hint or "Área", item[id_key])
            if name is not None and area is not None:
                add(name, area)
                return
            if any(key.endswith("_version") for key in item):
                # Item recognized as the id/version/area format, but with
                # no usable name or area (e.g. a version without
                # intersection_area) — better to show nothing than show
                # the version as if it were an area.
                return

            for key, child in item.items():
                if isinstance(child, (int, float, str)):
                    add(key, child)
                elif isinstance(child, (dict, list)):
                    visit(child)

        visit(value)
        # A single territory just repeats what the plain Estado/Município/
        # Bioma column already shows — only worth the breakdown when the
        # alert actually spans more than one.
        if len(result) < min_territories:
            return ""
        return (
            json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            if result
            else ""
        )

    @staticmethod
    def territory_area_total(value):
        """Return the numeric sum represented by a territory-area mapping."""
        document = MapBiomasApiClient.territory_areas_json(value)
        if not document:
            return 0.0
        try:
            values = json.loads(document)
        except (TypeError, ValueError, json.JSONDecodeError):
            return 0.0
        total = 0.0
        for area in values.values() if isinstance(values, dict) else []:
            try:
                total += float(area or 0)
            except (TypeError, ValueError):
                continue
        return total

    @staticmethod
    def image_type(image):
        values = [
            str(image.get(key) or "").strip()
            for key in ("constellation", "satellite")
        ]
        return " / ".join(value.upper() for value in values if value)

    @staticmethod
    def parse_date(value):
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    @staticmethod
    def save_temporary_geojson(document):
        temporary_file = tempfile.NamedTemporaryFile(
            prefix="mapbiomas_alertas_api_",
            suffix=".geojson",
            delete=False,
        )
        path = temporary_file.name
        temporary_file.close()
        try:
            with open(path, "w", encoding="utf-8") as output:
                json.dump(document, output, ensure_ascii=False)
        except Exception:
            if os.path.exists(path):
                os.remove(path)
            raise
        atexit.register(MapBiomasApiClient.remove_temporary_file, path)
        return path

    @staticmethod
    def remove_temporary_file(path):
        if path and os.path.exists(path):
            try:
                os.remove(path)
                return True
            except OSError:
                return False
        return True
