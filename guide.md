# ScratchCode Language Guide

ScratchCode includes `.sc` for Scratch 3 projects, `.scb` for small HTTP
backends, `.scf` HTML pages for full-stack browser projects, and `.scj` for
simple Java-like programs. Compile `.sc` to `.sb3` to import into Scratch,
compile `.scb` to a Node.js server, run an `.scb` and `.scf` together with
`run-full.sh`, or build `.scj` into Java source or an executable JAR.

The `.sc` language intentionally implements a starter subset of Scratch. The
backend and frontend targets are also small development tools, not general
purpose frameworks. This guide describes the syntax and behavior implemented
by the compiler and runtime.

## 1. Requirements

- Python 3.10 or newer
- This repository, with no extra Python packages to install
- Node.js 18 or newer to run compiled `.scb` backends and full-stack projects
- JDK 10 or newer (`javac` and `jar`) to build `.scj` JAR files

You can keep your `.sc` projects in separate folders; the compiler repository
does not have to be inside each project. See the new-workspace instructions
below for setup.

## 2. Compile and import a project

Compile the included example:

```sh
python -m scratchcode examples/hello.sc
```

The compiler writes `build/target/Hello_Scratch.sb3` under the current working
directory by default. Scratch and web output names come from the `project`
declaration, while Java output uses the class name. Characters unsuitable for
a filename are replaced with underscores. Referenced custom sprite files are
copied to `build/assets/`. Scratch media remains bundled inside `.sb3` files,
and browser/Discord output embeds the assets it needs.

The build folder has this layout:

```text
build/
  target/   # compiled .sb3, .html, .js, .java, and .jar files
  assets/   # copies of referenced source sprite assets
```

To select a custom output path, which bypasses the default build layout:

```sh
python -m scratchcode examples/hello.sc -o my-game.sb3
```

To see command options:

```sh
python -m scratchcode --help
```

On Linux or macOS, you can use the included shell wrapper instead:

```sh
./compile.sh
```

With no arguments, it displays numbered menus for the available `.sc`, `.scb`,
and `.scj` files and output targets, then asks for an optional output path.
Leave the path blank to use `build/target/`. To automate a build or skip the
menus, pass the source and options directly:

```sh
./compile.sh examples/hello.sc -o my-game.sb3
```

The wrapper can be launched from any working directory. It uses `python3`;
the Python command works on Windows as well.

### Compile a Java-like `.scj` program

`.scj` is a small Java-like language with a class and `main()` entry point. It
generates ordinary `.java` source or compiles a runnable `.jar`:

```text
class HelloScratch {
  main() {
    let name = "ScratchCode"
    var score = 0

    repeat (3) {
      score = score + 1
    }

    if (score == 3 && !false) {
      println("Hello, " + name + "! Score: " + score)
    } else {
      println("The example did not run as expected.")
    }
  }
}
```

Compile the included example to Java source or an executable JAR:

```sh
python -m scratchcode examples/java/hello.scj
./compile.sh examples/java/hello.scj --target java
./compile.sh examples/java/hello.scj --target jar
java -jar build/target/HelloScratch.jar
```

When using the Python CLI without `--target`, a regular class-based `.scj`
file defaults to Java source. A file beginning with `plugin PluginName {`
automatically selects the Minecraft target.

The Java source target writes `build/target/HelloScratch.java`; the JAR target
builds `build/target/HelloScratch.jar`. You can also use the `compile.sh` menu:
choose the `.scj` source, then choose Java source, executable JAR, or Minecraft
plugin JAR. The Minecraft option asks for a Bukkit-compatible API path. The JAR
targets need a JDK (both `javac` and `jar` on `PATH`); generated Java source
can be opened or compiled separately. Generated source uses Java's `var` for
`let`/`var` declarations, so compiling it also requires JDK 10 or newer. When
specifying a custom `.java` path, its filename must match the class name.

#### Minecraft plugins for Bukkit and Paper

The `minecraft` target uses the Bukkit API, so generated plugins work on
Bukkit-compatible servers such as Paper and Spigot. It supports plugin
commands and subcommands, permission checks, player/server events, player and
world actions, scheduled messages, and typed `config.yml` settings.

```text
plugin WelcomePlugin {
  version "1.0.0"
  api_version "1.13"

  permission "welcome.staff" default op description "Allows staff commands"
  config "welcome" "Welcome to the server!"
  config "max-gifts" int 3
  config "gift-effects" boolean true

  function greeting(name) = "{config:welcome} Hello {name}!"

  command "hello" {
    description "Sends a greeting"
    permission "welcome.hello"
    permission_message "You cannot use this command."
    usage "/hello"
    player_only true
    message greeting(playerName)
  }

  command "echo" {
    usage "/echo <text>"
    message "{arg:0} {args}"
    subcommand "reload" message "Config reloaded." permission "welcome.staff"
  }

  on join {
    broadcast "{player} joined the server."
  }

  on block_break {
    if_permission "welcome.staff" message "You broke a block, {player}."
  }
}
```

Build the example plugin using a Bukkit-compatible API JAR for your server:

```sh
./compile.sh examples/minecraft/WelcomePlugin.scj \
  --target minecraft --minecraft-api path/to/paper-api.jar
```

The result is `build/target/WelcomePlugin.jar`. Copy it into the server's
`plugins/` directory and restart the server. You can provide multiple API JARs
or classes directories by repeating `--minecraft-api` when the API needs
additional compile-time dependencies. The server API is used only to compile
the plugin and is not bundled into the output JAR. Use a Java JDK compatible
with your server version, plus `javac` and `jar` on `PATH`.

`plugin Name {` uses the name as the Java main class and plugin name.
`api_version` sets Bukkit's `api-version` metadata. Supported events are `join`,
`quit`, `chat`, `block_break`, `block_place`, `death`, `respawn`, and `interact`.
Inside a command or event, `message "..."` sends to the command sender or event
player, while `broadcast "..."` sends to everyone. `{player}` expands to the
player name (`Console` for a console command), and `{config:key}` reads a config
value. Commands can use `{arg:0}` (zero-based) or `{args}` (all arguments joined
by spaces). Add `subcommand "reload" message "Done." permission "example.reload"`
inside a command to handle its first argument. `player_only true` rejects
console use; player-only actions also reject non-player command senders.

Declare permissions at the plugin level with
`permission "example.staff" default op description "Staff tools"`. Defaults
can be `true`, `false`, or `op`. A command's `permission "example.staff"`
property makes Bukkit enforce that permission. Use
`if_permission "example.staff" message "Staff action"` inside a command/event
to check a permission before sending a message or broadcast.

