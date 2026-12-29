# ELS option generator (Hong Kong)

Reads one site description and draws at least three excavation and lateral support (ELS) options for review.

| Option | When it applies |
|---|---|
| A. Pile wall next to the pile cap | The open cut would leave the site boundary. Always drawn, as the no-borrowing scheme. |
| B. Open cut, 30 degrees at most | Uses adjoining land if it can be borrowed. Flattened below 30 degrees until the slope factor of safety is met. |
| C. Hybrid | Upper cut inside the site with a shorter wall below. Becomes a tied-back wall if there is no room for a cut. |
| D. Tied-back wall | Extra option with `"include_tieback": true`. |

## Run

```
pip install ezdxf shapely numpy pymupdf openpyxl
python3 els.py sample_site.json out          # add --dwg if ODAFileConverter or LibreDWG dxf2dwg is installed
python3 els_site.py sample_multi.json out2     # a site with many pile caps
python3 els_markup.py any.pdf comments.json marked.pdf
python3 test_els.py
```

Output: one DXF per option on A1 sheets, `ELS_drawings.pdf`, `ELS_review_markup.pdf` (comments as PDF annotations),
`ELS_schedules.xlsx` and `results.json`. DWG files are in AutoCAD 2000 format.

## Input

`sample_site.json` is a complete, fictitious example. Coordinates are in metres, levels in mPD, strata are listed top down.

- Required: `site_boundary`, `pile_caps`, `ground_level`, `formation_level`, `groundwater_high`, `strata` (`name`, `top`, `gamma`, `phi`; optional `c`, `su`, `N`, `Ka`, `Kp`, `max_slope`, `obstructions`).
- Optional: `cap_thickness`, `surcharge`, `rockhead_level`, `groundwater_low`, `boreholes`, `neighbours`, `utilities`, `adjoining_land` (`tenure`: road, government or private; `borrow`: agreed, possible, unknown or no), and `parameters` to change any value in `DEFAULTS` in `els_calc.py`.

Names that are not recognised stop the run.

### Many pile caps on one site: `els_site.py`

From every pile cap outline the ground is cut back at 30 degrees at most. A pile wall is drawn only where that slope would pass the site boundary, and each length gets a wall type from the height it retains.

- **A** retains the full depth next to the pile cap.
- **B** carries the open cut onto borrowed land.
- **C** slopes down inside the site to a shorter wall. The soil in the slope counts in full as surcharge on the wall, which is on the safe side.

`sample_multi.json` shows the input. Each pile cap has its own `formation_level`, and its polygon is the final excavation outline with the working space. `ground_points` are spot levels `[x, y, level]`, strata use `depth` below ground, and `wall_types` sets the greatest retained height and the strut layers of each type. `reference_walls` adds two sheets that compare the result with walls from another drawing. Strata are optional, but without them no wall length is given.

This part writes DXF, PDF and JSON, with a wall schedule on the sheets. It uses one soil profile, draws struts for guidance only, and warns when the 30 degree slope does not meet the target factor of safety; it does not flatten the slope.

## Limits

Preliminary sizing only, by the Global Factor Method: limit equilibrium for walls and simplified Bishop circles for cuts.

- One ground level and one ground profile for the whole site, and one rectangular strut layout.
- Drained strengths. Clay with `su` gets a base heave check, but no short-term wall or slope check.
- No strut-removal stage forces, wall deflection, drawdown settlement or tie-back group effect.
- Submission needs a staged analysis in a program accepted by the Building Authority. The RSE and RGE check and sign.

Sources: PNAP APP-57 (July 2026), APP-137 (November 2024), APP-22, ADV-33 Appendix B2, GEO Publication No. 1/2023.
Confirm the slope factors of safety against Table 5.1 of the Geotechnical Manual for Slopes, which was not read directly.
