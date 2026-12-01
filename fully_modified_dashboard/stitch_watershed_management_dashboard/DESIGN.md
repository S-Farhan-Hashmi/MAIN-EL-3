---
name: Hydrologic Engineering & Watershed Analytics
colors:
  surface: '#f8f9ff'
  surface-dim: '#cbdbf5'
  surface-bright: '#f8f9ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#eff4ff'
  surface-container: '#e5eeff'
  surface-container-high: '#dce9ff'
  surface-container-highest: '#d3e4fe'
  on-surface: '#0b1c30'
  on-surface-variant: '#3e4944'
  inverse-surface: '#213145'
  inverse-on-surface: '#eaf1ff'
  outline: '#6e7a74'
  outline-variant: '#bdc9c3'
  surface-tint: '#006b54'
  primary: '#006750'
  on-primary: '#ffffff'
  primary-container: '#0d8267'
  on-primary-container: '#e8fff4'
  inverse-primary: '#77d8b9'
  secondary: '#006781'
  on-secondary: '#ffffff'
  secondary-container: '#8fdfff'
  on-secondary-container: '#00647d'
  tertiary: '#525a70'
  on-tertiary: '#ffffff'
  tertiary-container: '#6a7289'
  on-tertiary-container: '#faf8ff'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#93f5d4'
  primary-fixed-dim: '#77d8b9'
  on-primary-fixed: '#002118'
  on-primary-fixed-variant: '#00513f'
  secondary-fixed: '#b9eaff'
  secondary-fixed-dim: '#81d1f0'
  on-secondary-fixed: '#001f29'
  on-secondary-fixed-variant: '#004d62'
  tertiary-fixed: '#dae2fd'
  tertiary-fixed-dim: '#bec6e0'
  on-tertiary-fixed: '#131b2e'
  on-tertiary-fixed-variant: '#3f465c'
  background: '#f8f9ff'
  on-background: '#0b1c30'
  surface-variant: '#d3e4fe'
typography:
  display-lg:
    fontFamily: Geist
    fontSize: 40px
    fontWeight: '600'
    lineHeight: 48px
    letterSpacing: -0.03em
  headline-lg:
    fontFamily: Geist
    fontSize: 32px
    fontWeight: '600'
    lineHeight: 40px
    letterSpacing: -0.025em
  headline-lg-mobile:
    fontFamily: Geist
    fontSize: 26px
    fontWeight: '600'
    lineHeight: 34px
    letterSpacing: -0.02em
  headline-md:
    fontFamily: Geist
    fontSize: 24px
    fontWeight: '600'
    lineHeight: 32px
    letterSpacing: -0.02em
  headline-sm:
    fontFamily: Geist
    fontSize: 18px
    fontWeight: '600'
    lineHeight: 24px
    letterSpacing: -0.015em
  title-md:
    fontFamily: Geist
    fontSize: 16px
    fontWeight: '500'
    lineHeight: 22px
    letterSpacing: -0.01em
  body-lg:
    fontFamily: Geist
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 24px
  body-md:
    fontFamily: Geist
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 20px
  body-sm:
    fontFamily: Geist
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 18px
  metric-val-lg:
    fontFamily: JetBrains Mono
    fontSize: 28px
    fontWeight: '600'
    lineHeight: 32px
    letterSpacing: -0.03em
  metric-val-md:
    fontFamily: JetBrains Mono
    fontSize: 18px
    fontWeight: '500'
    lineHeight: 24px
    letterSpacing: -0.02em
  label-md:
    fontFamily: JetBrains Mono
    fontSize: 12px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0.02em
  label-sm:
    fontFamily: JetBrains Mono
    fontSize: 11px
    fontWeight: '500'
    lineHeight: 14px
    letterSpacing: 0.04em
  code-sm:
    fontFamily: JetBrains Mono
    fontSize: 11px
    fontWeight: '400'
    lineHeight: 14px
rounded:
  sm: 0.125rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  gutter: 1rem
  gutter-desktop: 1.5rem
  margin: 1rem
  margin-tablet: 1.5rem
  margin-desktop: 2rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 0.75rem
  space-lg: 1.25rem
  space-xl: 2rem
---

## Brand & Style

