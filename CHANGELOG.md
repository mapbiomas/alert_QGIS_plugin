# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [1.0.2] - 2026-12

### Changed
- Requests follow the [API usage policy](https://docs.api.alerta.mapbiomas.org/pt-BR/politica-de-uso-da-api): pages of 100 alerts, one at a time, with a 1 s pause between pages.
- Temporary failures (network, timeout, HTTP 429/5xx) are retried with exponential backoff and jitter (up to 4 attempts, honoring `Retry-After`), continuing from the same page.
- The login lasts while the panel is open: `signOut` on "Log out", after a failed login and when the panel or QGIS closes. Switching back to a country while the panel is open reuses its login.
- Searches estimated above 50,000 alerts ask for confirmation and offer the platform's download page.
- The User-Agent carries the plugin version.

### Added
- Two-layer comparison in charts ("Compare with"): side-by-side bars or two lines, absolute values or % of each layer's total, years and months in time order.
- Notice in the Charts tab about partial current-year data, with a link to the platform's alerts-by-status page (and the annual report, RAD, in Brazil).
- Always-visible "Log out" button and a notice that closing the panel signs out.
- Disk cache (7 days) for schema catalogs and login-time checks; in-memory cache for alert details and published images.
- "Other alerts on the same property" loads 10 alerts at a time, with a "Load more" button.

## [1.0.1] - 2026-11

- Fix the Qt6 compatibility check in `compat.py` (polygon geometry type).

## [1.0.0] - 2026-11

First public release in the QGIS Plugin Repository.

### Added
- Support for Brazil, Bolivia, Colombia, Peru and Indonesia, each with its own API endpoint, detection sources, labels and information notice.
- Interface in Portuguese, Spanish and English, including exported file names.
- Areas of interest: whole country, quick area filter (Biome for Brazil, Bolivia and Colombia; Ecozone for Peru; Province for Indonesia), vector layer, coordinate, alert code and rural property (CAR code in Brazil, Catastro Rural national property number in Colombia).
- Filters: detection or publication period (up to one year), quick date ranges, minimum area, detection sources with matching rule, and territorial/environmental crossings.
- Search progress bar with cancel button; official summary shown before the download finishes.
- Summary cards: total alerts, deforested area, daily average, largest/smallest alert, highest speed, municipality with the largest area, overlaps and analyzed period.
- Statistical analysis with bar, pie and line charts, count/sum/average, specific value, category limit and an enlarged chart window.
- Alert details: metadata, crossings, crossed rural properties, other alerts on the same property, before/after satellite images and link to the platform report. The crossings list does not repeat the territorial context (country, region, municipality, biome…) already shown in the alert information.
- "Pressure vector" column (`VetorPressao`) with the deforestation class of each alert, translated to the interface language.
- Exports: attribute table (CSV, XLSX), layer (GeoPackage, Shapefile), chart (PNG), chart alerts (CSV, GeoPackage, Shapefile, including the compared field) and summary (XLSX).
- Data dictionary with the meaning of every column, adapted to the selected country: a "Data dictionary" sheet in XLSX exports and a `<name>_dicionario_dados.csv` file next to CSV, GeoPackage and Shapefile exports (for Shapefiles it also maps the shortened 10-character names to the full names).
- Per-territory area columns (`EstadoAreas`, `MunicAreas`, `BiomaAreas`, …) are filled only when the alert touches more than one territory.
- Peru: the second administrative level is labelled Province.
- Result layers named after the area of interest and period, e.g. `Alertas - Cerrado, 01/01/2025 a 30/07/2025` (Portuguese interface).
- Step-by-step user guides for each country.
