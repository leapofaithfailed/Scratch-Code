# Example builds

Each target folder contains a `.sc` source file and the compiled output it
produces.

- `scratch/scratch.sc` creates a counter sprite. Click it to increase the
  score; reaching five shows a message. Import `scratch/Hello_Scratch.sb3`
  into Scratch.
- `html/html.sc` moves a sprite when you press the right arrow and responds to
  Space. Open `html/Hello_Scratch.html` in a browser.
- `js/js.sc` counts sprite clicks and shows a message after the third click.
  `js/Hello_Scratch.js` is a browser script that creates its own canvas.
- `discord/discord.sc` replies to `!hello` and registers a `/ping` command
  with an embed and mascot image. Run `discord/ScratchCode_Example_Bot.js` with
  Node.js after installing `discord.js@14` and configuring `env.token`.

The sources can be recompiled from the repository root:

```sh
python -m scratchcode "example build/scratch/scratch.sc" -o "example build/scratch/Hello_Scratch.sb3"
python -m scratchcode "example build/html/html.sc" --target html -o "example build/html/Hello_Scratch.html"
python -m scratchcode "example build/js/js.sc" --target js -o "example build/js/Hello_Scratch.js"
python -m scratchcode "example build/discord/discord.sc" --target discord -o "example build/discord/ScratchCode_Example_Bot.js"
```

The Discord example's image is stored in `discord/assets/` and embedded in its
generated JavaScript. No real credentials are included.