Config entries are strings by default; declare typed values with
`config "max-gifts" int 3`, `config "ratio" double 1.5`, or
`config "enabled" boolean true`. Keys may contain letters, numbers, `_`, or
`-`. `reload_config` reloads the server-side config file and reapplies defaults.
Plugin helper functions return an expression and can be called from commands:
`function greeting(name) = "Hello {name}!"`, then
`message greeting(playerName)`.

Player actions include `heal [amount]`, `feed [amount]`, `give DIAMOND [amount]`,
`effect speed 10 1` (seconds, amplifier), `kick "reason"`, and
`teleport x, y, z`. World/player controls include `set_time 1000`,
`weather clear|rain|thunder`, and
`gamemode survival|creative|adventure|spectator`. These use the invoking
player's current world. `delay 5 message "..."` schedules a one-time message
after five seconds; `every 60 broadcast "..."` repeats every minute until the
plugin is disabled. The `chat` event is dispatched onto the server thread
before its actions run.

The syntax checker can validate plugin syntax without an API JAR:
`./check.sh --target minecraft examples/minecraft/WelcomePlugin.scj`.

#### Multi-file `.scj` projects

Put each `.scj` source file for a project directly inside its own folder under
`projects/`. For example:

```text
projects/
  HelloProject/
    Main.scj
    Extra.scj
```

Build the whole folder into one runnable JAR:

```sh
./compile.sh projects/HelloProject
# or
python -m scratchcode projects/HelloProject
```

Folder input defaults to the `jar` target and writes
`build/target/HelloProject.jar`. Every `.scj` file in that folder is compiled
together and its class is included in the same JAR. A multi-file project must
have a `Main.scj` declaring `class Main`; that class is the JAR entry point.
Other source files are packaged too and can be launched directly, for example
`java -cp build/target/HelloProject.jar Extra`. A folder with just one `.scj`
file can use any class name. You can choose a different output path with
`-o`, such as `./compile.sh projects/HelloProject -o release/HelloProject.jar`.

Supported blocks are `if`/`else`, `repeat (count)`, and `while (condition)`.
Statements include `print(...)`, `println(...)`, `System.out.print(...)`,
`let`/`var` declarations, typed `int`/`double`/`boolean`/`String` declarations,
assignments, and `++`/`--`.

Define reusable functions inside a class. Parameters default to `String`, and
the default return type is `String`; add Java-like types when needed:

```text
function greet(name) {
  return "Hello {name}!"
}

function int add(int left, int right) {
  return left + right
}
```

Functions are static and can be called from `main()` or another compiled class,
for example `Other.greet("Ada")` when `Other.scj` is in the same project.
Function return values are required on every path.

Lists hold values and use zero-based indexing:

```text
list names = ["Ada"]
add "Lin" to names
println(names[0])
println(size(names))
println(contains(names, "Lin"))
clear names
```

Use `{variable}` inside a string to interpolate a variable; write `{{` and `}}`
for literal braces. Expressions support strings, numbers, variables, arithmetic,
comparisons, `&&`, `||`, `!`, and `abs`, `sqrt`, `floor`, `ceil`, `round`,
`min`, `max`, `pow`, `sin`, `cos`, `tan`, `log`, `exp`, and `random(min, max)`.
`random` returns an integer in the inclusive range. Variables follow Java block
scope rules. This is still a deliberately small subset, not a general Java
compiler; it does not support arbitrary imports or libraries.

### Check source syntax

Use `check.sh` to validate `.sc`, `.scb`, and `.scj` files without writing
compiled output:

```sh
./check.sh
./check.sh game.sc backend.scb
./check.sh --target html game.sc
./check.sh examples/java/hello.scj
```

With no file arguments, it checks source files under the current directory and
skips `build`, `.git`, dependency, and Python cache folders. Targets are
detected from the source extension and syntax. Use `--target scratch`, `html`,
`js`, or `discord` to check a `.sc` file for a specific compiler target;
`--target backend` checks a `.scb`, while `.scj` defaults to its Java-like
syntax check. The command reports each file's errors and returns a failing exit
status if any source is invalid. Like `compile.sh`, it can be run from any
working directory; provide source paths relative to that directory or use the
compiler's full path, for example `~/Scratch-Code/check.sh game.sc`. Use
`--target jar` to compile-check a `.scj` file with `javac`; the temporary JAR
is removed after checking.

In the Scratch editor, choose **File → Load from your computer** and select the
`.sb3` file. The compiler creates a basic white stage, a short sound named
`beep`, and a blue circle costume for sprites that do not name a custom asset.

### Use ScratchCode from a new workspace

Keep the compiler and your project in separate folders. Clone the compiler
once, then create and open a new project folder in VS Code:

```sh
git clone https://github.com/leapofaithfailed/Scratch-Code.git ~/Scratch-Code
mkdir -p ~/MyGame/assets/sprites
cd ~/MyGame
```

Create `game.sc` in `MyGame`:

```text
project "My New Game"
var score = 0

sprite Player {
  when flag {
    set score to 0
    go_to 0, 0
    say "Press the right arrow to move!" for 2
  }

  when key "right arrow" {
    move 10
    change score by 1
  }
}
```

From the `MyGame` folder, run the compiler using its full path:

```sh
~/Scratch-Code/compile.sh game.sc
```

The `.sb3` is created in `MyGame/build/target/`. Open it in Scratch with
**File → Load from your computer**. Since the command runs from your project
folder, generated build files stay with that project. You can also choose an
explicit output path:

```sh
~/Scratch-Code/compile.sh game.sc -o build/MyGame.sb3
```

To build a browser page or browser JavaScript instead, add the target:

```sh
~/Scratch-Code/compile.sh game.sc --target html -o build/game.html
~/Scratch-Code/compile.sh game.sc --target js -o build/game.js
```

For a Discord bot, write a separate `bot.sc` using the `bot` declaration and
the message, slash, reaction, or member-join handlers you need, then compile it
with:

```sh
npm install discord.js@14
cp ~/Scratch-Code/env.token.example ./env.token
~/Scratch-Code/compile.sh bot.sc --target discord -o build/bot.js
```

Fill in `env.token` with your bot settings and add `env.token` to your new
project's `.gitignore`. The compiler asks whether to run the bot after building;
answer `n` to only create the JavaScript file.

On Windows PowerShell, set `PYTHONPATH` to the compiler folder and run the
module from your project folder:

```powershell
$env:PYTHONPATH = 'C:\path\to\Scratch-Code'
Set-Location 'C:\path\to\MyGame'
py -m scratchcode game.sc
```

You can compile a backend from PowerShell with:

```powershell
py -m scratchcode backend.scb --target backend -o build\backend.js
```

To run both `.scb` and `.scf` sources together, use `run-full.sh` from Linux,
macOS, WSL, or Git Bash.

