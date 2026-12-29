# godot-mcp

Let an AI assistant work inside your Godot 4.8 projects. `godot-mcp` is a
[Model Context Protocol](https://modelcontextprotocol.io) server for Godot
installed as a Flatpak. It works with any MCP-capable client: Claude, ChatGPT,
Cursor, Grok, and others.

## 1. What it does

- **Typed tools** for projects, scenes, nodes, scripts, assets, running the
  project, rendering a frame to PNG, export presets, and exporting builds.
- **A GDScript fallback** (`godot_execute_script`) for everything the typed
  tools do not cover.
- **Two ways to work:**
  - **Headless** — no editor window needed; good for automation.
  - **Live** — edits the project open in your Godot editor through a small
    editor plugin.
  - In the default `auto` mode, the server uses the live editor when it is
    running and falls back to headless otherwise.
- **stdio** for local clients and **Streamable HTTP with required bearer
  authentication** for remote-capable clients.

Things you can ask your assistant:

> "Create a new Godot project called Star Catch in `~/Games/StarCatcher`, add a
> `Node2D` main scene with a `Sprite2D` called Player, and save it."

> "In the Godot project I have open, add a `Camera3D` and a light to the main
> scene, then render a 1280×720 preview to `renders/preview.png`."

> "Write `scripts/player.gd` so the player moves left and right with the arrow
> keys, attach it to the Player node, run the main scene for 5 seconds, and
> show me any errors."

> "List the export presets and export the Linux build."

> "The jump feels floaty. Inspect the player script and node settings, explain
> what to change, and make the change."

## 2. Requirements

- Linux with **Flatpak** and **Godot 4.8** installed as the Flatpak app
  `org.godotengine.Godot`:
  ```bash
  flatpak install flathub org.godotengine.Godot
  flatpak run --command=godot org.godotengine.Godot --version
  ```
  Tested with Godot `4.8.stable.flathub`. Other 4.x versions are untested.
- An MCP client.
- [`uv`](https://docs.astral.sh/uv/) (recommended, installs Python for you) or
  [`pipx`](https://pipx.pypa.io/) with Python 3.11 or newer.
- For live editor control: a graphical desktop session.
- For exporting: an export preset in your project (`Project > Export`). A full
  Linux/desktop/etc. binary also needs Godot's matching **export templates**;
  a pack-only export (`.pck`) works without templates. Rendering a frame opens
  a short-lived Godot window, so it needs a working display.

This repository is private. Sign in to GitHub once with `gh auth login`
(choose HTTPS) so `uvx`, `pipx`, and `git` can read it.

## 3. Quick install

### Option A — uvx (recommended)

```bash
# Verify it starts (downloads and caches the server):
uvx --from git+https://github.com/Lurima12/godot-mcp.git godot-mcp --version

# Optional: install it as a command so clients start faster:
uv tool install --from git+https://github.com/Lurima12/godot-mcp.git godot-mcp
```

### Option B — pipx

```bash
pipx install git+https://github.com/Lurima12/godot-mcp.git
pipx ensurepath
# Open a new terminal, then:
godot-mcp --version
```

### Option C — Claude Desktop bundle (`.mcpb`)

Download `godot-mcp.mcpb` from the
[latest release](https://github.com/Lurima12/godot-mcp/releases/latest) and
open it with Claude Desktop. The bundle uses Claude's `uv` runtime and asks for
no separate Python install. You can also build it yourself with
`bash scripts/build-dist.sh`.

### Turn on live editor control

Headless mode works right away. To let the assistant edit the project open in
your Godot editor, install the small bridge plugin into that project:

```bash
godot-mcp install-bridge --project ~/path/to/your-game
```

Then **restart the Godot editor** (or close and reopen the project). The
editor Output panel shows `godot-mcp live bridge listening`. If the project is
already open, restart it so the plugin loads. Running the command again is safe
and does not duplicate anything.

### Check your setup

```bash
godot-mcp doctor
```

This checks the Flatpak app, token file permissions, and whether a live bridge
is answering. It never prints secret values.

## 4. Setup per client

Use **one** of the examples below. If the client is a desktop app and cannot
find `uvx` or `godot-mcp`, replace the command with the full path printed by
`which uvx` (usually `~/.local/bin/uvx`) or `which godot-mcp`. Keep
`"godot-mcp"` as the final argument of the `uvx --from ...` call.

### Claude Desktop

- **Easiest:** use the `.mcpb` bundle from Option C above.
- **Or edit the config file** (`~/.config/Claude/claude_desktop_config.json`
  on Linux):
  ```json
  {
    "mcpServers": {
      "godot": {
        "command": "uvx",
        "args": [
          "--from",
          "git+https://github.com/Lurima12/godot-mcp.git",
          "godot-mcp"
        ]
      }
    }
  }
  ```
  Restart Claude Desktop after saving.

### Claude Code

```bash
claude mcp add godot -- uvx --from git+https://github.com/Lurima12/godot-mcp.git godot-mcp
```

### Cursor

Add to `~/.cursor/mcp.json` (or `.cursor/mcp.json` in a project):

```json
{
  "mcpServers": {
    "godot": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/Lurima12/godot-mcp.git",
        "godot-mcp"
      ]
    }
  }
}
```

### ChatGPT and other remote-only clients (Streamable HTTP)

Remote-only clients need an HTTPS URL. Run the server in HTTP mode; it binds to
localhost and requires a bearer token:

```bash
godot-mcp serve --transport http --host 127.0.0.1 --port 8765
```

- URL: `http://127.0.0.1:8765/mcp`
- Header: `Authorization: Bearer <token>`
- The token is created on first start with mode `600` at
  `~/.config/godot-mcp/http.token` (read it with
  `cat ~/.config/godot-mcp/http.token`). To use your own token instead, set
  `GODOT_MCP_HTTP_TOKEN` or pass `--token-file`.
- For a client on the same machine, use an SSH tunnel if it needs a URL it can
  reach: `ssh -L 8765:127.0.0.1:8765 you@your-pc`.
- For a cloud client such as ChatGPT, put a TLS reverse proxy (Caddy, nginx) in
  front of the local server so the public URL is `https://mcp.example.com/mcp`.
  See [Remote HTTP setup](docs/DEVELOPMENT.md#remote-http-setup) for a tested
  example and the risks.
- Do **not** expose port 8765 directly to the internet over plain HTTP. Anyone
  with the URL and token can control Godot on your machine.

### Other MCP clients (Grok, Windsurf, and others)

- **Local clients:** use the stdio JSON block from Cursor above wherever the
  client stores MCP servers (`command`: `uvx`, `args`: `--from`, repo URL,
  `godot-mcp`).
- **Remote clients:** start HTTP mode as shown above and configure the client
  with the URL and `Authorization: Bearer <token>` header.

## 5. Safety notes

- **The assistant can change real files.** It can create, edit, and delete
  scenes, nodes, scripts, assets, and outputs in the projects you point it at,
  run GDScript and Python-equivalent engine commands, launch the game, overwrite
  render/export outputs, and save the open scene. In live mode it edits the
  project currently open in Godot.
- **Back up your project first.** Commit to git or make a copy before letting
  an assistant make large changes. Try a throwaway project first.
- **No editor undo for bridge edits.** Live changes do not appear in Godot's
  Undo/Redo history. Save only when you are happy with the result, or use git
  to review and revert.
- **Run, render, and export save the current scene** before acting, so the
  files match what you see. Other edits stay unsaved until you ask the
  assistant to save.
- **Script execution is unrestricted** inside the Godot process and runs with
  your user permissions. Only connect clients you trust.
- **Tokens are passwords.** Bridge traffic stays on `127.0.0.1`,
  `~/.config/godot-mcp/live.token` is mode `600`, and HTTP always requires a
  bearer token. Never commit or paste tokens, and use TLS for remote access.
- **Project location:** Flatpak Godot can read and write files under your home
  directory, but not host `/tmp`. Keep projects and outputs under your home
  folder.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| `godot-mcp: command not found` | Open a new terminal after `pipx ensurepath`, or run `uv tool install --from git+https://github.com/Lurima12/godot-mcp.git godot-mcp`. In GUI clients use the full path from `which uvx` or `which godot-mcp`. |
| `flatpak` cannot find Godot / `app_not_found` | Install it with `flatpak install flathub org.godotengine.Godot`; confirm `flatpak run --command=godot org.godotengine.Godot --version` prints 4.8.x. |
| Client cannot fetch the repository | It is private. Run `gh auth login` and `gh auth setup-git` for your user, then retry `uvx ...`. |
| Live bridge is not detected (`live_bridge_unavailable`) | Run `godot-mcp install-bridge --project <your-project>` and **restart** Godot. Look for `godot-mcp live bridge listening` in the editor Output panel. `godot-mcp doctor` shows whether the live bridge answers. |
| `project_mismatch` | Your Godot editor has a different project open than the path requested. Open that project in Godot, or ask the assistant to use `backend="headless"`. |
| Headless project will not start | Check `~/.config/godot-mcp/headless.log`. Make sure the project folder contains `project.godot` and is under your home directory. |
| Render fails | Rendering needs a graphical display (it opens a brief Godot window) and an output path under your home directory. Check the error text for Godot's message. |
| Export fails with "No export template found" | In Godot open `Editor > Manage Export Templates` and install the templates matching your Godot version (4.8); the project also needs a preset in `export_presets.cfg` (`Project > Export`). Or ask the assistant for a **pack-only** export (`pack_only=true`), which produces a `.pck` without templates. |
| GDScript compile failed | The dynamic script has a syntax error. The message includes Godot's error code; check the editor Output panel or `headless.log`. In live mode, methods on attached non-`@tool` scripts do not run inside the editor. |
| Token permission error | Run `godot-mcp install-bridge --project <your-project>` to repair `live.token`, or `chmod 600 ~/.config/godot-mcp/http.token`. |
| HTTP client gets `401 Unauthorized` | Send `Authorization: Bearer <token>`, using the token from `~/.config/godot-mcp/http.token` (or `GODOT_MCP_HTTP_TOKEN`). |
| Anything else | Run `godot-mcp doctor` and include its output (no secrets) in a bug report. |

## 7. Feedback

Found a bug or want a tool added? Open an issue:
**https://github.com/Lurima12/godot-mcp/issues**

The issue templates ask for `godot-mcp doctor` output, your Godot version, and
the steps to reproduce. Never include tokens or private project content.
Tool reference and developer details live in [`docs/TOOLS.md`](docs/TOOLS.md)
and [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md).
