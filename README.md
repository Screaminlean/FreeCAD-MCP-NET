# FreeCAD-MCP-NET

[![Build](https://github.com/Screaminlean/FreeCAD-MCP-NET/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/Screaminlean/FreeCAD-MCP-NET/actions/workflows/build.yml)
[![Latest release](https://img.shields.io/github/v/release/Screaminlean/FreeCAD-MCP-NET)](https://github.com/Screaminlean/FreeCAD-MCP-NET/releases/latest)
[![License: MPL 2.0](https://img.shields.io/badge/license-MPL%202.0-brightgreen)](LICENSE)
![.NET 11](https://img.shields.io/badge/.NET-11-512BD4)
![Platforms: Windows, Linux](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux-0078D6)
![FreeCAD 1.1+](https://img.shields.io/badge/FreeCAD-1.1%2B-CB333B)

A C#/.NET MCP server for controlling FreeCAD: create, inspect and change parts, build fully defined sketches and named features, change their sizes by name, put saved parts together in assemblies, and read PDF and DXF drawings and export DXF and STEP. It is the FreeCAD counterpart of [Solidworks-MCP-NET](https://github.com/Screaminlean/Solidworks-MCP-NET), with the same tool names, the same workflow and the same naming of features.

It has two halves:

- **The server** (`FreeCAD-MCP-NET/`), which your MCP client starts. It speaks MCP over standard input/output and is not tied to Claude: any MCP client that supports stdio servers can use it.
- **The add-on** (`addon/FreeCAD-MCP-NET/`), which runs inside FreeCAD and does the modelling. The server sends it one JSON request per tool call over HTTP on `127.0.0.1` only.

**Tested against FreeCAD 26.3.0 on Windows 11 and on Ubuntu 24.04** (under WSL2, with the official AppImage): the add-on's own test builds a part through every one of its operations, and the server's test drives a sandbox FreeCAD over MCP through the whole workflow below. See [Automated tests](#automated-tests).

**Watch it work:** Claude builds a spring plunger in FreeCAD, from the first sketch to the finished assembly.

[![Claude Builds a Spring Plunger in FreeCAD, Sketch to Assembly (video on YouTube)](https://img.youtube.com/vi/CaanS_RwTGQ/hqdefault.jpg)](https://www.youtube.com/watch?v=CaanS_RwTGQ)

## A note from the author

**Why releases come in bursts.** I work on this project in batches, when I have a block of time I can give it. During those stretches releases come quickly, sometimes several in a few days. At other times I may have no time for it at all, and nothing will happen for a while. That doesn't mean the project is abandoned. Issues and pull requests are welcome at any time, and I'll get to them when I'm next working on it.

**Why accessibility matters here.** CAD is usually driven by a mouse, a keyboard and a lot of small, precise clicks. For people with limited mobility or dexterity, repetitive strain injuries, low vision, or other disabilities, that can make FreeCAD hard or impossible to use, even when they know exactly what they want to design. Letting an assistant drive FreeCAD through MCP lets you describe a part in plain words, by typing, dictating or with a screen reader, and have it built, checked and changed for you. The replies report sizes, volumes and errors as text, and every feature gets a meaningful name in the model tree, so you can check the result without relying on the picture. If you use this server with assistive technology and something gets in your way, please open an issue: making it work well for you matters to me.

## Requirements

- FreeCAD 1.1 or newer (tested on 26.3.0), on one of:

  | Platform | Status |
  | --- | --- |
  | Windows 10/11 (x64) | Tested |
  | Linux (x64) | Tested on Ubuntu 24.04 with the FreeCAD AppImage |
  | macOS (Intel and Apple Silicon) | **Requires testing**: the server builds for macOS and the add-on is plain Python, but neither has been run on a Mac yet |

- Nothing else to run a release: the server is self-contained and needs no .NET install. To build it yourself, the .NET SDK 11 (`net11.0`)
- NuGet dependencies: `ModelContextProtocol` 2.4.1, `Microsoft.Extensions.Hosting` 11.0.0, `PdfPig` 0.1.16 and `PDFtoImage` 5.4.0
- The add-on uses only FreeCAD's own Python and modules: nothing to install with pip
- For sheet metal only: the [SheetMetal workbench](https://github.com/shaise/FreeCAD_SheetMetal), installed from FreeCAD's Addon Manager (tested with 0.8.32). The other tools work without it

## Install

Two pieces: the add-on, inside FreeCAD, and the server, which your MCP client starts. Install both from the same release; `get_freecad_info` warns if their versions differ.

### 1. The add-on in FreeCAD

With FreeCAD's **Addon Manager** (Tools > Addon manager), until the add-on is in FreeCAD's own list:

1. Close the Addon Manager if it is open, then go to **Edit > Preferences** and pick **Addon Manager** in the list on the left. (The gear in the Addon Manager window only opens folders; the setting is not there.)
2. Under **Custom repositories**, click the **+** button, enter `https://github.com/Screaminlean/FreeCAD-MCP-NET` as the URL and `main` as the branch, and click **OK** to close Preferences.
3. Open the Addon Manager again (Tools > Addon manager), find **FreeCAD-MCP-NET**, click **Install**, and restart FreeCAD. Updates then come through the Addon Manager too.

Or by hand: download `FreeCAD-MCP-NET-addon-<version>.zip` from the [latest release](https://github.com/Screaminlean/FreeCAD-MCP-NET/releases/latest) and unzip it into FreeCAD's `Mod` folder (create `Mod` if it is not there yet), so that you have `Mod/FreeCAD-MCP-NET/package.xml`:

- Windows: `%APPDATA%\FreeCAD\v26-3\Mod\`
- Linux: `~/.local/share/FreeCAD/v26-3/Mod/`
- macOS: `~/Library/Application Support/FreeCAD/v26-3/Mod/` (untested)

To update by hand, delete the old `Mod/FreeCAD-MCP-NET` folder before unzipping the new one, so no files from the old version stay behind. In FreeCAD's Python console, `App.getUserAppDataDir()` shows the folder that holds `Mod`. A clone of this repository works the same way: FreeCAD finds the add-on through the `package.xml` at its top.

Then:

1. Restart FreeCAD and switch to the **MCP (.NET)** workbench: pick it from the workbench drop-down in the toolbar, or from **View > Workbench**. It adds an **MCP** menu; it has no toolbar buttons of its own.
2. Choose **MCP > Start MCP server**. The report view shows `FreeCAD-MCP-NET <version> listening on 127.0.0.1:9890 (token required).` Every start also shows a warning there: a connected agent can change, save and export documents and read and write files with your permissions, so connect only agents you trust and keep their tool approval prompts on.
   Tick **MCP > Start server with FreeCAD** to have it start every time.

### 2. The server in your MCP client

**Claude Desktop (Windows):** download `freecad-mcp-net-<version>.mcpb` from the [latest release](https://github.com/Screaminlean/FreeCAD-MCP-NET/releases/latest) and double-click it, or drag it onto Claude Desktop's Settings > Extensions page. It holds the server, so there is nothing else to install. Its one setting is the add-on's port, which stays 9890 unless you changed it.

**Claude Code, or any other MCP client:** download `FreeCAD-MCP-NET-win-x64-<version>.zip` (Windows) or `FreeCAD-MCP-NET-linux-x64-<version>.tar.gz` (Linux), unpack it anywhere, keeping the files together, and register the server:

```powershell
claude mcp add freecad -- C:\path\to\FreeCAD-MCP-NET\FreeCAD-MCP-NET.exe
```

On Linux the server is `FreeCAD-MCP-NET` in the unpacked folder. For another client, give it the server's path as a stdio server; Claude Desktop's own `claude_desktop_config.json` takes `{"mcpServers": {"freecad": {"command": "C:\\path\\to\\FreeCAD-MCP-NET.exe"}}}`.

**The skill (optional, Claude):** `freecad-mcp-net-plugin-<version>.zip` is a Claude plugin with the modelling skill: the same guidance the server gives as its `modeling_strategy` prompt, for clients that use skills. It has no server of its own, so it never registers a second one.

### Settings

Settings are FreeCAD parameters under `Mod/FreeCAD-MCP-NET` (Tools > Edit parameters): `Port` (default 9890), `Token` and `AutoStart`.

The first time the server starts, the add-on makes a random token and keeps it in `Token`. Every request must carry it. The add-on writes it to a file that only you can read, `FreeCAD-MCP-NET/token-9890` in your settings folder (`%APPDATA%` on Windows, `~/.config` on Linux), and the MCP server reads it from there, so there is nothing to copy. To use a token of your own, set `Token` and restart the add-on's server.

The server's options: `--port PORT` (or `FREECAD_MCP_NET_PORT`) if you changed the add-on's port, and `--token TOKEN` (or `FREECAD_MCP_NET_TOKEN`) to give the token yourself instead of the server reading the add-on's token file, for example when FreeCAD runs under another account.

## Build from source

```powershell
dotnet publish FreeCAD-MCP-NET/FreeCAD-MCP-NET.csproj -c Release -o publish/server
python build_packages.py publish/server
```

The first line builds the server for the machine you run it on (add `-r win-x64`, `-r linux-x64` or `-r osx-arm64` for another); keep the two PDF libraries (`pdfium` and `libSkiaSharp`) next to it. The second writes the release packages into `publish/packages`: the add-on zip, the server on its own, the Claude Desktop extension (from a Windows build) and the plugin. It reads the extension's tool list from the server itself, so the list cannot fall behind the tools. Any Python 3.10 or newer runs it, FreeCAD's own included.

Each push builds the same packages for Windows and Linux on GitHub: download them from the run's artifacts on the Actions tab.

**Versions and releases.** The version is set in one place, `<version>` in `package.xml` at the repository's top: the add-on reads it when FreeCAD loads it, the server's build reads it into the exe and its packages, and FreeCAD's Addon Manager reads it from the repository. To release, change it there, commit and push, then tag and push the tag (`git tag v1.2.0`, `git push origin v1.2.0`). `.github/workflows/release.yml` checks that the tag matches `package.xml`, builds and checks the Windows and Linux servers, and publishes a GitHub release with every package attached.

Use the published exe rather than `dotnet run`, which can print build output onto the MCP channel.

## Roadmap

Ticked items are implemented and tested; the rest are planned, roughly in the order they will come. Most follow what [Solidworks-MCP-NET](https://github.com/Screaminlean/Solidworks-MCP-NET) already does.

### FreeCAD and documents

- [x] Check the connection and report FreeCAD's and the add-on's versions (`get_freecad_info`).
- [x] Create parts; open, save (and save as), and close documents; list open documents and choose the active one (`create_new_part`, `open_document`, `save_document`, `close_document`, `list_open_documents`, `set_active_document`).
- [x] Units other than millimetres: mm, cm, m, inch or ft for the session, or for one call (`set_units`, and a `unit` on every tool that takes or reports a length).
- [x] Get document details: file, whether it is saved, dates, each body's material, volume and mass, and counts of sketches, features, reference planes, undo steps and checkpoints (`get_document_info`).

### Sketches and constraints

- [x] Create sketches on the base planes or on a flat face picked by a point, with the sketch's orientation in the reply (`create_sketch`, `create_sketch_on_face`).
- [x] Draw points, lines, centerlines, circles, rectangles and arcs in one call, dimensioned and constrained so they come out fully defined, with shapes that meet joined automatically (`draw_shapes`).
- [x] Check how well defined every sketch is (`check_sketches`).
- [x] More shapes: regular polygons, slots (horizontal, vertical or at an angle), rounded rectangles (one radius, or one per corner) and splines through 3-200 points, each fully defined like the rest (`draw_shapes`).
- [x] Edit an existing sketch, and list and change its dimensions: see a sketch's shapes, numbered, and take some out; list every dimension with what it measures in words; change several at once, checked first, with the part rebuilt once. A change the sketch cannot solve, that makes outlines cross, or that puts a feature into error is undone (`edit_sketch`, `list_dimensions`, `set_dimensions`).
- [x] Reference planes, attached to what they are built from: offset, angled about an edge, midway between two planes or faces, through three corners, normal to an edge at a corner, or parallel through a corner. Sketch on them by name, and mirror across them (`create_plane`).
- [x] 3D sketches and helixes, for sweeps along bent paths, springs and coils: polylines (corners filleted or sharp, open or closed), lines and splines in model coordinates, a spline that follows on from the path smoothly, and a helix around a sketch's circle from two of pitch, turns and height, left- or right-handed, tapered, reversed or turned to start where you say. The helix follows its circle's diameter when it changes (`create_3d_sketch`, `draw_3d_shapes`, `helix`).

### Features and model inspection

- [x] Extrude and cut sketches, to a depth, both ways or through all (`extrude_sketch`, `cut_extrude`).
- [x] Fillet and chamfer edges picked by points from `get_geometry` (`fillet_edges`, `chamfer_edges`).
- [x] Meaningful names: an optional `name` on every feature and sketch, a descriptive default from the feature's values (`Pad 10mm`, `Pocket Through All`, `Revolve 360°`, `Fillet R2mm`), and a named feature's sketch named after it (`Vent` → `Vent Sketch`). Rename later with `rename_feature`.
- [x] A failed call leaves the part as it was: every change runs in one undo transaction, rolled back if it fails or puts a feature in error. `undo` takes back the last change.
- [x] Inspect the part: faces and edges with a point on each (filtered by type or by nearness to a point on a large part), volume, area, size, validity and sketch definition, a picture of the 3D view, and the feature list (`get_geometry`, `get_model_summary`, `get_view`, `list_features`).
- [x] Revolve a sketch around its centerline, the sketch's own axes or the part's, adding or cutting material, a full turn or part of one, one way or both (`revolve_sketch`).
- [x] Linear patterns in a line or a grid, circular patterns around an axis, edge or bore, and mirrors across a plane or flat face, of pads, pockets, holes and revolves. Copies that change nothing are an error; copies partly off the part are reported (`linear_pattern`, `circular_pattern`, `mirror_features`).
- [x] Sweeps of a profile sketch, or a round profile drawn for you, along a path of lines and arcs, and lofts through two or more profiles (smooth or ruled, open or closed), adding or cutting material, along a sketch, a 3D sketch or a helix, sharp corners mitred. A sweep or loft that misses the part, or that FreeCAD cannot join to it, is refused (`sweep`, `loft`). FreeCAD has no equivalent of SolidWorks' twist, guide curves or both-ways sweep.
- [x] Standard holes at points on a flat face: drilled, clearance (close, normal or loose fit), counterbored, countersunk and tapped, ISO metric (coarse or fine pitch) or ANSI Inch, blind or through all, each set in one feature with a fully defined placement sketch (`hole_wizard`).
- [x] Edit existing features: an extrude's or cut's end condition, depth and direction, a fillet's or chamfer's edges and size, and read any feature's settings (`edit_extrude`, `edit_fillet_edges`, `get_feature_parameters`). A feature that still has its default name is renamed to match (`Pad 10mm` → `Pad 25mm`); a name you gave it is kept.
- [x] Suppress and unsuppress features, also suppressing what is built on their geometry so nothing is left in error (`suppress_features`).
- [x] Checkpoints: mark the part and roll back to the mark, exactly, through FreeCAD's undo history. A checkpoint that has been undone past or has dropped off the history (20 steps unless raised in FreeCAD's preferences) is refused before anything changes (`create_checkpoint`, `list_checkpoints`, `rollback_to_checkpoint`, `delete_checkpoint`).
- [x] Materials from FreeCAD's library (those with a density), searched by name or class and set on the part's bodies, with each body's material and mass in the summary (`list_materials`, `set_material`, `get_model_summary`).
- [x] Colours: a part's bodies, saved in its file and shown in every assembly that uses it, kept by features added later, or an assembly's own components, with transparency; materials keep them (`set_appearance`, `get_model_summary`).
- [x] Read what the user has selected in FreeCAD's window: a part's faces, edges and corners with their `get_geometry` ids and points and the features and sketches that made them, an assembly component's faces and edges by their `get_component_faces` numbers, and in a sketch being edited its dimensions by name and its shapes by number, so a change can be asked for by pointing at it (`get_selection`).
- [x] Show and hide bodies, features, sketches and datum planes of a part, or components and mate markers of an assembly; a datum plane hides once a feature is built on it, and mate markers start hidden (`set_visibility`, `list_features`).
- [ ] Equations: drive dimensions from named parameters and formulas (FreeCAD expressions and a parameter spreadsheet), listed and changed by name.
- [x] Shell: hollow a part to a wall thickness, inward or outward, leaving open the faces named by a point on each, or as a closed hollow body (`shell`).
- [x] Modelled threads on shafts and in holes, ISO metric and Unified inch, right- or left-hand (`thread`).
- [ ] Rib and text: add ribs, and put raised or cut text on a face (ShapeString).
- [ ] Several bodies: combine bodies (add, subtract, intersect) and split a body by a plane or face.

### Assemblies and sheet metal

- [x] Assemblies, in FreeCAD's own Assembly workbench: insert saved parts and saved assemblies (rigid subassemblies), move and fix them, list their faces and edges, mate them by faces, edges (straight or circular) or a component's origin planes and axes (coincident, concentric, tangent, distance, parallel, perpendicular, angle), change a mate's distance or angle, and check the whole assembly: how each part is placed, with the motions it still has, whether every mate holds, interferences, volume and mass (`create_new_assembly`, `insert_component`, `move_component`, `list_components`, `get_component_faces`, `add_mate`, `edit_mate`, `remove_from_assembly`, `check_assembly`).
- [x] Sheet metal, with the SheetMetal workbench: base flanges from closed or open profiles, edge flanges, hems (closed, open, teardrop, rolled), tabs, sketched bends, flat patterns with the bend count and flat size, and the part's thickness, bend radius and K-factor changed later (`sheet_metal_base_flange`, `sheet_metal_edge_flange`, `sheet_metal_hem`, `sheet_metal_tab`, `sheet_metal_sketched_bend`, `sheet_metal_flat_pattern`, `sheet_metal_settings`).
- [ ] Motion checks: move a part through the travel its mates leave it, and report collisions and the swept range.
- [ ] Flexible subassemblies (parts that still move inside), and mates to vertices and to reference planes made with `create_plane`.

### Drawing import and export

- [x] Read PDF drawings: each page's text and a rendered image, with no external renderer (`read_pdf`).
- [x] Export the part as STEP, STL, IGES or BREP, read back to check it (`export_model`).
- [x] Read DXF files and turn their outlines into fully defined sketches: size, units, layers and contours first, then every outline in one undoable call, rectangles as rectangles, polyline bulges as arcs, units converted, layers to pick (`read_dxf`, `dxf_to_sketch`).
- [x] Export faces and sketches as DXF, in millimetres, read back to check: the largest flat face, the face at a point, or a sketch (`export_dxf`).
- [ ] 3D-print checks: report thin walls, overhangs and other problems for printing, and compare the part with an STL to show where they differ.
- [x] Export a sheet metal part's flat pattern as DXF, its outline and bend lines on their own layers (`export_flat_pattern`).
- [ ] Create FreeCAD TechDraw drawings from a part.

### MCP guidance, packaging and project

- [x] The `modeling_strategy` prompt and server instructions.
- [x] Package a self-contained Windows executable as a Claude Desktop extension (`.mcpb`) and a skill plugin, with the skill doubling as the `modeling_strategy` prompt, and the server on its own for Windows and Linux (`build_packages.py`).
- [x] Install the add-on from FreeCAD's Addon Manager, as a custom repository (`package.xml` at the repository's top), or from the release's add-on zip.
- [ ] List the add-on in FreeCAD's own Addon Manager catalog.
- [x] A build workflow on GitHub: builds and checks the server and the add-on on Windows and Linux on every push.
- [x] A release workflow, with the version set in one place: `package.xml`, read by the add-on, the server's build and the packages; a tag that does not match it is refused, and `get_freecad_info` warns when the add-on and server versions differ.
- [x] Windows and Linux: built on every push, and tested end to end against FreeCAD 26.3 on both.
- [ ] macOS: builds, but requires testing on a Mac (and signing, so macOS lets a downloaded server run).

## Tools (74)

| Tool | What it does |
| --- | --- |
| `get_freecad_info` | Connection check: FreeCAD and add-on versions, open documents, FreeCAD's memory use (with a warning when it is high) |
| `create_new_part` | New part document (`name`) |
| `open_document` / `save_document` / `close_document` | Open a `.FCStd`; save in place or to `path` (`overwrite` to replace another file); close (`save`) |
| `list_open_documents` / `set_active_document` | Open documents, and which one tools work on |
| `get_document_info` | File, saved and modified, dates, bodies with material, volume and mass, counts, and the session's unit |
| `set_units` | Length unit for the session: `mm`, `cm`, `m`, `inch` or `ft`; any tool's own `unit` overrides it |
| `create_sketch` | Sketch on `XY` (Top), `XZ` (Front), `YZ` (Right) or a reference plane by name (`name?`) |
| `create_plane` | Reference plane by `method`: `offset`, `angle`, `mid`, `three_points`, `normal_to_edge`, `parallel_through_point`, from `reference`, `edge`, `points`, `second` (`flip`, `name?`) |
| `create_sketch_on_face` | Sketch on the flat face at `point` (`name?`) |
| `draw_shapes` | Points, lines, centerlines, circles, rectangles, arcs, polygons, slots, rounded rectangles and splines, fully defined (`sketch?`, `constrain`) |
| `check_sketches` | Definition of every sketch |
| `edit_sketch` | A sketch's shapes (numbered), dimensions, attachment and users; `remove` shapes by number |
| `list_dimensions` | Every dimension, or a `feature`'s and its sketches': name, kind, value, what it measures |
| `set_dimensions` | Change dimensions by name: `changes` of `{name, value}`, rebuilt once |
| `extrude_sketch` | Pad: `depth`, `both_directions`, `reverse` (`sketch?`, `name?`) |
| `cut_extrude` | Pocket: `depth` or `through_all`, `both_directions`, `reverse` (`sketch?`, `name?`) |
| `sweep` | Sweep `profile`, or a round profile of `circle_diameter`, along `path`: a sketch, 3D sketch or helix (`cut`, `name?`) |
| `create_3d_sketch` | New, empty 3D sketch in the body (`name?`) |
| `draw_3d_shapes` | Polylines (`fillet_radius`, `closed`), lines and splines through `[x, y, z]` points into a 3D sketch (`sketch?`) |
| `helix` | Helix on a sketch's circle from two of `pitch`, `revolutions`, `height` (`clockwise`, `reverse`, `start_angle`, `taper_angle`, `taper_outward`, `name?`) |
| `loft` | Loft through `profiles` in order (`cut`, `closed`, `ruled`, `name?`) |
| `revolve_sketch` | Revolve or revolved cut (`cut`): `angle`, `axis` (centerline, `H`, `V`, `X`, `Y`, `Z`), `reverse`, `both_directions` (`sketch?`, `name?`) |
| `hole_wizard` | `positions` on one flat face, `type` (hole, clearance, counterbore, countersink, tapped), `size` (`M6`, `M6x0.75`, `1/4`, `6.5`), `depth` or `through_all`, `standard`, `fit`, size overrides (`name?`) |
| `linear_pattern` | Copy `features` along `direction` (`count`, `spacing`, `reverse`), and along `direction2` for a grid (`name?`) |
| `circular_pattern` | Copy `features` around `axis`: `count` over `angle` (default 360), `reverse` (`name?`) |
| `mirror_features` | Mirror `features` across `plane`: `Top`, `Front`, `Right`, a reference plane or `face:x,y,z` (`name?`) |
| `list_materials` | Materials with a density: name, class, density, library (`filter`, `limit`, `library`) |
| `set_material` | Set a material on every body, or on `body`; replies with the mass |
| `set_appearance` | Colour (`color`: hex or a name) and `transparency` of every body or `body` of a part, saved with it; or of an assembly's `components` (all by default), there only |
| `set_visibility` | Show (`visible: true`) or hide `names` (a part's bodies, features, sketches, planes; an assembly's components or mates), every `datum_planes` of a part, or every `mates` marker of an assembly |
| `fillet_edges` / `chamfer_edges` | `edges` as points, `radius` / `distance` (`name?`) |
| `shell` | Hollow to a wall `thickness`, leaving open `faces` (points), or a closed hollow body without them; `outward` (`name?`) |
| `thread` | A modelled thread on a shaft or in a hole: `face` (point), `size` (`M8`, `M8x1`, `1/4-20`), `length?`, `left_handed` (`name?`) |
| `list_features` / `rename_feature` / `undo` | Feature tree (with suppressed and shown state); rename; undo the last change |
| `create_checkpoint` / `list_checkpoints` | Mark the document under `name`; list marks with the steps since each and whether they can be reached |
| `rollback_to_checkpoint` / `delete_checkpoint` | Undo back to a mark (`name`); forget a mark |
| `get_feature_parameters` | A feature's settings: end condition, depth, reverse, face; radius / distance and edges; a hole's size and positions; a pattern's seeds, counts, spacing and references |
| `edit_extrude` | `end_condition` (`blind`, `mid_plane`, `through_all`, `up_to_next`, `up_to_surface`), `depth`, `up_to_face`, `reverse` |
| `edit_fillet_edges` | `add` / `remove` edges by point, `radius` / `distance` |
| `suppress_features` | Suppress or unsuppress by name (`suppress`) |
| `get_geometry` | Faces and edges with a point on each, filtered by type or nearness to a point (100 of each by default) |
| `get_selection` | What is selected in FreeCAD's window: faces, edges and corners (with `get_geometry` id, point and `built_by` features and sketches), assembly faces and edges (component and number), a sketch's dimensions and shapes while it is edited, whole objects |
| `get_model_summary` | Volume, area, size, validity, material and mass, and sketch definition |
| `get_view` | PNG of the 3D view: `iso`, `front`, `top`, `right`, `back`, `left`, `bottom` |
| `export_model` | STEP, STL, IGES or BREP, read back (`overwrite`) |
| `read_pdf` | Text and page images of a PDF drawing |
| `read_dxf` | A DXF's size, units, layers, contours and entities (`max_entities`); needs no FreeCAD |
| `dxf_to_sketch` | Draw a DXF's outlines into a sketch, fully defined (`sketch?`, `origin`, `layers`) |
| `export_dxf` | The largest flat face, the face at `point`, or a `sketch`, to a DXF in mm, read back (`overwrite`) |
| `create_new_assembly` | New assembly (`name`), saved to `path` so parts can be linked in |
| `insert_component` | A saved part, or a saved assembly as a rigid subassembly, at `x`, `y`, `z`, turned `rotate_x`, `rotate_y`, `rotate_z` (`fixed_in_place`) |
| `move_component` | Move, turn, fix or free a component; mates win |
| `list_components` | Components: part, file, fixed, definition with the motions still free, pose |
| `get_component_faces` | A component's faces, numbered, with a point, normal, or axis and radius (`face_type`); its edges with `edges` (`edge_type`) |
| `add_mate` | `type` between a face of each component (`first`, `second`: `face`, `point`, `edge`, `edge_point`, origin `plane` XY/XZ/YZ or origin `axis` X/Y/Z), `distance`, `angle`, `flip`, `alignment`, `lock_rotation` |
| `edit_mate` | A distance or angle mate's new value |
| `remove_from_assembly` | Components (with their mates) and mates, by name |
| `check_assembly` | Solver, definitions, mates holding, interferences, volume, mass, size (`interference`) |
| `sheet_metal_base_flange` | Start sheet metal from a sketch: `thickness`, `bend_radius`, `depth` for an open profile, `k_factor`, `reverse_direction`, `reverse_thickness` |
| `sheet_metal_edge_flange` | A wall on straight `edges`: `length`, `angle`, `bend_radius`, `flip`, `length_measured`, `position` |
| `sheet_metal_hem` | Fold `edges` back: `type` closed, open, teardrop or rolled, with `length`, `gap`, `angle`, `radius`, `position`, `reverse` |
| `sheet_metal_tab` | A flat piece of sheet from a sketch on a face of the sheet |
| `sheet_metal_sketched_bend` | Bend along sketched lines: `fixed_face`, `angle`, `bend_radius`, `flip`, `position` |
| `sheet_metal_flat_pattern` | Show it flat or folded (`flatten`); thickness, radius, K-factor, bends, flat size |
| `sheet_metal_settings` | Change the part's `thickness`, `bend_radius` or `k_factor`; the bends follow |
| `export_flat_pattern` | The flat pattern to DXF (`filepath`, `bend_lines`, `overwrite`) |

Lengths are millimetres unless `set_units` or a tool's own `unit` says otherwise, and angles are always degrees. Replies are `[SUCCESS] message` followed by the details as JSON; a failure is an MCP error (`isError: true`) with FreeCAD's own wording.

## Implementation notes

- **Layout.** The add-on is a namespaced FreeCAD module, `freecad.mcp_net`, in `addon/FreeCAD-MCP-NET/freecad/mcp_net/`. FreeCAD finds it through the `<subdirectory>` in `package.xml`, imports the package at every start, with or without its window, and runs `init_gui.py` when it has one. The package itself loads nothing, so FreeCAD starts as fast as without it: the modelling code (`operations.py`) loads when the server starts.
- **One request, one undo step.** The add-on runs every change on FreeCAD's GUI thread inside a document transaction. It recomputes afterwards, and if the call failed or left a feature in error it aborts the transaction, so nothing half-built stays in the model, and `undo` reverts exactly one tool call.
- **Units.** FreeCAD keeps the model in millimetres; only what goes in and comes out changes. The add-on converts a call's lengths and points to millimetres, and its reply's lengths, points, areas and volumes back, so every tool works the same way in any unit; a reply that holds measurements says its `unit`. Angles stay degrees, mass kg and density kg/m³. Feature names follow the unit (`Pad 0.5in`). The session starts in mm each time the server starts.
- **Checkpoints.** Each change's undo step is named after its operation and numbered (`pocket #12`). A checkpoint remembers the newest step when it is made; rolling back undoes every step above it, so the part is exactly as it was, and refuses if that step has been undone or has dropped off FreeCAD's undo history. FreeCAD keeps 20 steps unless *Maximum Undo/Redo steps* is raised under Preferences > General > Document. Checkpoints last until the document is closed.
- **Fully defined sketches.** `draw_shapes` dimensions each new point from the sketch origin and makes a point that lands on an existing one coincident instead. Rectangles are four lines held horizontal and vertical with a width and height; circles get a diameter; arcs a sweep angle, or, when both ends are joined to other shapes, one coordinate of their centre (a radius would be degenerate for a half circle). A polygon's corners sit on a construction circle with its sides held equal, sized by the circle's diameter and turned by holding a side level or upright, or by the first side's angle. A slot is two equal half circles tangent to two straight sides, with a radius, the distance between the centres and, when centred on a point already there such as the origin, held symmetric about it. A rounded rectangle's sides are held horizontal and vertical with the corner arcs tangent to them; corners given one shared radius keep one radius dimension and are held equal to it. A spline is dimensioned by the points it passes through and the control points next to its ends, which set the direction it leaves and arrives in; its other control points follow, and it goes with them when it is removed. Points within 0.00001 mm count as the same point, so arc ends computed from angles still join.
- **Suppressing.** FreeCAD's `Suppressed` setting makes a feature pass its input through unchanged. A feature built on its geometry (a fillet on its edges, a sketch on its face) then fails, so `suppress_features` suppresses those too. A sketch cannot be suppressed: while every feature using it is suppressed it counts as inactive, not as an error, even though its face is gone, and it finds the face again when they are unsuppressed.
- **DXF.** `read_dxf` and `dxf_to_sketch` read the file in the server, so they need no FreeCAD. `dxf_to_sketch` sends the whole drawing to `draw_shapes` in one call, so it is one undo step. `export_dxf` writes the file in the add-on, as R12 ASCII DXF in millimetres, without FreeCAD's own DXF exporter, which can show dialogs.
- **Assemblies.** An assembly is FreeCAD's own (the Assembly workbench), so it opens and works in FreeCAD as usual. A component is a link to the body of a saved part, so the assembly must be saved first; closing a part an open assembly uses is refused. Mates are FreeCAD joints: coincident, distance and tangent are Distance joints, concentric is a Cylindrical joint (a Slider with `lock_rotation`), and parallel, perpendicular and angle are the joints of those names. A side can also be an edge (a straight edge works like a cylinder's axis; a circular edge like its plane for coincident and distance, and like its axis for concentric), or a component's origin plane or axis (its body's, or a subassembly's own), for a part with no usable faces such as a swept spring: a plane stands in for a flat face and an axis for a cylinder. A saved assembly inserted into another is a rigid subassembly, FreeCAD's own: it moves as one, its faces and edges are numbered across its parts, and its parts count in the interference check and the mass. FreeCAD's solver quietly drops a joint it finds redundant, and counts one that contradicts the others as redundant too, so after solving every mate is measured on the faces themselves; a mate that does not hold is undone. FreeCAD does not report a component's degrees of freedom, so they are measured: the component is nudged along and about each axis and the assembly solved, and the motions its mates do not take back are reported ("turn about Z"); every placement is put back exactly.
- **Sheet metal.** FreeCAD has no sheet metal of its own, so these tools use the SheetMetal workbench, and say how to install it when it is missing. A sheet metal part is a body that starts with SheetMetal's base wall; its thickness, bend radius and K-factor are kept on that first feature, and every flange, hem and bend made without its own radius follows a change (`sheet_metal_settings`). A tab is a pad of exactly the sheet's thickness into the sheet. The flat pattern is SheetMetal's Unfold, kept beside the body as "Flat Pattern" and refreshed from the folded part whenever it is asked for. K-factors are ANSI's, as in SolidWorks; 0.5 is assumed, and said so, when none is given. The positions match SolidWorks': an edge flange's material_inside, material_outside and bend_outside are SheetMetal's Material Inside, Thickness Outside and Material Outside, and a sketched bend's bend_centerline, material_inside, material_outside and bend_outside are its middle, backward, forward and intersection of planes.
- **Shell and threads.** A shell with open faces is PartDesign Thickness. A closed hollow body, which Thickness cannot make, is a PartDesign Boolean cutting out a Part Offset of the part (outward, a Boolean adds an offset first and cuts out a copy of the part as it was); both are FreeCAD's own objects, so the file opens without the add-on. PartDesign has no thread for shafts, so `thread` is a PartDesign Subtractive Helix: a groove of the basic ISO 68-1 / Unified profile (60° flanks, depth 5/8 H) in a sketch placed on the face's axis, from the end nearest the given point. Shafts are modelled at the major diameter and holes at the tap drill or minor diameter (a `hole_wizard` tapped hole); the thread is refused on a face of the wrong size.
- **3D sketches and helixes.** FreeCAD's sketcher draws in a plane only, so a 3D sketch is FreeCAD's own wires and curves at the document's top level (Draft Wires for polylines, with fillets and closing built in; a B-spline curve for an open spline; a Draft BSpline for a closed one), gathered into the body by a SubShapeBinder that carries the sketch's name. A helix is a Part Helix attached concentric to the sketch's circle, its radius an expression on the circle's diameter dimension, bound into the body the same way. Both reopen in any FreeCAD. A sweep mitres sharp corners: with FreeCAD's default transition, a path with a sharp corner is swept only up to it. FreeCAD's join of a sweep onto a helix-swept spring can fail where they meet at a glancing angle and keep the part as it was; such a sweep is refused rather than reported as made.
- **Picking faces and edges.** Tools take a point on the face or edge (within 0.5 mm), as `get_geometry` reports them, instead of FreeCAD's `Face3`/`Edge7` names, which change when the model changes.
- **Names.** A name is the object's Label in FreeCAD. Lookups match a Label before an internal name, because FreeCAD may give a new sketch the Label `Sketch` while another sketch's internal name is `Sketch`.
- **Memory.** Measured with `tests/addon/memory_soak.py` on FreeCAD 26.3: FreeCAD with a window keeps a little memory from every document it has shown, even after closing it. That is about 0.4 MB for an empty document, and about 1 MB for a modelled one on Windows (0.3 MB on Linux). FreeCAD without a window keeps almost none, so this is FreeCAD's own, not the add-on's, and only restarting FreeCAD gives it back. Threads and handles do not grow. That is about 1 GB per thousand documents, harmless in a normal session; `get_freecad_info` and `get_document_info` report FreeCAD's memory and warn you to save and restart once it is more than half of the computer's.
- **Safety.** The add-on listens on `127.0.0.1` only, refuses requests that carry an `Origin` header (so a web page cannot drive FreeCAD) or a `Host` other than the loopback address, and requires the token it made. It closes a connection that sends nothing for 30 seconds, serves at most 16 at once, and closes a connection after refusing a request. It runs no Python code sent to it: it offers only its fixed operations. `save_document`, `export_model` and `export_dxf` will not replace a different file without `overwrite`, and `open_document` opens only `.FCStd` files.

## Automated tests

Both tests start their own throwaway FreeCAD on port 9891 with a private profile, so your own FreeCAD session and settings are not touched. They need only Python 3.10 or newer; on Windows, FreeCAD's bundled Python runs them:

```powershell
& "C:\Program Files\FreeCAD 26.3\bin\python.exe" tests\addon\start_sandbox.py
& "C:\Program Files\FreeCAD 26.3\bin\python.exe" tests\addon\test_addon.py
& "C:\Program Files\FreeCAD 26.3\bin\python.exe" tests\server\test_server.py publish\server\FreeCAD-MCP-NET.exe
```

On Linux, give the launcher the FreeCAD AppImage (or `freecad` executable):

```bash
python3 tests/addon/start_sandbox.py ~/apps/FreeCAD_26.3-Linux-x86_64.AppImage > sandbox.log 2>&1
python3 tests/addon/test_addon.py
python3 tests/server/test_server.py publish/server/FreeCAD-MCP-NET
```

`tests/addon/test_token.py` checks how the add-on makes and shares its token, without FreeCAD; CI runs it on every push.

To check FreeCAD's memory over a long session, run `tests/addon/memory_soak.py` against the sandbox (300 rounds of two documents by default; `no_view` and `empty` modes narrow down where memory goes).

Send the launcher's output to a file as shown: the sandbox FreeCAD keeps the launcher's output open, so piping it into another command waits until FreeCAD closes. Close the sandbox FreeCAD afterwards (the launcher prints its process id). Under WSL, the sandbox is also closed when the WSL command that started it ends, so run all three in one shell session.

## Contributing, security and privacy

- [CONTRIBUTING.md](CONTRIBUTING.md): building, how the server and add-on fit together, adding a tool, and testing before a pull request.
- [SECURITY.md](SECURITY.md): what a connected MCP client can do, how the add-on limits who can reach it, and how to report a vulnerability privately.
- [PRIVACY.md](PRIVACY.md): what is sent to the MCP client, and the local files and logs the server and add-on leave.

## Acknowledgements

Thanks to [neka-nat/freecad-mcp](https://github.com/neka-nat/freecad-mcp), whose FreeCAD MCP server gave me the idea for this project. FreeCAD-MCP-NET is a separate, independent implementation and shares no code with it.

## License

Copyright (c) 2026 Screaminlean.

This project is licensed under the [Mozilla Public License 2.0](LICENSE). You may use it in any project, commercial or not, and combine it with code under other licences; if you distribute a changed version of this project's files, you must make those changes available under the MPL as well, so improvements come back to the community. FreeCAD is free software licensed under the LGPL; this project is independent and is not affiliated with or endorsed by the FreeCAD project.
