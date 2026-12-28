# Privacy

This page describes how the FreeCAD-MCP-NET server and its FreeCAD add-on handle data. It does not cover the MCP client, the AI provider, FreeCAD itself, the operating system, or other software you use with them. Review their privacy terms and settings before using confidential or regulated data.

## Where processing happens

Both parts run on the machine where you start them. The server talks to its MCP client over standard input and output, and to the add-on over HTTP on `127.0.0.1` (the local machine only). The add-on does the modelling inside your running FreeCAD. PDF reading happens in the server, on the same machine. Files must be reachable by the account running the server or FreeCAD, which includes network and synced drives that account can open.

The project's source has no telemetry and does not upload CAD data anywhere itself. This is not a guarantee about what its dependencies, FreeCAD, the operating system, the MCP client or an AI provider do.

## Information sent to the MCP client

The server returns tool results to the connected client. Depending on the tools used, these may include:

- Document names and file paths, feature and sketch names, geometry, coordinates, dimensions, volumes and other model properties.
- Text and page images taken from PDF drawings.
- Pictures of the model from FreeCAD's 3D view.
- Error messages, which may contain file paths or other details.

A client can show, store, or pass on prompts, tool arguments and tool results to an AI service or other connected systems. Whether that information leaves your machine, how long it is kept, and whether it is used to train models depend on the client's and the provider's settings and policies, which the server cannot control. Processing locally does **not** mean your CAD information stays on your machine.

## Local files and logs

- The document and export tools can open, create, change, save and export files at any absolute path the account running FreeCAD can write to. Saved models and exports stay where you put them until you move or delete them. FreeCAD may also write its own backup (`.FCBak`) and recovery files.
- `get_view` saves a temporary PNG of the 3D view in the system's temporary folder, reads it into the reply, and then deletes it. The file may be left behind if deleting it fails or FreeCAD is interrupted.
- The published server is a single file that unpacks its bundled native PDF libraries at run time. FreeCAD, the operating system, the MCP client or an AI provider may also keep their own caches, temporary files, backups or logs.
- The server writes diagnostic messages to standard error. A failed PDF read logs the exception, which may include file paths. The MCP client or the program hosting it may capture and keep these logs along with tool results.
- The add-on writes short status messages (started, stopped, auto-start on or off) to FreeCAD's report view. It does not log requests.
- The add-on's token is stored in plain text in FreeCAD's parameters, in its token file in your settings folder, and wherever you give it to the server yourself (see [SECURITY.md](SECURITY.md)).

## Reducing exposure

- Use only MCP clients you trust, and review your AI provider's settings for data handling, retention and training. Do not assume an assistant connected to the cloud is private or offline.
- Share only the drawings and models the task needs. Check tool approvals, output paths and replies as you go, and work on copies of sensitive or important files.
- Limit what the account running FreeCAD and the server can reach (folders, network shares and synced drives) as you see fit. Manage local exports, logs, temporary files and backups according to your organisation's policies.
- Stop the add-on's server in FreeCAD (**MCP > Stop MCP server**) when you are not using it.
- For sensitive work, check that your client, model, infrastructure and settings meet your confidentiality and compliance requirements before you start.

For the project's security boundaries and how to report a vulnerability, see [SECURITY.md](SECURITY.md).