The brand personality conveys scientific authority, ecological stewardship, and high-precision instrument engineering. It serves civil engineers, hydrologists, environmental scientists, and municipal watershed operators who require rapid, unequivocal interpretation of sensor telemetry, catchment models, and streamflow forecasts.

The visual style blends **Modern Technical Minimalism** with **Instrument Precision**. Surfaces are pristine and light-dominant, relying on disciplined micro-contrast, calibrated color coding, and razor-sharp structural dividers rather than decorative elements. Every visual decision prioritizes signal over noise: high-density hydrological telemetry, GIS-adjacent elevation contours, and dynamic simulation parameters read clearly even under critical monitoring scenarios.

## Colors

The chromatic architecture is anchored in water-table physics and sensor instrumentation:
- **Primary (`#0D8267` - Deep Emerald):** Represents biological health, nominal basin ecology, calibrated baseline sensors, and primary interactive states.
- **Secondary (`#0E7490` - Oceanic Teal):** Signifies telemetry metrics, active streamflow vectors, precipitation models, and secondary data series.
- **Tertiary (`#0F172A` - Deep Obsidian Navy):** Anchor for high-priority visual data, structural framing, chart axes, and primary typography.
- **Neutral (`#64748B` - Slate Gray):** Dedicated to technical metadata, sensor unit labels (`m³/s`, `pH`, `NTU`), gridlines, and inactive states.

Backgrounds utilize pure optic whites (`#FFFFFF`) layered across subtle cool slate fills (`#F8FAFC` to `#F1F5F9`) to delineate modular telemetry modules without introducing cognitive load. Status indicators deploy disciplined alert ramps: amber (`#D97706`) for hydrological crest advisories, crimson (`#DC2626`) for flash-flood spillway thresholds, and cyan (`#06B6D4`) for sub-surface aquifer recharge states.

## Typography

The typographic hierarchy implements **Geist** for natural-reading administrative prose, catchment labels, and UI navigation, matched with **JetBrains Mono** for numerical stream telemetry, coordinates, model equations, and tabular data registers.

- **Tabular Lining:** All numbers in charts, tables, and sensor summaries must enforce tabular figures (`font-variant-numeric: tabular-nums`) to prevent optical shifts during real-time telemetry updates.
- **Metric Micro-Labels:** Station identifiers, telemetry units, and coordinates utilize `label-sm` or `code-sm` set in uppercase with tracking to maintain immediate scan speed across dense dashboards.
- **Headlines:** Keep line heights tight to facilitate high information density. Avoid decorative weights; titles cap out at `600` weight to preserve a clinical, engineered feel.

## Layout & Spacing

The dashboard operates on a strict **fluid 12-column grid** engineered for data-dense operational displays:

- **Desktop (≥ 1280px):** 12-column fluid grid, `2rem` outer page margins, and `1.5rem` gutters. Layouts support a 3-pane split: collapsible watershed catchment tree navigation (columns 1–3), primary hydrological visualization canvas / hydrograph panels (columns 4–9), and live sensor telemetry stream & model parameters (columns 10–12).
- **Tablet (768px – 1279px):** 8-column layout, `1.5rem` margins, `1rem` gutters. Secondary parameter panels collapse into tabbed sheets beneath the primary hydrograph module.
- **Mobile (< 768px):** 4-column layout, `1rem` margins, `1rem` gutters. Critical warning banners stack at top; telemetry feeds collapse into unified vertical sensor monitors with segmented controls.

Spacing tokens follow a compressed base rhythm (`0.25rem` multiplier) designed for high operational density, ensuring map views, hydrographs, and data tables maximize viewport territory without feeling visually suffocated.

## Elevation & Depth

Visual hierarchy relies on **crisp low-contrast outlines coupled with calibrated micro-shadows**, prioritizing surgical clarity over dramatic depth:

- **Surface Levels:** 
  - *Base Surface:* `#F8FAFC` (Canvas canvas background).
  - *Module Tier (Cards/Panels):* `#FFFFFF` bounded by a 1px border (`#E2E8F0`).
  - *Inset Wells (Data displays, telemetry readouts):* `#F1F5F9` with a subtle inner hairline border (`#CBD5E1`).
  - *Floating Control Overlays (Map toolbars, pan/zoom dials):* `#FFFFFF` with elevated backdrop clarity.