Use the same `--target html` or `--target js` options in PowerShell. A custom
sprite path is relative to `game.sc`, so for example
`from "assets/sprites/player.svg"` refers to
`MyGame/assets/sprites/player.svg`. The compiler's interactive menu lists
examples inside the compiler repository; when working in a separate project,
pass your `.sc` file path directly as shown above.

For a Discord project in PowerShell, install the runtime in `MyGame`, copy the
sample config, edit it with your bot settings, then compile:

```powershell
npm install discord.js@14
Copy-Item 'C:\path\to\Scratch-Code\env.token.example' .\env.token
py -m scratchcode bot.sc --target discord -o build/bot.js
```

Add `env.token` to `MyGame/.gitignore`; never commit the real bot token.

### Use ScratchCode in a new Git repository

If you want the compiler version recorded with your project so other people
can build it too, add ScratchCode as a Git submodule. From a new project folder:

```sh
mkdir MyGame
cd MyGame
git init
git submodule add https://github.com/leapofaithfailed/Scratch-Code.git tools/Scratch-Code
mkdir -p assets/sprites
```

Create `game.sc` and any sprite files under `assets/sprites/`. For example:

```text
project "My New Project"

sprite Player {
  when flag {
    say "Hello from my repository!"
  }
}
```

Your repository can then look like this:

```text
MyGame/
  .gitignore
  .gitmodules
  game.sc
  assets/sprites/       # optional source images
  tools/Scratch-Code/   # compiler submodule
  build/                # generated output; don't commit
```

Add a `.gitignore` in **your project repository** (the compiler's ignore file
does not apply to a separate repository):

```gitignore
build/
*.sb3
node_modules/
env.token
__pycache__/
*.py[cod]
```

From `MyGame/`, compile your source and keep the result in the ignored build
folder:

```sh
./tools/Scratch-Code/compile.sh game.sc
./tools/Scratch-Code/compile.sh game.sc --target html -o build/game.html
./tools/Scratch-Code/compile.sh game.sc --target js -o build/game.js
```

In Windows PowerShell, set the module path to the submodule and use Python:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\tools\Scratch-Code').Path
py -m scratchcode game.sc
```

For Discord, use a bot-specific `.sc` file and follow the Discord setup above
for `discord.js` and `env.token`. Commit your `.sc` files, any source assets,
`.gitignore`, `.gitmodules`, and the submodule reference—not generated files
or `env.token`:

```sh
git add .gitignore .gitmodules tools/Scratch-Code *.sc
git commit -m "Add ScratchCode project"
```

If you added sprite files, stage their path too, for example
`git add assets/sprites/player.svg`.

If you created a GitHub repository for the project, connect and push it:

```sh
git remote add origin https://github.com/YOUR-USER/MyGame.git
git branch -M main
git push -u origin main
```

Other people should clone with submodules enabled so the compiler is available:

```sh
git clone --recurse-submodules https://github.com/YOUR-USER/MyGame.git
```

If you prefer not to use a submodule, keep ScratchCode cloned separately and
use its full `compile.sh` path as described in the new-workspace section.

### Choose an output target

`compile.sh` can build the Scratch, browser, Discord, and backend targets. To
choose interactively, run it without arguments and select the source file and
target from its menus. To build your own project or select an output path
directly, pass the source and `--target`:

The interactive menu lists `.sc`, `.scb`, and `.scj` sources. Selecting a
`.scb` automatically selects the backend JavaScript target; `.scj` prompts for
Java source or JAR output.

```sh
./compile.sh examples/hello.sc --target html -o game.html
./compile.sh examples/hello.sc --target js -o game.js
./compile.sh examples/discord_bot.sc --target discord -o bot.js
./compile.sh examples/fullstack/backend.scb --target backend -o build/backend.js
```

| Target | Output | How to use it |
| --- | --- | --- |
| `scratch` | `.sb3` | Import into the Scratch editor |
| `html` | `.html` | Open in a modern browser; CSS, JavaScript, and sprite images are embedded |
| `js` | `.js` | Include as a script in a browser page; it injects its own canvas, CSS, and sprite images |
| `discord` | `.js` | Run with Node.js and the `discord.js` package |
| `backend` | `.js` | Run the generated Node.js HTTP server |
| `java` | `.java` | Open or compile generated Java source |
| `jar` | `.jar` | Run with `java -jar`; requires a JDK to build |

The `html` and `js` targets are browser projects, not Node.js programs. Both
embed sprite image data, so the generated output does not need the original
asset files beside it. Browser projects support a practical subset of Scratch
blocks; the limitations are listed near the end of this guide.

### Full-stack backend and frontend

ScratchCode full-stack projects use two source files:

- `.scb` describes a small JSON HTTP backend. It can also be compiled to a
  standalone Node.js `.js` server with the `backend` target.
- `.scf` is an HTML page containing its own CSS and browser JavaScript. The
  development server serves it as written and injects `scratchAPI` functions
  for the named routes in the `.scb` file.

The full-stack runner does not write compiled files. It evaluates the backend
through Node.js in memory, serves the `.scf` and project assets, and starts two
local development servers. This is a simple development runtime, not a
production hosting or database system.

### Start both servers

From a project folder containing `backend.scb` and `frontend.scf`, run
ScratchCode's wrapper:

```sh
~/Scratch-Code/run-full.sh backend.scb frontend.scf
```

By default, the frontend opens at <http://localhost:4173/> and the JSON
backend at <http://localhost:4174/>. The command stays in the foreground;
press Ctrl+C to stop both servers. To use different ports:

```sh
~/Scratch-Code/run-full.sh backend.scb frontend.scf \
  --frontend-port 5173 --backend-port 5174
```

The servers bind to `127.0.0.1` by default and are only reachable from the
local computer. You can specify `--host 0.0.0.0` to let other devices reach
them, but the development server has no authentication; only do this on a
trusted network.

To run in the background, the script saves a PID and log file in the
`.scratchcode/` directory beside the frontend source:

```sh
~/Scratch-Code/run-full.sh backend.scb frontend.scf --background
```

Use the stop command from that same project folder:

```sh
~/Scratch-Code/run-full.sh --stop
```

Background logs are in `.scratchcode/run-full.log`. The folder is ignored by
Git. If the ports are already in use, choose different ports or stop the other
server first.

For a complete example in this repository:

```sh
cd examples/fullstack
../../run-full.sh backend.scb frontend.scf
```

To keep a full-stack project in a new workspace, put its `.scb`, `.scf`, and
optional `assets/` directory together. From that folder, call the runner using
its full path, for example `~/Scratch-Code/run-full.sh backend.scb frontend.scf`.
The `.scb` and `.scf` remain source files; `--background` creates only the
ignored local `.scratchcode/` PID and log files.

### Backend source (`.scb`)

Each route has an HTTP method, a unique API name, a URL path, and a block.
Supported methods are `get`, `post`, `put`, and `delete`:

```text
backend "Notes API"

