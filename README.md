# ScratchCode

ScratchCode is a small compiler and full-stack development runtime. It can
build Scratch 3 projects (`.sb3`), browser projects (HTML or JavaScript),
Discord bots, JavaScript backends from `.scb` sources, and simple Java
programs and Bukkit/Paper-compatible Minecraft plugins from `.scj` sources.
`run-full.sh` runs an `.scb` backend alongside an `.scf` frontend on separate
local ports.

## Compile a project

Requires Python 3.10 or newer. From this folder, run:

```sh
python -m scratchcode examples/hello.sc
```

You can also keep a project in a completely separate workspace and invoke the
compiler from there. See the guide's [new-workspace instructions](./guide.md#use-scratchcode-from-a-new-workspace).
For a separate Git repository with the compiler tracked as a submodule, see
the guide's [new-repository instructions](./guide.md#use-scratchcode-in-a-new-git-repository).

By default, compiled files go into `build/target/`, named from the `project`
declaration (for example, `build/target/Hello_Scratch.sb3`). Referenced sprite
files are copied into `build/assets/`. Pass `-o game.sb3` to write to a custom
path instead.
Open Scratch, choose **File → Load from your computer**, and select the output.
You can also compile with the shell wrapper:

```sh
./compile.sh
```

It offers numbered choices for the source file and output type, then asks
where to save the result. Selecting a `.scb` source automatically chooses its
backend JavaScript target. Leave the path blank to use `build/target/`. For
scripting, you can still pass arguments directly:

```sh
./compile.sh examples/hello.sc -o game.sb3
```

Choose another output with `--target`:

```sh
./compile.sh examples/hello.sc --target html -o game.html
./compile.sh examples/hello.sc --target js -o game.js
./compile.sh examples/discord_bot.sc --target discord -o bot.js
./compile.sh examples/fullstack/backend.scb --target backend -o backend.js
```

For Java-like `.scj` programs, build Java source or an executable JAR:

```sh
./compile.sh examples/java/hello.scj --target java
./compile.sh examples/java/hello.scj --target jar
java -jar build/target/HelloScratch.jar
```

Building a JAR requires JDK 10 or newer with `javac` and `jar` on `PATH`.

For a multi-file Java-like project, put its `.scj` files in a folder under
`projects/` and build that folder. Each project needs `Main.scj` declaring
`class Main`; all project classes are included in one JAR:

```sh
./compile.sh projects/HelloProject
java -jar build/target/HelloProject.jar
```

See the [multi-file `.scj` guide](./guide.md#multi-file-scj-projects) for the
project layout and entry-point rules.

Build a Bukkit/Paper-compatible Minecraft plugin from `.scj` with a local
server API JAR:

```sh
./compile.sh examples/minecraft/WelcomePlugin.scj \
  --target minecraft --minecraft-api path/to/paper-api.jar
```

The plugin JAR includes generated `plugin.yml` metadata and optional
`config.yml`, but not the server API. See the [Minecraft plugin guide](./guide.md#minecraft-plugins-for-bukkit-and-paper)
for command arguments and subcommands, permissions, reusable plugin helpers,
events, player/world actions, scheduling, and typed configuration.

Check source syntax without creating build output:

```sh
./check.sh
./check.sh examples/hello.sc examples/fullstack/backend.scb
./check.sh --target html examples/hello.sc
```

With no file arguments, `check.sh` checks `.sc`, `.scb`, and `.scj` files under
the current directory, skipping build and dependency folders. Targets are
inferred from source types; use `--target` to check a `.sc` file for a specific
target, or `--target jar` to compile-check a `.scj` file using a JDK.

## Run a full-stack project

Requires Node.js 18 or newer in addition to Python. From the repository root:

```sh
cd examples/fullstack
../../run-full.sh backend.scb frontend.scf
```

Open the frontend at `http://localhost:4173/`; the backend listens at
`http://localhost:4174/`. Press Ctrl+C to stop. Add `--background` to run it in
the background, then use `../../run-full.sh --stop` from the same project
folder. The frontend calls named backend routes through the injected
`scratchAPI` object; no build output is written.

See the [full-stack guide](./guide.md#full-stack-backend-and-frontend) for
the `.scb` syntax, `.scf` API connection, ports, and runtime limits.

The [`example build/`](./example%20build/) folder pairs `.sc` examples for the
Scratch, browser, and Discord targets with their compiled output and instructions.

The HTML target is a self-contained browser game. The JS target is a browser
script with embedded sprite art and styling. The Discord target emits a
discord.js bot with source-defined prefix commands and aliases, parsed
arguments, private messages, slash commands, dynamic embeds, buttons, select
menus, PNG sprite replies, and response editing. A bot needs only
`DISCORD_TOKEN` for normal operation; an application ID is discovered after
login, and a server ID is only an optional shortcut for testing slash
commands. After a Discord build, the compiler asks whether to run the bot
immediately.

For Discord credentials, copy [`env.token.example`](./env.token.example) to
`env.token` and fill in the bot token. The generated bot reads this file when
it starts; secrets are not embedded in the generated JavaScript.

## Language

For the full syntax and feature reference, see the [ScratchCode language guide](./guide.md).

Blocks use braces; each command is one line. Expressions use familiar math,
comparison, and boolean operators. A white stage and short `beep` sound are
created automatically; sprites can use the generated blue circle or a custom
SVG/PNG costume from `assets/sprites/`.

```text
project "My first game"
var score = 0

sprite Player {
  when flag {
    set score to 0
    go_to 0, 0
    say "Use the arrow keys!" for 2
    forever {
      if key_pressed("right arrow") {
        move 5
      }
    }
  }
}
```

Supported declarations: `project`, `sprite`, `var`, and `list` (global
variables/lists go before sprites; sprite-local declarations go inside a
sprite).

Supported event hats: `when flag`, `when key "space"`, `when clicked`, and
`when message "start"`.

Supported control blocks: `if`/`else`, `repeat`, `forever`, and
`repeat_until`. Core commands include movement and position, turning and
pointing, show/hide, size and costume changes, speech/thought, wait, variable
set/change, broadcasts, list add/clear, clone creation/deletion, sound playback
(`play_sound "beep"`), and pen up/down/clear.

Expressions support numbers and text, variables, `+ - * / %`, comparisons,
`and`/`or`/`not`, `random(a, b)`, `key_pressed("space")`, `touching("edge")`,
`distance_to("mouse-pointer")`, list length/contains, math reporters such as
`sqrt(n)` and `abs(n)`, and common Scratch reporters (`x`, `y`, `direction`,
`size`, `timer`, `answer`, `mouse_x`, `mouse_y`, `mouse_down`, and `loudness`).
Unsupported syntax is reported with its source line rather than silently
ignored. This is a practical starter subset, not yet a complete implementation
of every Scratch block or project feature.

## Development

Run the compiler tests with:

```sh
python -m unittest discover -s tests -v
```
