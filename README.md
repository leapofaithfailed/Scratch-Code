# ScratchCode

ScratchCode is a small compiler for `.sc` files. It can build Scratch 3
projects (`.sb3`), browser projects (HTML or JavaScript), and simple Discord
bots (JavaScript with discord.js).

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

It will offer numbered choices for the source file and output type, then ask
where to save the result. Leave the path blank to use `build/target/`. For
scripting, you can still pass arguments directly:

```sh
./compile.sh examples/hello.sc -o game.sb3
```

Choose another output with `--target`:

```sh
./compile.sh examples/hello.sc --target html -o game.html
./compile.sh examples/hello.sc --target js -o game.js
./compile.sh examples/discord_bot.sc --target discord -o bot.js
```

The [`example build/`](./example%20build/) folder pairs `.sc` examples for each
target with their compiled output and instructions.

The HTML target is a self-contained browser game. The JS target is a browser
script with embedded sprite art and styling. The Discord target emits a
discord.js bot with source-defined slash commands, embeds, PNG sprite replies,
and response editing. After a Discord build, the compiler asks whether to run
the bot immediately.

For Discord credentials and command registration settings, copy
[`env.token.example`](./env.token.example) to `env.token` and fill in its
values. The generated bot reads this file when it starts; secrets are not
embedded in the generated JavaScript.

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