store notes

get listNotes "/api/notes" {
  respond notes
}

post createNote "/api/notes" {
  append request.body to notes
  respond request.body
}

delete clearNotes "/api/notes" {
  clear notes
  respond notes
}

get greet "/api/greet/{name}" {
  respond request.path.name
}

get search "/api/search" {
  respond request.query.q
}
```

The syntax currently supports:

| `.scb` statement/value | What it does |
| --- | --- |
| `backend "Notes API"` | Optional name shown in the server log |
| `store notes` | Creates an empty in-memory list |
| `get listNotes "/api/notes" { ... }` | Declares a named HTTP route |
| `respond value` | Returns a JSON value, and must be the final route statement |
| `request.body` | Reads the parsed JSON request body |
| `request.body.title` | Reads a named property from a JSON object body |
| `request.path.name` | Reads a `{name}` path parameter |
| `request.query.q` | Reads a query-string value |
| `append request.body to notes` | Adds one value to a declared store |
| `set notes to request.body` | Replaces the store's current value |
| `clear notes` | Clears all values from a store |

`respond` can also return quoted text, numbers, booleans, `null`, JSON arrays
or objects, or a store name. For example, `respond {"ok": true}` returns a JSON
object. Route paths start with `/`; dynamic path values occupy a full segment,
such as `/api/users/{id}`. Each method/path pair and each route name must be
unique. A route must include exactly one final `respond` statement.

Stores exist only in process memory; they start empty when the backend starts
and are lost when it stops. Request bodies are JSON and are limited to 1 MiB.
The backend returns JSON errors for invalid JSON and unmatched routes. This
small language does not provide authentication, a database, file writes,
arbitrary JavaScript, or general-purpose variables and control flow.

To compile a backend separately instead of using the full-stack runner:

```sh
~/Scratch-Code/compile.sh backend.scb --target backend -o build/backend.js
node build/backend.js
```

The generated server uses only Node.js built-in modules; no npm package is
required.

### Frontend source (`.scf`) and named API calls

An `.scf` file is a normal HTML page. Put CSS in `<style>` and browser code in
`<script>`. The development server injects a `scratchAPI` object whose
functions match route names from the `.scb` file:

```html
<button id="load">Load notes</button>
<ul id="notes"></ul>
<script>
  document.querySelector("#load").addEventListener("click", async () => {
    const notes = await scratchAPI.listNotes();
    document.querySelector("#notes").replaceChildren(
      ...notes.map(note => {
        const item = document.createElement("li");
        item.textContent = note.text;
        return item;
      })
    );
  });

  async function addNote(text) {
    await scratchAPI.createNote({ text });
  }
</script>
```

For `GET` and `DELETE`, pass an object containing path-parameter values and/or
query values. The named API helper puts path values in the URL and sends any
remaining values as query parameters. For `POST` and `PUT`, the object is sent
as a JSON body:

```js
await scratchAPI.greet({ name: "Ada" });       // GET /api/greet/Ada
await scratchAPI.search({ q: "hello" });       // GET /api/search?q=hello
await scratchAPI.createNote({ text: "Hello" }); // POST JSON body
```

The browser helper uses the backend port selected by `--backend-port`. Local
files under a project's `assets/` directory can be referenced by URLs such as
`/assets/logo.png`. The frontend server only serves the `.scf`, its generated
API helper, and files inside `assets/`; it does not expose backend source files.
The API enables local cross-origin requests for development.

## 3. A complete program

```text
project "Arrow Game"

var score = 0

sprite Player {
  var steps = 0

  when flag {
    set score to 0
    go_to 0, 0
    say "Use the arrow keys!" for 2
  }

  when key "right arrow" {
    move 10
    change steps by 1
    change score by 1
  }

  when message "check score" {
    if score >= 10 {
      say "You win!"
      broadcast "game over"
    } else {
      think "Keep going!"
    }
  }
}
```

This program creates one sprite with three scripts. The first runs when the
green flag is clicked, the second runs when the right-arrow key is pressed, and
the third responds to the `check score` broadcast. `score` is shared on the
Stage; `steps` belongs only to `Player`.

## 4. File layout and basic syntax

### Project declaration

```text
project "My Project"
```

Use one project declaration near the beginning of the file. It controls the
default output filename, not a title displayed inside Scratch. You can omit it;
then the compiler uses the `.sc` filename as the output name.

### Sprites and scripts

```text
sprite Player {
  when flag {
    say "Hello!"
  }
}
```

Sprite names may contain letters, numbers, underscores, spaces, and hyphens;
they are not quoted. You can define multiple sprites. If no sprite is declared,
the compiler creates a blank `Sprite1`.

### Sprite image assets

Put image files in [`assets/sprites/`](./assets/sprites/) and reference one
when declaring a sprite:

```text
sprite Player from "assets/sprites/player.svg" {
  when flag {
    show
  }
}
```

The asset path is relative to the `.sc` file, not to the folder where the
compiler command was run. For example, `examples/hello.sc` references the
repository sprite with `../assets/sprites/starter.svg`. If your `.sc` file is
in the repository root, use `assets/sprites/player.svg`.

SVG and PNG files are supported. Each declared sprite gets one costume from
its selected image; the costume name is the image filename without its
extension. PNG dimensions come from the image header. SVG dimensions come from
its `width` and `height`, or its `viewBox` when those attributes are missing.
If `from "..."` is omitted, the compiler makes a blue circle costume. You can
add more costumes in Scratch after importing the project.

Commands must be inside an event script. A sprite can have multiple scripts,
each starting with one of these event hats:

| Syntax | Scratch event |
| --- | --- |
| `when flag { ... }` | When green flag clicked |
| `when key "space" { ... }` | When the named key is pressed |
| `when clicked { ... }` | When this sprite is clicked |
| `when message "start" { ... }` | When the named broadcast is received |
| `when clone { ... }` | When this clone starts |

Use key names such as `"space"`, `"a"`, or `"right arrow"`. Broadcast names
must match exactly between `broadcast` and `when message`.

### Braces, lines, and comments

Braces group sprites, event scripts, and control blocks. Put one command on
each line and close every opened block with `}`. An `else` can follow the
closing brace on the same line or the next line:

```text
if score > 0 {
  say "Positive"
} else {
  say "Zero or less"
}
```

Indentation is for readability; braces determine the block structure. A `#`
starts a comment outside a quoted string:

```text
set score to score + 1 # add one point
say "A # inside quotes is text"
```

Text can use single or double quotes. Expressions follow familiar Python-style
operator precedence, but ScratchCode is not Python and only the expressions in
this guide are implemented.

## 5. Variables and lists

Declare shared variables and lists before the sprite declarations:

```text
var score = 0
list inventory
```

These are created on the Stage and can be used by every sprite. Declare
sprite-local variables and lists directly inside a sprite:

```text
sprite Player {
  var lives = 3
  list items

  when flag {
    set lives to 3
  }
}
```

A variable's initial value must be a number or quoted text. Lists start empty.
Use these commands:

```text
set score to 10
change score by 1
add "apple" to inventory
clear inventory
```

Only list addition and clearing are implemented as commands. The list reporters
`list_length("inventory")` and `list_contains("apple", "inventory")` can be
used in expressions.

## 6. Control blocks

### Conditions

```text
if score > 10 {
  say "High score!"
} else {
  say "Try again"
}
```

The `else` part is optional. Conditions can use comparisons, sensing reporters,
and boolean operators (`and`, `or`, `not`). Each `and` or `or` operator takes
two conditions; use parentheses to nest combinations, for example:

```text
if key_pressed("space") and (score > 0 or touching("edge")) {
  say "Condition met"
}
```

### Loops

```text
repeat 10 {
  move 5
}

repeat_until x > 100 {
  change_x 1
}

forever {
  if key_pressed("space") {
    turn 15
  }
}
```

`repeat` takes a count expression. `repeat_until` keeps running until its
condition becomes true. `forever` keeps running until Scratch stops the script
or project.

## 7. Commands

Expressions shown below can be numbers, text, variables, or supported
reporters, as appropriate.

### Motion

| ScratchCode | Effect |
| --- | --- |
| `move steps` | Move forward by the given steps |
| `turn degrees` | Turn clockwise by the given degrees |
| `point degrees` | Point in the given direction |
| `go_to x, y` | Go to an x/y position |
| `set_x x` / `set_y y` | Set one coordinate |
| `change_x amount` / `change_y amount` | Change one coordinate |

The Scratch stage is centered at `(0, 0)`. Positive x goes right; positive y
goes up. `turn` turns right; a negative value turns left.

### Looks and speech

| ScratchCode | Effect |
| --- | --- |
| `show` / `hide` | Show or hide the sprite |
| `set_size percent` | Set sprite size |
| `change_size amount` | Change sprite size |
| `next_costume` | Switch to the next costume |
| `switch_costume "name"` | Switch to a named costume |
| `switch_backdrop "name"` | Switch to a named backdrop |
| `say expression` / `think expression` | Show a speech or thought bubble |
| `say expression for seconds` | Show speech for a duration |
| `think expression for seconds` | Show a thought bubble for a duration |

The generated project starts with one costume and one backdrop. To use
additional costume or backdrop names, add those assets in Scratch after
importing the project.

### Events, sound, clones, and pen

```text
broadcast "start"
play_sound "beep"
clone
delete_clone
stop

pen_down
pen_up
clear
```

`broadcast` sends a message to matching `when message` scripts. `clone`
creates a clone of the current sprite; `delete_clone` deletes the current
clone. `stop` stops all scripts in the project.

The only sound generated by the compiler is named `beep`. `clear` with no
argument clears the pen drawing; `clear list_name` empties a list.

## 8. Expressions and reporters

### Values and operators

Supported values are numbers, quoted text, and declared variables. Supported
operators:

| Category | Operators |
| --- | --- |
| Arithmetic | `+`, `-`, `*`, `/`, `%` |
| Comparison | `==`, `!=`, `<`, `>`, `<=`, `>=` |
| Boolean | `and`, `or`, `not` |

For example:

```text
set score to score + 5
if lives > 0 and score != 100 {
  say "Still playing"
}
```

### Scratch reporters

| Reporter | Scratch value |
| --- | --- |
| `x`, `y` | Sprite coordinates |
| `direction` | Sprite direction |
| `size` | Sprite size |
| `timer` | Scratch timer |
| `answer` | Last answer to an ask block |
| `mouse_x`, `mouse_y` | Mouse coordinates |
| `mouse_down` | Whether the mouse button is down |
| `loudness` | Microphone loudness |

### Reporter functions

| Form | Meaning |
| --- | --- |
| `random(a, b)` | Random number between `a` and `b` |
| `key_pressed("space")` | Whether a key is pressed |
| `touching("edge")` | Whether the sprite touches the named target |
| `distance_to("mouse-pointer")` | Distance to the named target |
| `list_length("items")` | Number of items in a list |
| `list_contains(value, "items")` | Whether a list contains a value |
| `abs(n)`, `floor(n)`, `ceiling(n)` | Absolute value or rounding |
| `sqrt(n)`, `sin(n)`, `cos(n)`, `tan(n)` | Common math operations |
| `asin(n)`, `acos(n)`, `atan(n)`, `ln(n)`, `log(n)` | Inverse trig and logarithms |

`touching` and `distance_to` accept Scratch's target names, such as `"edge"`,
`"mouse-pointer"`, or a sprite name.

## 9. Errors and current limits

The compiler reports unsupported statements, unknown variables, invalid
expressions, and missing braces with a source line number. Fix the `.sc` source
and compile it again; compilation does not modify the source file.

ScratchCode does not yet support every Scratch block. In particular, it does
not yet support importing existing `.sb3` assets, custom costume/sound
declarations, procedures, broadcasts with data, editing/deleting list items by
index, glide, backdrop-click events, or the full Scratch extension set. The
generated stage and sprite assets are intentionally simple, and custom
costumes/backdrops must be added after importing into Scratch.

## 10. HTML and JavaScript browser targets

HTML and JavaScript use the same Scratch-style `.sc` syntax; the target only
changes how the browser project is packaged. For example, save this as
`game.sc`:

```text
project "Keyboard Explorer"
var steps = 0

sprite Explorer {
  when flag {
    set steps to 0
    go_to 0, 0
    say "Use the right arrow to move." for 2
  }

  when key "right arrow" {
    move 15
    change steps by 1
  }

  when key "space" {
    if steps >= 5 {
      say "You reached five steps!"
    } else {
      think "Keep moving!"
    }
  }
}
```

Compile the same source to either browser target:

```sh
./compile.sh game.sc --target html -o build/game.html
./compile.sh game.sc --target js -o build/game.js
```

You can also run `./compile.sh` without arguments and choose HTML or JavaScript
from the target menu. For a project outside the compiler repository, pass its
`.sc` path directly to the wrapper as described in the new-workspace section.

The browser runtime provides a 480 by 360 stage with Scratch-like centered
coordinates and a **Green flag** button. `when flag`, `when key`, `when
clicked`, and `when message` scripts run in the browser; `when clicked` responds
to clicking a visible sprite. `broadcast` starts matching message scripts.

The browser target supports the core commands described earlier, including
`if`/`else`, loops, `wait`, movement and position, speech/thought, show/hide,
size changes, variables, list add/clear, sensing, math and boolean operators,
and the generated `beep` sound. Useful browser reporters include
`key_pressed("space")`, `touching("edge")`, `distance_to("mouse-pointer")`,
`mouse_x`, `mouse_y`, and `mouse_down`. Sprite images are embedded in the
output, so the generated page or script does not need the original image files
at runtime.

