# Security Policy

## Supported versions

Security fixes are applied to the latest version of the project. Older published servers and add-ons may not receive fixes.

## Reporting a vulnerability

Do not report a suspected vulnerability in a public issue. Open a private security advisory in the repository's GitHub Security tab and include:

- The affected version or commit, and your operating system and FreeCAD version.
- A short description and the impact.
- Steps to reproduce it, or a minimal example.
- Relevant logs, with tokens and machine-specific paths removed.

Please allow reasonable time for a fix and coordinated disclosure before discussing it publicly.

## Security boundaries

The project has two parts that run on your machine: the MCP server, which your MCP client starts and talks to over standard input and output, and the FreeCAD add-on, which listens for the server on a local port. Neither is an internet-facing service.

An MCP client connected to this server can ask it to:

- Control the running FreeCAD through the add-on: create, change, open, save and close documents, and export models.
- Open, save and export files at any absolute path that the account running FreeCAD can write to.
- Read any PDF that the account running the server can read.

The add-on limits who can reach it:

- It listens on `127.0.0.1` only, so other machines cannot connect to it.
- It refuses requests that carry an `Origin` header, or a `Host` other than the loopback address, so a web page open in a browser cannot drive FreeCAD.
- It can require a token (FreeCAD parameter `Mod/FreeCAD-MCP-NET/Token`); every request must then carry it. Without a token, any program running on the same machine can drive FreeCAD while the add-on is listening. Set a token on shared machines.
- It runs no code sent to it: it offers only its fixed set of operations, and no operation runs Python or shell commands.

The token is stored in plain text: in FreeCAD's parameters, and wherever you pass it to the server (its `--token` option, the `FREECAD_MCP_NET_TOKEN` environment variable, or your MCP client's configuration). Protect those files like any other local secret.

Only connect this server to MCP clients you trust. Review changes to your models in FreeCAD before you save, share or manufacture from them, especially in automated or agent-driven workflows. Stop the add-on's server (**MCP > Stop MCP server**) when you are not using it.

For what data is sent to MCP clients, possible access by AI providers, and local files and logs, see [PRIVACY.md](PRIVACY.md).