- **Shadow System:** Shadows are tinted with deep oceanic navy (`#0F172A`) at very low opacities to eliminate muddy grays:
  - *Card Rest:* `0 1px 2px 0 rgba(15, 23, 42, 0.04)`
  - *Card Hover / Select:* `0 4px 12px -2px rgba(15, 23, 42, 0.08)`
  - *Floating GIS Controls / Overlays:* `0 8px 24px -4px rgba(15, 23, 42, 0.12), 0 1px 2px 0 rgba(15, 23, 42, 0.06)`
- **Divider Hairlines:** Horizontal and vertical splitters employ precise 1px borders in `#E2E8F0` or `#EEF2F6`, anchoring tabular columns without visual clutter.

## Shapes

The interface embraces a disciplined **Soft (`1`)** corner geometry:
- Standard interactive elements, metric containers, input fields, and telemetry cards utilize `0.25rem` (`4px`) corner radii.
- Surface cards, visualization envelopes, and modals apply `rounded-lg` (`0.5rem` / `8px`).
- Extreme roundedness (pills) is reserved exclusively for micro-status indicators, live telemetry stream tags, and compact toggles to visually detach operational state flags from structural card components.

## Components

### Buttons & Interactive Controls
- **Primary Button:** Solid Emerald fill (`#0D8267`), hover state `#0A6A54`, white text, 4px radius, 0 1px 2px shadow. Active state depresses 1px down.
- **Secondary Button:** White surface, 1px border (`#CBD5E1`), text Navy (`#0F172A`), hover background `#F8FAFC` with border `#94A3B8`.
- **Runoff Model Playback Controls:** Segmented button clusters with hairline slate dividers. Active model step highlights with Oceanic Teal fill (`#0E7490`) and white text.

### Telemetry Badges & Chips
- Monospace typographic treatment (`label-sm`).
- Built as pill shapes with a 1px tint-matched stroke and 10% opacity fill:
  - *Nominal Discharge:* Tint `#0D8267`, stroke `rgba(13, 130, 103, 0.25)`, text `#0D8267`.
  - *Turbidity Alert:* Tint `#D97706`, stroke `rgba(217, 119, 6, 0.3)`, text `#B45309`.
  - *Telemetry Stale / Inactive:* Slate fill `#F1F5F9`, stroke `#CBD5E1`, text `#64748B`.
- Features an integrated 6px pulsing SVG diode indicator dot for live IoT stream status.

### Metric Cards & Hydrological Readouts
- Pure white background, 1px border (`#E2E8F0`), 8px border radius.
- Upper region contains the sensor label and physical station code in `label-sm` (`#64748B`), paired with real-time sync timestamps.
- Body displays the large scalar reading (`metric-val-lg`) in JetBrains Mono with engineering units (`m³/s`, `cfs`, `µS/cm`) styled at 50% opacity neutral.
- Lower module integrates an inline sparkline hydrograph (72-hour curve) with shaded gradient fill (`#0D8267` at 0.12 opacity decaying to 0).

### Runoff Simulation Model Sliders & Steppers
- Low-profile horizontal sliders for soil saturation coefficient, rain duration (hrs), and precipitation intensity (mm/h).
- Track height 4px in `#E2E8F0` with primary emerald progress fills.
- Knurled square or soft-square draggable thumb (`16px × 16px`) with 2px solid white border and high-precision value tooltip pegged above the thumb in JetBrains Mono.

### Data Tables & Sensor Station Grids
- Ultra-crisp table rows with 36px default height for compact data density.
- Alternating row zebra subtle tint optional (`#FAFAFA`), divided by 1px hairline `#F1F5F9`.
- Header elements feature sticky positioning, uppercase `label-sm` in `#64748B`, and subtle column-sort triggers.
- Monospace numeric cells right-aligned; geographical coordinate cells equipped with click-to-center map actions.

### GIS & Elevation Contour Layer Controls
- Floating glass-like toolset docked over contour views: background `#FFFFFF` at 95% opacity with 8px blur, 1px `#E2E8F0` border.
- Vector toggle switches featuring emerald active tracks to cycle between Bathymetry, Topographic Contours, Catchment Polygons, and Satellite Infrared layers.