### HTML output

The `.html` file is a complete page with its CSS and JavaScript included. Open
it directly in a modern browser; no separate server or JavaScript package is
needed for a basic project.

### JavaScript output

The `.js` file is a browser script, not a Node.js program. Include it in an
HTML page:

```html
<script src="game.js"></script>
```

When it loads, the script adds its own stage and styling. It uses an existing
`<main id="scratchcode">` element if present, or creates one in the page body.

Both browser targets are a practical subset rather than a full Scratch
implementation. They do not support pen drawing, clones, clone-start events,
backdrop switching, `answer` or `loudness` reporters, or custom sounds other
than `beep`. Each sprite has one costume; additional costumes and backdrops
must be added separately in Scratch.

## 11. Discord bot target

The Discord target uses the same simple `.sc` line and brace syntax, but a bot
file describes Discord handlers rather than Scratch sprite scripts. It needs
exactly one `bot` declaration and at least one supported event handler. A
`sprite` declaration is only an image attachment; it does not create a
Scratch sprite:

```text
bot "My Bot"

sprite Mascot from "../assets/sprites/bot_mascot.png" {
}

on message "!hello" {
  reply "Hello!"
  edit "This greeting was edited."
}

prefix "!"
command "hello" aliases "hi, hey" {
  reply "Hi {user}! You said: {args}"
  dm "I sent you a private greeting."
}

slash "ping" description "Replies with a mascot embed" {
  embed {
    title "Pong!"
    description "This embed was created from a .sc file."
    color "#5865F2"
    field "Status" "Online"
    image "Mascot"
  }
  reply_sprite "Mascot"
  edit "The mascot image was sent."
}

command "help" {
  reply "Choose an option:"
  button "rules" label "Rules" style "primary"
  select "topic" {
    option "Rules" value "rules"
    option "Roles" value "roles"
  }
}

on button "rules" {
  reply "Please read the server rules."
}

on select "topic" {
  reply "You selected {selection}."
}
```

`on message` matches the entire message text exactly. `slash` defines a
Discord slash command; names must be 1-32 lowercase letters, numbers, hyphens,
or underscores. Add an optional description after the name; without one, the
compiler creates a default description. `bot` supplies a startup label; create
and name the actual Discord application in Discord's Developer Portal.

Handler syntax at a glance:

| `.sc` statement | What it does |
| --- | --- |
| `on message "!hello" { ... }` | Runs when a non-bot message exactly matches the text |
| `prefix "!"` | Adds a prefix for commands |
| `command "hello" aliases "hi, hey" { ... }` | Runs a prefix command or one of its aliases |
| `slash "ping" description "Replies to ping" { ... }` | Creates a slash command and runs its handler |
| `reply "Hello!"` | Sends a text response |
| `reply_no_mention "Hello!"` | Replies without notifying mentioned users |
| `reply_sprite "Mascot"` | Attaches a declared PNG sprite |
| `embed { ... }` | Sends a Discord embed |
| `button "rules" label "Rules" style "primary"` | Adds a button to the handler's response |
| `select "topic" { ... }` | Adds a string select menu to the handler's response |
| `on button "rules" { ... }` | Handles clicks on the matching button |
| `on select "topic" { ... }` | Handles a selection from the matching menu |
| `edit "Updated text"` | Edits the most recent response from that handler |
| `delete_reply` | Deletes the latest bot reply in the current channel |
| `delete_trigger` | Deletes the message that triggered an `on message` handler |
| `pin_reply` / `unpin_reply` | Pins the latest bot reply, or unpins one pinned by this bot process |
| `create_channel "announcements"` | Creates a text channel |
| `delete_channel "old-news"` | Deletes one text channel with that exact name |
| `rename_channel "news"` | Renames the current text channel |
| `set_topic "Project updates"` | Sets the current text channel's topic |
| `timeout_member 600`, `kick_member`, `ban_member` | Moderates a selected member in a slash command |
| `react "👋"` | Adds a reaction to the message that triggered the handler |
| `on reaction "🔥" { ... }` | Runs when someone adds that reaction |
| `dm "Hello!"` | Sends a direct message to the person who triggered the handler |
| `dm_member "Hello!"` | DMs the member selected in a slash command |
| `add_role "Verified"`, `remove_role "Muted"` | Changes the triggering user's role in message, prefix, or reaction handlers; slash commands target the selected member |
| `on member_join "welcome" { ... }` | Sends a welcome response to the named text channel |

Handlers use fixed source-defined text with built-in placeholders; they do not
support general variables, conditions, arbitrary Discord events, or arbitrary
command code. Prefix commands can read command arguments with placeholders,
and moderation, role, and selected-member DM actions add a required `member`
selector to the slash command automatically.

Inside handlers, `reply "text"` sends a text response. `reply_sprite "Name"`
attaches the named sprite image. `edit "text"` edits the most recent response
sent by that handler; put it after a `reply`, `embed`, or `reply_sprite`.
Multiple replies are allowed, and `edit` affects the most recent one.

### Prefix commands, aliases, and arguments

Declare one or more prefixes at the top level, then add prefix command blocks.
Command names and aliases are case-insensitive; a command matches only the
first token after the configured prefix:

```text
bot "Helper Bot"
prefix "!"
prefix "?"

command "hello" aliases "hi, hey" {
  reply "Hi {user}! You said: {args}"
  dm "I sent you a private greeting, {user}."
}

command "repeat" aliases "echo" {
  reply_no_mention "{args}"
}
```

`!hello World` and `!hi World` run the same handler. A prefix can be 1-5
non-space characters. Prefix commands need at least one `prefix` declaration;
each command name and alias must be 1-32 letters, numbers, underscores, or
hyphens. Duplicate prefixes or command names/aliases are compile errors.

Prefix command arguments are split on spaces. Single- or double-quoted
arguments can contain spaces, and a backslash inside quotes escapes the next
character. For example, `!hello "Ada Lovelace"` has `{arg1}` equal to
`Ada Lovelace`. Use `{args}` for all parsed arguments joined with spaces,
`{raw_args}` for the original text after the command name, `{arg1}`, `{arg2}`,
and so on for individual arguments, and `{arg_count}` for the number of
arguments. Missing numbered arguments expand to an empty string.

`reply` preserves Discord's normal mention behavior. Use
`reply_no_mention "text"` when message content should not ping users or roles;
this sets `allowedMentions` to an empty parse list. `dm` sends a private
message to the person who ran the prefix command. It does not accept an
arbitrary user ID or mention as a recipient. Users may have DMs disabled, in
which case Discord rejects the send and the runtime logs the error.

