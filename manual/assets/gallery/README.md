# README diagrams

## Workflow, copies, portal and architecture

Run `python3 scripts/build-guide-plates.py` from the repository root to generate the editable `guide-*.svg` files. Render each SVG at its intrinsic size with Pretendard available and a device scale factor of 2. Export as a PNG of the same name. Check both languages in light and dark themes for text overlap and clipping. The README selects the theme. The installed manuals use the light copy and portal PNGs only.

## Earlier gallery

These figures refine the editable originals at `../readme-*.ko.svg`. Keep their roles, labels and connections when updating them. The generated Korean files are `SCENE-light.svg` / `SCENE-dark.svg`; English files add `-en` before the theme. READMEs use `picture` to select the theme and embed the 2× PNG exports. The editable SVGs remain alongside them.

Run `python3 scripts/build-readme-gallery.py` from the repository root. The optional `--output` chooses another output directory. The Node compatibility entry accepts the same output-directory positional argument. The builder uses the approved outlined Colvia symbol and wordmark, keeps original node positions, centers labels, and makes arrow size independent of line width.

Each SVG embeds the regular and bold font subsets in `fonts/`. No installed font or remote font request is needed when the viewer allows embedded fonts. Because image hosts may restrict font data, the public README uses the PNG exports to preserve the rendered type. The default subsets cover the existing labels. The split scene uses an expanded subset; the parallel scene has a separate subset for the grouped review labels. Switch, drift and the Git credential check use separate subsets. The project status, review workflow and local records diagrams share a subset. Editing text in the original SVGs or the translation map may require extending the subsets before regeneration. Use `--text-file PATH` to export the required characters. Subset the pinned Pretendard1.3.9 Regular/Bold fonts with fonttools4.53.1 and brotli1.1.0, preserving legal notices and renaming all modified font identity records to `SkinSans-Subset` in accordance with the reserved-name condition. Check full character coverage and update `fonts/PROVENANCE.json` before rendering. See [font license](fonts/LICENSE.txt) and [source and hashes](fonts/PROVENANCE.json).

The source originals remain editable text. The generated SVGs also retain text elements and embed the subset for portable viewing. Font licenses apply to the embedded fonts; diagram source and shapes follow the repository license. The manifest records original and generated hashes; it is not a user acceptance record.

After SVG generation, render each file in Chromium at exactly twice its viewBox dimensions, verify text bounds and appearance, and save the matching PNG beside it. For each updated scene, record the SVG and PNG SHA-256, PNG dimensions, Chromium version, and embedded font hashes under `renders`. Keep the original PNG bytes for scenes whose SVGs are byte-identical. Earlier exports may have no render receipt. The rendering environment is a source build tool, not an end-user dependency.
