# ELS option generator (Hong Kong)

Reads one site description and draws at least three excavation and lateral support (ELS) options for review.

| Option | When it applies |
|---|---|
| A. Pile wall next to the pile cap | The open cut would leave the site boundary. Always drawn, as the no-borrowing scheme. |
| B. Open cut, 30 degrees at most | Uses adjoining land if it can be borrowed. Flattened below 30 degrees until the slope factor of safety is met. |
| C. Hybrid | Upper cut inside the site with a shorter wall below. Becomes a tied-back wall if there is no room for a cut. |
| D. Wall-to-wall struts | `els_stage.py` only, see below. |
| E. Tied-back wall | Added when the ground differs by `level_difference` (1.0 m) or more between the sides, or with `"include_tieback": true`. Each side is designed for its own ground level. |
| F. Inclined (raking) struts | The middle is dug first and a soil berm at 30 degrees at most stays against the wall. Part of the pile cap is cast, then struts run down from the waling to it. Switch off with `"include_raking": false`. |

Every wall option also gets a study sheet that compares the wall types and the strut levels.

## Run

```
pip install ezdxf shapely numpy pymupdf openpyxl contourpy
python3 els.py sample_site.json out          # add --dwg if ODAFileConverter or LibreDWG dxf2dwg is installed
python3 els.py sample_levels.json outL     # uneven ground: adds the tied-back option
python3 els_site.py sample_multi.json out2     # a site with many pile caps
python3 els_stage.py sample_stage.json out3    # toe levels, F.E.L. profile, sections and backfilling stages
python3 els_markup.py any.pdf comments.json marked.pdf
python3 test_els.py
```

Output: one DXF per option on A1 sheets, `ELS_drawings.pdf`, `ELS_review_markup.pdf` (comments as PDF annotations),
`ELS_schedules.xlsx` and `results.json`. DWG files are in AutoCAD 2000 format.

## Input

`sample_site.json` is a complete, fictitious example. Coordinates are in metres, levels in mPD, strata are listed top down.

- Required: `site_boundary`, `pile_caps`, `ground_level`, `formation_level`, `groundwater_high`, `strata` (`name`, `top`, `gamma`, `phi`; optional `c`, `su`, `N`, `Ka`, `Kp`, `max_slope`, `obstructions`).
- Optional: `cap_thickness`, `surcharge`, `rockhead_level`, `groundwater_low`, `boreholes`, `neighbours`, `utilities`, `adjoining_land` (`tenure`: road, government or private; `borrow`: agreed, possible, unknown or no), `ground_points` (`[x, y, level]` spot levels for uneven ground), and `parameters` to change any value in `DEFAULTS` in `els_calc.py`.

Names that are not recognised stop the run.

### Wall types, strut levels and inclined struts

These are in `els.py` only.

| `wall_type` | Sections compared |
|---|---|
| `planking` | Channel planking, PFC 150x90 to 300x100 |
| `sheet` | Sheet piles FSP II, III, IV, VL and VIL |
| `soldier` | UC or UB soldier piles with lagging |
| `pipe` | Pipe piles, CHS 219 to 813 mm diameter |
| `bored` | Bored piles, 600 to 1500 mm diameter, 1 to 3% steel |
| `diaphragm` | Diaphragm wall, 800 to 1500 mm thick |

Without `wall_type` the script starts from sheet piles and moves to pipe and then bored piles when the moment or the rock asks for it. `min_sheet` sets the smallest sheet pile. Each type is marked Suitable, With conditions or Not suitable, with the reason, from the usual ranges in clause 3.2 of GEO Publication No. 1/2023. All types are compared at the same toe level and moment, so a stiffer wall needs its own staged analysis.

The strut level study compares no strut, one layer high, in the middle and just above the cap, two layers and three layers, where there is height for them. `strut_levels`, for example `[3.0]`, draws the chosen arrangement.

For option F the script tries several waling levels and berm widths. It checks the wall during the first dig over the berm, the slope of the berm, the strut and corner strut forces, the thrust along the waling, the load on the part-built cap, and the upward force on the wall. Settings: `berm_width`, `berm_clear`, `min_core` (smallest width of the first cap, 3 m), `max_rake` (45 degrees) and `hold_fos` (1.5 against uplift). These values and `level_difference` are engineering judgement, not code values.

### Many pile caps on one site: `els_site.py`

From every pile cap outline the ground is cut back at 30 degrees at most. A pile wall is drawn only where that slope would pass the site boundary, and each length gets a wall type from the height it retains.

- **A** retains the full depth next to the pile cap.
- **B** carries the open cut onto borrowed land.
- **C** slopes down inside the site to a shorter wall. The soil in the slope counts in full as surcharge on the wall, which is on the safe side.

`sample_multi.json` shows the input. Each pile cap has its own `formation_level`, and its polygon is the final excavation outline with the working space. `ground_points` are spot levels `[x, y, level]`, strata use `depth` below ground, and `wall_types` sets the greatest retained height and the strut layers of each type. `reference_walls` adds two sheets that compare the result with walls from another drawing. Strata are optional, but without them no wall length is given.

This part writes DXF, PDF and JSON, with a wall schedule on the sheets. It uses one soil profile, draws struts for guidance only, and warns when the 30 degree slope does not meet the target factor of safety; it does not flatten the slope.

### Toe levels, F.E.L. profile and stages: `els_stage.py`