Prefix commands can use the other message actions too, including embeds,
sprites, reactions, and permission-checked channel or message management.
`react` adds the reaction to the command message, and `delete_trigger` deletes
that command message (with the same Manage Messages checks as before).

### Delete, pin, and manage channels

These actions work in the server and require both the person invoking the
handler and the bot to have the matching Discord permission:

```text
on message "!remove-command" {
  delete_trigger
}

on message "!remove-last-reply" {
  delete_reply
}

on message "!post-rules" {
  reply "Please follow the server rules."
  pin_reply
}

on message "!unpin-rules" {
  unpin_reply
}

on message "!make-news" {
  create_channel "announcements"
  reply "Created the announcements channel."
}

on message "!rename-here" {
  rename_channel "project-news"
  set_topic "News and project updates"
  reply "Updated this text channel."
}

on message "!remove-old-news" {
  delete_channel "old-news"
  reply "Removed the old-news channel."
}
```

`delete_trigger` removes only the message that exactly matched the current
`on message` trigger. `delete_reply` deletes only the most recent message sent
by this bot in the current channel; the bot remembers one latest reply per
channel while it is running. `pin_reply` pins that latest bot reply.
`unpin_reply` unpins a bot reply pinned by this process in the current channel.
The remembered message references are cleared when the bot stops, so these
actions cannot target arbitrary message IDs.

`create_channel` creates a text channel. `delete_channel` requires exactly one
text channel with the given name; if there are zero or multiple matches, it
fails instead of guessing. `rename_channel` and `set_topic` act on the text
channel where the handler was invoked. Put channel and member changes before
any response in the handler; slash handlers must include a response after the
action.

| Action | Required permission for both the invoker and bot |
| --- | --- |
| `delete_reply`, `delete_trigger` | Manage Messages |
| `pin_reply`, `unpin_reply` | Pin Messages |
| `create_channel`, `delete_channel`, `rename_channel`, `set_topic` | Manage Channels |

No permission declaration is needed in the `.sc` source: the compiler adds
runtime checks for these actions. If either the invoker or the bot lacks the
required permission, the action is refused and the failure is reported.

### Member moderation

Member moderation actions are available only in slash handlers. They add a
required user option named `member` to the slash command; select the member in
Discord rather than placing an ID in the source:

```text
slash "timeout" description "Timeout a selected member" {
  timeout_member 600
  reply "The selected member was timed out for 10 minutes."
}

slash "kick" description "Kick a selected member" {
  kick_member
  reply "The selected member was kicked."
}

slash "ban" description "Ban a selected member" {
  ban_member
  reply "The selected member was banned."
}
```

`timeout_member` takes a duration in seconds from 1 to 2,419,200 (28 days).
Each slash command may contain only one moderation action. The invoker and bot
must both have **Moderate Members**, **Kick Members**, or **Ban Members** for
the corresponding action. Discord also enforces its role hierarchy: the bot
cannot timeout, kick, or ban a member whose highest role is equal to or above
the bot's.

### Reactions and direct messages

Use `react` in an `on message`, prefix command, or `on reaction` handler to add
a reaction to the message that triggered it. It requires both the person who
triggered the handler and the bot to have **Add Reactions** in that channel.

An `on reaction` handler matches the exact Unicode or custom emoji string:

```text
on reaction "🔥" {
  reply "Thanks for reacting, {user_mention}!"
}

on message "!hello" {
  react "👋"
  reply "Hello, {user}!"
  dm "I sent you a private greeting."
}
```

`dm` sends a private text message to the person who triggered the handler (or
to the joining member in an `on member_join` handler). It does not message an
arbitrary user. Discord may prevent a DM when the recipient's privacy settings
do not allow it; the bot logs that delivery error.

Use `dm_member` in a slash command when you want to message a selected member
instead of the person running the command:

```text
slash "private-welcome" description "Send a private welcome" {
  dm_member "Hi {member}, {user} sent you a private welcome."
  reply_no_mention "Sent the private message."
}
```

The compiler adds a required `member` selector. The bot only DMs that
slash-selected server member; it does not resolve arbitrary user IDs or
mentions. Discord privacy settings can still block delivery.

Reaction handlers ignore reactions from bots. The compiler enables the
reaction gateway intent and required partial message data when `on reaction`
is used.

### Welcome messages and roles

`on member_join` takes the exact name of one text channel. When someone joins,
the bot looks up that channel and sends the handler's `reply`, embed, or sprite
response there:

```text
on member_join "welcome" {
  reply "Welcome {member_mention} to {server}! You are member {member_count}."
  dm "Welcome to {server}, {member}!"
}
```

Each configured welcome channel name must identify exactly one text channel.
Welcome handlers can send replies and DMs, but cannot manage existing messages
or change server settings. The bot needs **View Channels** and **Send Messages**
in the welcome channel. Member-join events require the **Server Members Intent**
to be enabled for the application in Discord's Developer Portal; the compiler
adds the corresponding gateway intent automatically.

Use role actions in exact-message handlers, prefix commands, and reaction
handlers to add or remove a role from the person who triggered the event. In a
slash command, they target the selected `member` and add that required selector
automatically. You can apply multiple role actions in one handler:

```text
prefix "!"

command "verify" {
  add_role "Verified"
  reply "Added Verified to {user}."
}

on reaction "✅" {
  add_role "Verified"
  reply "Thanks for verifying, {user}!"
}

slash "verify" description "Assign the Verified role" {
  add_role "Verified"
  reply "Added Verified to {member}."
}

slash "remove-muted" description "Remove the Muted role" {
  remove_role "Muted"
  reply "Removed Muted from {member}."
}
```

The role name must match exactly one role in the server; `@everyone` is not
assignable. For message, prefix, and reaction handlers, the triggering user
and the bot both need **Manage Roles**; this keeps role grants restricted to
authorized moderators. Slash-command role changes also require **Manage Roles**
from both the invoker and the bot. Discord's role hierarchy still applies, so
the bot cannot change roles at or above its highest role. Role changes cannot
be combined with a moderation action in the same slash command.

### Built-in text placeholders

Use these placeholders inside `reply`, `reply_no_mention`, `edit`, `dm`, and
embed text fields:

| Placeholder | Value |
| --- | --- |
| `{user}` | Display name of the person who triggered the handler |
| `{user_mention}` | Mention of that person |
| `{user_id}` | Their Discord user ID |
| `{member}` | Selected slash-command member, or the event member when there is no selection |
| `{member_mention}` | Mention of that member |
| `{member_id}` | That member's Discord user ID |
| `{server}` | Server name |
| `{server_id}` | Server ID |
| `{member_count}` | Current server member count |
| `{channel}` | Channel name receiving the response |
| `{channel_id}` | Channel ID |

