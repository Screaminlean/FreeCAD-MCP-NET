# Contributing

Thanks for your interest in improving FreeCAD-MCP-NET.

## Before you start

- Windows and Linux are tested; macOS builds but has not been run yet. Reports and fixes from Mac users are very welcome.
- Install FreeCAD 1.1 or newer (the tests are run against 26.3) and the .NET 11 SDK. Python 3.10 or newer runs the tests; FreeCAD's bundled Python will do.
- The add-on must run on FreeCAD's own Python and modules alone: do not add anything that needs `pip`.
- Do not commit `bin/`, `obj/`, `.vs/`, `publish/`, `__pycache__/`, generated CAD files, or local editor settings.

## Development

```powershell
dotnet build FreeCAD-MCP-NET/FreeCAD-MCP-NET.csproj -warnaserror
dotnet publish FreeCAD-MCP-NET/FreeCAD-MCP-NET.csproj -c Release -o publish
```

To try your add-on changes in your own FreeCAD, copy `addon/FreeCAD-MCP-NET` into FreeCAD's `Mod` folder (see the README) and restart FreeCAD: the add-on's code is loaded once, when FreeCAD starts.

The server talks MCP over standard input and output. Never write ordinary output to `stdout`; use `Console.Error` for diagnostics, or put the details in the tool's reply. Register the published server with your MCP client rather than using `dotnet run`, which can print build output onto the MCP channel.

## How the parts fit together

- The **server** (`FreeCAD-MCP-NET/`) defines the MCP tools. The tools hold no modelling logic: each one passes its arguments to the add-on with `FreeCadSession.Call(...)` and turns the reply into text with `Reply.Do(...)`.
- The **add-on** (`addon/FreeCAD-MCP-NET/freecad/mcp_net/`) does the modelling. Each operation is a Python function registered with `@op(name)`, and runs on FreeCAD's GUI thread. Operations that change the model are registered with `modifies=True`, so they run in one undo transaction that is rolled back if they fail or leave a feature in error.

## Adding or changing a tool

1. Add the operation to the right module in `freecad/mcp_net` (or a new module, imported in `operations.py`). Raise `OpError` with a message that says what to do next; it becomes the tool's error.
2. Add the tool to the right class in `FreeCAD-MCP-NET/Tools/`, with `[McpServerTool(Name = "...")]` and a `[Description(...)]` on the tool and on every parameter. Reuse the shared descriptions in `Docs`.
3. Follow the conventions the other tools use:
   - Lengths are millimetres and angles degrees.
   - Faces and edges are picked by a point on them, as `get_geometry` reports them, never by FreeCAD's `Face3`/`Edge7` names.
   - Every new feature takes an optional `name`, gets a descriptive default name from its values, and refuses a name that is already used.
   - Replies give the volume before and after, so a feature that changed nothing shows.
4. Before you rely on a FreeCAD property, check it exists in the FreeCAD version you are targeting: property names and enumerations change between releases (26.x replaced `Midplane` with `SideType`, for example).
5. Add tests to `tests/addon/test_addon.py` and `tests/server/test_server.py`, and add the tool's name to the lists in `tests/server/check_tools.py` and `tests/server/test_server.py`.
6. Update `README.md`: the Tools table and its count, and the roadmap.
7. If the tool changes how a part should be built, update the guidance in `plugin/skills/freecad-modeling/SKILL.md`: it is both the plugin's skill and the server's `modeling_strategy` prompt.

The project's version is `<version>` in `package.xml` at the repository's top, and nowhere else: the add-on, the server and the packages all read it. A pull request does not need to change it; the maintainer raises it, with `<date>`, before a change is merged.

`main` is the release branch, the one FreeCAD's Addon Manager installs from: work is done on other branches and merged into `main` only by pull request, after the checks pass, as a new version that is then tagged and released. Nothing unfinished goes onto `main`.

## Validation

Before you open a pull request:

- Build with `-warnaserror` and publish in Release, as the build workflow does.
- Run `python tests/server/check_tools.py publish/server/FreeCAD-MCP-NET.exe` (no FreeCAD needed; CI runs it on every push).
- Run the end-to-end tests against a real FreeCAD, as described under **Automated tests** in the README: start the sandbox, then run `tests/addon/test_addon.py` and `tests/server/test_server.py`. The sandbox uses its own port and profile, so your own FreeCAD and settings are not touched.
- Run them on every platform you can. Say in the pull request which platforms and FreeCAD versions you tested on.

Do not submit machine-specific paths, CAD files from real projects, tokens, or personal information.

## Licence

By contributing, you agree that your contribution is licensed under the [Mozilla Public License 2.0](LICENSE), like the rest of the project.