For a site with several excavation levels on one platform level. Each option gets up to six A1 sheets: layout with wall setting-out points, toe levels, strut schedule and crest coordinates; the open cut extent of every floor level, with its area and setting-out points; wall elevations with the F.E.L. profile; sections; the stages with volumes, including backfilling; and the monitoring plan with trigger levels. The script also writes an Excel workbook of the schedules. With `--review comments.json` (the `els_markup.py` format) it adds a marked-up copy of the PDF and puts the comments in a register in the workbook.

The slope angle is worked out for each floor level: 30 degrees at most, flattened in 1 degree steps until the factor of safety meets the target.

- **A** puts a wall on every side where the slope would leave the site, **B** has no wall, **C** uses land marked `agreed` for the open cut and a wall elsewhere.
- `wall_line` fixes a wall alignment by named points, with the wall type of each length. Other walls follow the excavation outline.
- Each length between two points gets its own toe level. A lower floor or slope in front of the wall reduces the passive resistance in proportion to its distance within the passive wedge. This is an approximation.
- A strutted type is dug in two steps: a berm from `berm_level` stays until the cap behind it is cast, then struts at `strut_level` bear on the cap.
- Where a strutted wall turns a corner round the cap, a diagonal strut (DS) on a chamfer of the partial cap replaces the square struts near the corner. An option with struts closer than 0.5 m to each other, or crossing a wall, is not marked feasible.
- Option D (as A, with wall-to-wall struts) is given where strutted walls form three sides round a cap: corner struts (CS) between walls that meet at 60 to 120 degrees and cross struts (XS) between the parallel sides, at `brace_level` above the cap. The shorter side wall is lengthened to match, and the side walls must hold the end wall's load by friction with a factor of 1.5.
- Where a wall ends beside an open cut, extra piles (types W and WS) follow the edge of the cut until the ground is level, plus `end_overlap` (1.2 m).
- The open cut is worked out for each floor level: from its own edge up to the next floor, or to the platform. Each point belongs to one cut only.
- `soil_cases` lists the design soil first, then others to show how far the toe would move.

`sample_stage.json` shows the input.

## Design scenarios: GEO Publication No. 1/2023

`els_scenario.py` lists the scenarios of the publication for each option, on the last sheet of the option, in the workbook and in the results file. Each row gives the clause, the case checked, the factor needed and found, and a status: Met, NOT MET, To do, Info or n/a.

| Ref | Scenario | Clause | What is done |
|---|---|---|---|
| G1 to G4 | Groundwater: ULS, high SLS, low SLS, triggers | 6.5, 9.2.2.7 | Highest observed level plus the rise, or a third of the excavated depth above formation if the water is below it |
| U1, U1a | Overall stability below the toe, and of the cut | 6.2.1, 7.2 | Simplified Bishop circles, target by consequence category |
| U2a to U2c | Overturning or toe instability, and the first dig over a berm | 7.3, 4.4.2 | FoS 1.5 on passive resistance, 20% extra depth for a cantilever |
| U3 | Toe stability, short term in clay | 2.2.1, 6.4.1 | FoS 2.0 on `su` layers, 1.5 kept on drained layers (our reading of Table 6.1 for mixed ground) |
| U4 | Toe stability with 1 m more water | 6.5.1 | Sensitivity only |
| U5 | Base heave | 7.4 | Bjerrum and Eide for H/B above 1, Terzaghi otherwise |
| U6, U7 | Piping and uplift | 7.5 | Fig 7.10 and Fig 7.11, FoS 1.5. Uplift uses the water pressure before dewatering |
| U8 to U10 | Wall, struts, walings, tie-back vertical load | 7.6, 7.3.5, 4.4.1 | Single support +25%; more strut layers take the larger of staged loads and apparent pressure (Fig 7.20) |
| S1 to S5 | Deflection, settlement, drawdown, wall installation, support removal | 8 | Usual settlement range only; the rest is marked To do |

A scenario that is not met sets the option to "Needs further design". A layer is treated as low permeability if it has `su` or `"impermeable": true`. `"pressure_relief": true` in `parameters` records that relief wells are planned below such a layer.
`els_stage.py` also takes `groundwater_high` and `groundwater_low`, the observed levels. `els_site.py` prints the lowest factors for each wall type instead of the full table.

## Limits

Preliminary sizing only, by the Global Factor Method: limit equilibrium for walls and simplified Bishop circles for cuts.

- One ground profile for the whole site and one rectangular strut layout. Ground levels differ by side only through `ground_points`, and the soil layers stay level.
- Concrete walls assume C35, 500 MPa bars, 75 mm cover and half of the uncracked stiffness. Their shear, crack width and joints are not checked.
- Option F treats the berm as a raised formation level for the passive pressure. The part-built cap and its piles are not designed.
- Clay with `su` gets short-term wall checks, but no short-term check of open cuts.
- No strut-removal stage forces, wall deflection, drawdown settlement or tie-back group effect.
- Submission needs a staged analysis in a program accepted by the Building Authority. The RSE and RGE check and sign.

Sources: PNAP APP-57 (July 2026), APP-137 (November 2024), APP-22, ADV-33 Appendix B2, GEO Publication No. 1/2023.
Confirm the slope factors of safety against Table 5.1 of the Geotechnical Manual for Slopes, which was not read directly.