Prefix commands also support `{prefix}`, `{command}`, `{args}`, `{raw_args}`,
`{arg_count}`, and numbered `{arg1}`, `{arg2}`, etc. `{args}` joins parsed
arguments with spaces; `{raw_args}` preserves the original argument text.
Select-menu handlers also support `{selection}` for the first selected value
and `{selection_values}` for all selected values joined with commas.

For example, `{user}` is the staff member invoking a role slash command, while
`{member}` is the person selected in its `member` option. On message,
prefix-command, reaction, and member-join handlers, `{user}` and `{member}`
refer to the person who triggered the event.

Create an embed with an `embed` block:

```text
embed {
  title "Welcome"
  description "Welcome to {server}, {user}."
  color "#5865F2"
  author "ScratchCode"
  author_icon "https://example.com/author.png"
  field "Status" "Ready" inline
  field "Members" "{member_count}" inline
  footer "Requested by {user}"
  footer_icon "https://example.com/footer.png"
  timestamp
  url "https://example.com"
  image "Mascot"
  thumbnail "Mascot"
}
```

Supported embed properties are `title`, `description`, `color` (six-digit hex),
`author`, `author_icon`, `field "name" "value" [inline]`, `footer`,
`footer_icon`, `timestamp`, `url`, `image`, and `thumbnail`. Embed text such
as titles, descriptions, author/footer text, field names, and values expands
the normal user, server, and channel placeholders when the handler runs.
Icon properties must be HTTP(S) URLs and require their matching `author` or
`footer` text. `timestamp` uses the time the handler runs. Embeds need a title,
description, or at least one field. `image` and `thumbnail` refer to sprite
declarations. Sprite files used by Discord must be PNG; they are embedded into
the generated JavaScript, so the bot does not need the `.png` files at runtime.

### Buttons and select menus

Declare buttons and select menus inside a message, prefix, slash, or reaction
handler. The controls are attached to that handler's response. Each custom ID
must have one matching `on button` or `on select` handler:

```text
prefix "!"

command "help" {
  reply "Choose what you need:"
  button "rules" label "Read the rules" style "primary"
  button "roles" label "Role information" style "secondary"
  select "help-topic" {
    option "Rules" value "rules"
    option "Roles" value "roles"
    option "Contact staff" value "staff"
  }
}

on button "rules" {
  reply "Please read #server-rules."
}

on button "roles" {
  reply "Ask in #role-help for role information."
}

on select "help-topic" {
  reply "You selected {selection}."
}
```

Button styles are `primary`, `secondary`, `success`, and `danger`. Select menus
accept 1-25 `option "Label" value "value"` entries. Each response can contain
at most five buttons and select menus combined. Component IDs must be unique
across the bot, and option values must be unique within their menu. Every
component ID needs a matching interaction handler; each button/select handler
must send a reply, embed, or sprite response so Discord receives an
acknowledgment. A select interaction exposes its chosen values through
`{selection}` and `{selection_values}`. The bot must have **Send Messages**
permission to post a response.

Compile and prepare the runtime:

```sh
./compile.sh examples/discord_bot.sc --target discord -o bot.js
npm install discord.js@14
```

You can also choose **Discord bot** in the `compile.sh` menu. When building a
bot source from another workspace, pass that `.sc` file's path to the
compiler's `compile.sh` and add `--target discord`.

The bot runtime requires Node.js 18 or newer.

After compilation, ScratchCode asks `Run the Discord bot now? [y/N]`. Enter
`y` to start `node bot.js` immediately, or press Enter/answer `n` to keep the
generated file without starting it. If you choose yes, Node.js and a token in
`env.token` or the environment must be available. The bot runs in the foreground
until stopped.

Create a Discord application and bot, invite it with the `bot` and
`applications.commands` scopes, and grant it the permissions required by the
actions in your source:

- **View Channels** and **Send Messages** for normal bot replies.
- **Attach Files** for `reply_sprite`, and **Embed Links** for embeds.
- **Read Message History** for reaction handlers, **Add Reactions** for `react`,
  and **Manage Roles** for role changes.
- **Manage Messages** for message deletion, **Pin Messages** for pinning, and
  **Manage Channels** for channel creation/deletion/changes.
- **Moderate Members**, **Kick Members**, and/or **Ban Members** only if the
  corresponding member action is used.

The person invoking a permission-checked action must also have the matching
permission. Missing permissions are checked at runtime and reported; Discord's
role hierarchy and API restrictions still apply. If you use `on message`,
enable **Message Content Intent** in the Developer Portal. If you use
`on member_join`, enable **Server Members Intent** there as well.

Copy the example configuration and replace its placeholder values:

```sh
cp env.token.example env.token
```

`env.token` uses simple `NAME=value` lines. Lines beginning with `#` are
comments; matching single or double quotes around a value are optional. Do not
use shell substitutions or inline comments. Only the bot token is required:

- `DISCORD_TOKEN` (required): your bot token.
- `DISCORD_GUILD_ID` (optional; alias `GUILD_ID`): register slash commands in
  one server for faster development. Without it, commands are registered
  globally.
- `DISCORD_CLIENT_ID` (optional; alias `CLIENT_ID`): override the application
  ID used for registration. The bot discovers its application ID after login,
  so this is not needed for normal use.

Copy the example file, put your bot token in `DISCORD_TOKEN`, and leave the
optional values commented out if you do not need them. You do not need to look
up or enter a client ID or guild ID for a basic bot. Global slash commands can
take a while to appear in Discord; a guild ID is only a development shortcut.

The generated bot checks `env.token` in the current directory and near its
generated file. Set `SCRATCHCODE_ENV_FILE` to an explicit path if storing the
file elsewhere. Environment variables take precedence over values in the file.
For example, you can still set the token in your shell:

```sh
export DISCORD_TOKEN="your-bot-token"
node bot.js
```

In PowerShell, use `$env:DISCORD_TOKEN="your-bot-token"` before `node bot.js`.
Never put a real token in an `.sc` file or commit `env.token` to source control.
The compiler does not copy or embed this file or its values; the generated bot
loads it at runtime. The repository ignores `env.token` by default.

The Discord target handles exact text matches, configurable prefix commands
with aliases and parsed arguments, slash commands, reactions, member-join
welcome handlers, direct messages, built-in text placeholders, embeds, PNG
attachments, message/channel management, role changes, and the listed member
moderation actions. General variables, conditions, and other Discord events
are not supported.

Slash commands are source-defined. On startup, the bot replaces the
application's global or configured guild slash-command set with the declarations
in the `.sc` file. To create or edit a command, change its `slash` declaration or
description, recompile, and restart the bot. Commands created separately in
the Developer Portal will be removed unless they are also declared in the
source. Discord may take a while to display newly registered commands.

Run the compiler's tests from the repository folder:

```sh
python -m unittest discover -s tests -v
```
