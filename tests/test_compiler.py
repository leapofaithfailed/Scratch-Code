import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from scratchcode import cli
from scratchcode.compiler import CompileError, compile_file, compile_source


def _png_bytes():
    def chunk(name, data):
        return (
            struct.pack(">I", len(data)) + name + data
            + struct.pack(">I", zlib.crc32(name + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
        + chunk(b"IEND", b"")
    )


class CompilerTests(unittest.TestCase):
    def test_compiles_event_scripts_variables_and_control_flow(self):
        project, media = compile_source(
            'project "Test"\n'
            'var score = 0\n'
            'sprite Player {\n'
            '  when flag {\n'
            '    set score to 0\n'
            '    repeat 3 {\n'
            '      change score by 1\n'
            '    }\n'
            '    if score >= 3 {\n'
            '      broadcast "done"\n'
            '    } else {\n'
            '      wait 1\n'
            '    }\n'
            '  }\n'
            '  when message "done" {\n'
            '    say "Finished"\n'
            '  }\n'
            '}\n'
        )

        stage, sprite = project["targets"]
        self.assertIn("score", stage["variables"])
        self.assertEqual(len(media), 3)
        hats = [b for b in sprite["blocks"].values() if b["opcode"] == "event_whenflagclicked"]
        self.assertEqual(len(hats), 1)
        blocks = list(sprite["blocks"].values())
        self.assertIn("control_repeat", [b["opcode"] for b in blocks])
        self.assertIn("control_if_else", [b["opcode"] for b in blocks])
        self.assertTrue(all("id" not in b for b in blocks))
        self.assertTrue(all(b["parent"] in sprite["blocks"] or b["parent"] is None for b in blocks))
        self.assertEqual(set(sprite["broadcasts"]), {"done"})

    def test_writes_importable_sb3_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "game.sc"
            output = root / "manual.sb3"
            asset_dir = root / "assets" / "sprites"
            asset_dir.mkdir(parents=True)
            sprite_asset = b'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"></svg>'
            (asset_dir / "cat.svg").write_bytes(sprite_asset)
            source.write_text(
                'project "My Game"\n'
                'sprite Cat from "assets/sprites/cat.svg" {\n'
                '  when flag {\n    move 10\n  }\n}\n',
                encoding="utf-8",
            )
            previous_directory = Path.cwd()
            try:
                os.chdir(root)
                default_output = compile_file(source)
                self.assertEqual(default_output, root / "build" / "target" / "My_Game.sb3")
                self.assertEqual((root / "build" / "assets" / "cat.svg").read_bytes(), sprite_asset)
                self.assertEqual(
                    {path.name for path in (root / "build").iterdir()},
                    {"target", "assets"},
                )
                compile_file(source, output)
            finally:
                os.chdir(previous_directory)
            with zipfile.ZipFile(output) as archive:
                project = json.loads(archive.read("project.json"))
                self.assertEqual([target["name"] for target in project["targets"]], ["Stage", "Cat"])
                for target in project["targets"]:
                    for asset in target["costumes"] + target["sounds"]:
                        self.assertIn(asset["md5ext"], archive.namelist())

    def test_reports_malformed_source(self):
        with self.assertRaisesRegex(CompileError, "line 2"):
            compile_source("sprite Cat {\n  move\n}\n")

    def test_compiles_list_sound_and_pen_blocks(self):
        project, _ = compile_source(
            "list items\n"
            "sprite Cat {\n"
            "  when flag {\n"
            '    add "apple" to items\n'
            "    clear items\n"
            '    play_sound "beep"\n'
            "    pen_down\n"
            "    clear\n"
            "    pen_up\n"
            "  }\n"
            "}\n"
        )
        self.assertEqual(project["extensions"], ["pen"])
        opcodes = {block["opcode"] for block in project["targets"][1]["blocks"].values()}
        self.assertTrue({"data_addtolist", "data_deletealloflist", "sound_play",
                         "pen_penDown", "pen_clear", "pen_penUp"}.issubset(opcodes))

    def test_compiles_timed_speech_clone_hat_and_negative_defaults(self):
        project, _ = compile_source(
            "sprite Cat {\n"
            "  var lives = -2\n"
            "  when flag {\n"
            '    say "Ready" for 1\n'
            "  }\n"
            "  when clone {\n"
            "    delete_clone\n"
            "  }\n"
            "}\n"
        )
        sprite = project["targets"][1]
        self.assertEqual(sprite["variables"]["lives"], ["lives", -2])
        opcodes = {block["opcode"] for block in sprite["blocks"].values()}
        self.assertTrue({"looks_sayforsecs", "control_start_as_clone",
                         "control_delete_this_clone"}.issubset(opcodes))

    def test_includes_custom_svg_and_png_sprite_assets(self):
        png = _png_bytes()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sprites = root / "assets" / "sprites"
            sprites.mkdir(parents=True)
            svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"></svg>'
            (sprites / "hero.svg").write_bytes(svg)
            (sprites / "pixel.png").write_bytes(png)
            source = root / "game.sc"
            source.write_text(
                'sprite Hero from "assets/sprites/hero.svg" {\n'
                '  when flag {\n    show\n  }\n}\n'
                'sprite Pixel from "assets/sprites/pixel.png" {\n'
                '  when flag {\n    show\n  }\n}\n',
                encoding="utf-8",
            )
            output = compile_file(source, root / "game.sb3")
            with zipfile.ZipFile(output) as archive:
                project = json.loads(archive.read("project.json"))
                hero, pixel = project["targets"][1:]
                hero_costume = hero["costumes"][0]
                pixel_costume = pixel["costumes"][0]
                self.assertEqual((hero_costume["name"], hero_costume["dataFormat"]), ("hero", "svg"))
                self.assertEqual((pixel_costume["name"], pixel_costume["dataFormat"]), ("pixel", "png"))
                self.assertEqual(hero_costume["rotationCenterX"], 40)
                self.assertEqual(hero_costume["rotationCenterY"], 30)
                self.assertEqual(archive.read(hero_costume["md5ext"]), svg)
                self.assertEqual(archive.read(pixel_costume["md5ext"]), png)

    def test_compiles_browser_html_and_javascript_with_embedded_sprites(self):
        source = Path(__file__).parent.parent / "examples" / "hello.sc"
        with tempfile.TemporaryDirectory() as directory:
            html_path = compile_file(source, Path(directory) / "game.html", target="html")
            js_path = compile_file(source, Path(directory) / "game.js", target="js")
            html = html_path.read_text(encoding="utf-8")
            js = js_path.read_text(encoding="utf-8")

        self.assertIn("<style>", html)
        self.assertIn("<canvas", html)
        self.assertIn("<script>", html)
        self.assertIn("data:image/svg+xml;base64,", html)
        self.assertIn("data:image/svg+xml;base64,", js)
        self.assertIn("Green flag", js)

    def test_compiles_discord_message_and_slash_handlers_without_credentials(self):
        source = (
            'bot "Test Bot"\n'
            'sprite Mascot from "assets/sprites/mascot.png" {\n'
            '}\n'
            'on message "!hello" {\n'
            '  reply "Hello there!"\n'
            '  edit "Edited hello"\n'
            '}\n'
            'slash "ping" description "Reply with a mascot" {\n'
            '  embed {\n'
            '    title "Pong!"\n'
            '    description "An embed"\n'
            '    color "#5865F2"\n'
            '    field "State" "Ready"\n'
            '    image "Mascot"\n'
            '  }\n'
            '  reply_sprite "Mascot"\n'
            '  edit "Sent the mascot"\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "bot.sc"
            output_path = Path(directory) / "bot.js"
            asset = Path(directory) / "assets" / "sprites"
            asset.mkdir(parents=True)
            (asset / "mascot.png").write_bytes(_png_bytes())
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            generated = output_path.read_text(encoding="utf-8")

        self.assertIn("message.content", generated)
        self.assertIn("SlashCommandBuilder", generated)
        self.assertIn("applicationCommands", generated)
        self.assertIn("message.reply", generated)
        self.assertIn("EmbedBuilder", generated)
        self.assertIn("AttachmentBuilder", generated)
        self.assertIn("sentMessage.edit", generated)
        self.assertIn("interaction.followUp", generated)
        self.assertIn('setImage("attachment://Mascot.png")', generated)
        self.assertIn("embed.addFields", generated)
        self.assertIn("Buffer.from", generated)
        self.assertIn("new Map", generated)
        self.assertIn("env.token", generated)
        self.assertIn("process.env.DISCORD_CLIENT_ID", generated)
        self.assertIn("process.env.DISCORD_GUILD_ID", generated)
        self.assertIn("ready.application.id", generated)
        self.assertIn("Routes.applicationGuildCommands", generated)
        self.assertIn("process.env.DISCORD_TOKEN", generated)
        self.assertNotIn("DISCORD_TOKEN=", generated)

    def test_discord_prefix_commands_support_aliases_arguments_and_dm_actions(self):
        source = (
            'bot "Prefix Bot"\n'
            'prefix "!"\n'
            'prefix "?"\n'
            'command "hello" aliases "hi, hey" {\n'
            '  reply "Hi {user}, {arg1}. All: {args}; raw: {raw_args}; count: {arg_count}."\n'
            '  dm "Private message for {args}."\n'
            '  react "👋"\n'
            '}\n'
            'slash "whisper" description "DM a selected member" {\n'
            '  dm_member "Hello {member}, from {user}."\n'
            '  reply_no_mention "Sent a DM to {member_mention}."\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "prefix_bot.sc"
            output_path = Path(directory) / "prefix_bot.js"
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            generated = output_path.read_text(encoding="utf-8")

        self.assertIn('const prefixes=["!","?"]', generated)
        self.assertIn('["hello",async (message,parsed)', generated)
        self.assertIn('["hi",async (message,parsed)', generated)
        self.assertIn('["hey",async (message,parsed)', generated)
        self.assertIn("function parsePrefixCommand(content)", generated)
        self.assertIn("context.prefixArgs=parsed.args", generated)
        self.assertIn('await user.send(renderText("Private message for {args}."', generated)
        self.assertIn('await selectedMember.send(renderText("Hello {member}, from {user}."', generated)
        self.assertIn("allowedMentions:{parse:[]}", generated)
        self.assertIn("PermissionFlagsBits.AddReactions", generated)
        self.assertIn('setDescription("Member to send a direct message to")', generated)

    def test_discord_prefix_commands_require_valid_unique_prefixes_and_names(self):
        invalid_sources = (
            'bot "Test"\ncommand "hello" {\n  reply "Hi."\n}\n',
            'bot "Test"\nprefix "!"\nprefix "!"\ncommand "hello" {\n  reply "Hi."\n}\n',
            'bot "Test"\nprefix "!"\ncommand "hello" aliases "HELLO" {\n  reply "Hi."\n}\n',
            'bot "Test"\nprefix "too long"\ncommand "hello" {\n  reply "Hi."\n}\n',
            'bot "Test"\nprefix "!"\ncommand "bad name" {\n  reply "Hi."\n}\n',
            'bot "Test"\non message "!dm" {\n  dm_member "Hello."\n}\n',
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "invalid.sc"
            for source in invalid_sources:
                source_path.write_text(source, encoding="utf-8")
                with self.assertRaises(CompileError):
                    compile_file(source_path, Path(directory) / "invalid.js", target="discord")

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for prefix runtime test")
    def test_discord_prefix_command_parses_alias_arguments_and_sends_dm(self):
        source = (
            'bot "Prefix Bot"\n'
            'prefix "!"\n'
            'command "hello" aliases "hi" {\n'
            '  add_role "Verified"\n'
            '  reply "Hi {user}, {arg1}; all={args}; raw={raw_args}; count={arg_count}."\n'
            '  reply_no_mention "{user_mention}"\n'
            '  dm "Private {arg2}."\n'
            '  react "👋"\n'
            '}\n'
            'on message "!join" {\n'
            '  add_role "Verified"\n'
            '  reply "Welcome!"\n'
            '}\n'
            'on reaction "🔥" {\n'
            '  add_role "Verified"\n'
            '  remove_role "Muted"\n'
            '  reply "Role updated."\n'
            '}\n'
        )
        discord_stub = r'''
const Events={ClientReady:"ready",MessageCreate:"messageCreate",MessageReactionAdd:"messageReactionAdd"};
const GatewayIntentBits={Guilds:1,GuildMessages:2,MessageContent:4};
const PermissionFlagsBits={SendMessages:1,AttachFiles:2,EmbedLinks:4,AddReactions:8,ManageRoles:16};
class Client {
  constructor(){this.handlers={};this.user={id:"bot",tag:"TestBot"};}
  on(name,callback){(this.handlers[name]??=[]).push(callback);}
  once(name,callback){(this.handlers[name]??=[]).push(callback);}
  login(token){
    if(token!=="fake-token")throw new Error("Missing token");
    const permissions={has:()=>true};
    const botMember={permissions};
    const member={roles:{
      add:async role=>console.log("ROLE_ADD:"+role.name),
      remove:async role=>console.log("ROLE_REMOVE:"+role.name)}};
    const author={id:"user",username:"Tester",globalName:"Tester",bot:false,
      send:async text=>console.log("DM:"+text)};
    const channel={id:"channel",name:"general",permissionsFor:()=>permissions,
      send:async()=>({}),};
    const guild={id:"guild",name:"Test Server",memberCount:1,
      members:{cache:new Map([["user",{displayName:"Tester"}]]),
        fetch:async id=>id==="bot"?botMember:member},
      roles:{fetch:async()=>new Map([
        ["verified",{id:"verified",name:"Verified"}],
        ["muted",{id:"muted",name:"Muted"}]])}};
    const message={content:'!hi "Ada Lovelace" second',author,channel,guild,
      channelId:"channel",client:this,      reply:async value=>console.log("REPLY:"+(
        typeof value==="string"?value:JSON.stringify(value))),
      react:async emoji=>console.log("REACTION:"+emoji)};
    const reaction={partial:false,message,emoji:{toString:()=>"🔥"}};
    setImmediate(async()=>{
      for(const callback of this.handlers[Events.MessageCreate]||[])await callback(message);
      message.content="!join";
      for(const callback of this.handlers[Events.MessageCreate]||[])await callback(message);
      for(const callback of this.handlers[Events.MessageReactionAdd]||[])await callback(reaction,author);
    });
    return Promise.resolve();
  }
}
module.exports={AttachmentBuilder:class{},ChannelType:{GuildText:0},Client,
  EmbedBuilder:class{},Events,GatewayIntentBits,Partials:{Message:1,Channel:2,Reaction:3},PermissionFlagsBits,
  REST:class{},Routes:{},SlashCommandBuilder:class{}};
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "node_modules" / "discord.js"
            package.mkdir(parents=True)
            (package / "index.js").write_text(discord_stub, encoding="utf-8")
            (root / "env.token").write_text("DISCORD_TOKEN=fake-token\n", encoding="utf-8")
            source_path = root / "prefix.sc"
            output_path = root / "prefix.js"
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            result = subprocess.run(
                ["node", str(output_path)],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            'REPLY:Hi Tester, Ada Lovelace; all=Ada Lovelace second; '
            'raw="Ada Lovelace" second; count=2.',
            result.stdout,
        )
        self.assertIn(
            'REPLY:{"content":"<@user>","allowedMentions":{"parse":[]}}',
            result.stdout,
        )
        self.assertIn("DM:Private second.", result.stdout)
        self.assertIn("REACTION:👋", result.stdout)
        self.assertIn("ROLE_ADD:Verified", result.stdout)
        self.assertIn("ROLE_REMOVE:Muted", result.stdout)

    def test_discord_embeds_support_dynamic_fields_icons_inline_and_timestamp(self):
        source = (
            'bot "Embed Bot"\n'
            'prefix "!"\n'
            'command "server" aliases "si, serverinfo" {\n'
            '  embed {\n'
            '    title "Server Info!"\n'
            '    description "Details for {server}."\n'
            '    color "#00008B"\n'
            '    author "Server {server}"\n'
            '    author_icon "https://example.com/author.png"\n'
            '    field "Server ID" "{server_id}" inline\n'
            '    field "Members" "{member_count}" inline\n'
            '    footer "Requested by {user}"\n'
            '    footer_icon "https://example.com/footer.png"\n'
            '    timestamp\n'
            '  }\n'
            '}\n'
            'command "membercount" aliases "mc" {\n'
            '  embed {\n'
            '    title "Member Count"\n'
            '    description "{server} has {member_count} members."\n'
            '    field "Members" "{member_count}" inline\n'
            '  }\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "embeds.sc"
            output_path = Path(directory) / "embeds.js"
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            generated = output_path.read_text(encoding="utf-8")
            if shutil.which("node"):
                subprocess.run(["node", "--check", str(output_path)], check=True)

        for expected in (
            'embed.setTitle(renderText("Server Info!",context,user))',
            'embed.setDescription(renderText("Details for {server}.",context,user))',
            'name:renderText("Server ID",context,user),value:renderText("{server_id}",context,user),inline:true',
            'embed.setAuthor({name:renderText("Server {server}",context,user),iconURL:renderText("https://example.com/author.png",context,user)})',
            'embed.setFooter({text:renderText("Requested by {user}",context,user),iconURL:renderText("https://example.com/footer.png",context,user)})',
            "embed.setTimestamp()",
            'embed.setDescription(renderText("{server} has {member_count} members.",context,user))',
        ):
            self.assertIn(expected, generated)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for component runtime test")
    def test_discord_buttons_and_select_menus_dispatch_interactions(self):
        source = (
            'bot "Components Bot"\n'
            'prefix "!"\n'
            'command "panel" {\n'
            '  reply "Choose an option:"\n'
            '  button "rules" label "Rules" style "success"\n'
            '  select "topic" {\n'
            '    option "Rules" value "rules"\n'
            '    option "Roles" value "roles"\n'
            '  }\n'
            '}\n'
            'on button "rules" {\n'
            '  reply "Button clicked by {user}."\n'
            '}\n'
            'on select "topic" {\n'
            '  reply "Selected {selection} ({selection_values})."\n'
            '}\n'
        )
        discord_stub = r'''
const Events={ClientReady:"ready",MessageCreate:"messageCreate",InteractionCreate:"interactionCreate"};
const GatewayIntentBits={Guilds:1,GuildMessages:2,MessageContent:4};
const PermissionFlagsBits={SendMessages:1,AttachFiles:2,EmbedLinks:4};
const ButtonStyle={Primary:1,Secondary:2,Success:3,Danger:4};
class ActionRowBuilder{constructor(){this.components=[];}addComponents(...items){this.components.push(...items);return this;}}
class ButtonBuilder{
  setCustomId(value){this.customId=value;return this;}
  setLabel(value){this.label=value;return this;}
  setStyle(value){this.style=value;return this;}
}
class StringSelectMenuBuilder{
  setCustomId(value){this.customId=value;return this;}
  addOptions(...items){this.options=(this.options||[]).concat(items);return this;}
}
class StringSelectMenuOptionBuilder{
  setLabel(value){this.label=value;return this;}
  setValue(value){this.value=value;return this;}
}
class Client{
  constructor(){this.handlers={};this.user={id:"bot",tag:"Bot"};}
  on(name,callback){(this.handlers[name]??=[]).push(callback);}
  once(name,callback){(this.handlers[name]??=[]).push(callback);}
  login(token){
    if(token!=="fake-token")throw new Error("Missing token");
    const permissions={has:()=>true};
    const author={id:"user",username:"Tester",globalName:"Tester",bot:false};
    const guild={id:"guild",name:"Test Server",memberCount:1,
      members:{cache:new Map(),fetch:async()=>({permissions})}};
    const channel={id:"channel",name:"general",permissionsFor:()=>permissions};
    const message={content:"!panel",author,guild,channel,channelId:"channel",client:this,
      reply:async payload=>{console.log("POST:"+JSON.stringify(payload));return {edit:async()=>({})};}};
    const makeInteraction=(kind,id,values=[])=>({
      customId:id,values,user:author,guild,channel,channelId:"channel",client:this,
      replied:false,deferred:false,
      isChatInputCommand:()=>false,isButton:()=>kind==="button",
      isStringSelectMenu:()=>kind==="select",
      reply:async payload=>{console.log("INTERACTION:"+payload);},
      fetchReply:async()=>({edit:async()=>({})}),
      followUp:async payload=>console.log("FOLLOWUP:"+payload)
    });
    setImmediate(async()=>{
      for(const callback of this.handlers[Events.ClientReady]||[])
        await callback({user:this.user,application:{id:"app"}});
      for(const callback of this.handlers[Events.MessageCreate]||[])await callback(message);
      for(const interaction of [makeInteraction("button","rules"),makeInteraction("select","topic",["roles","rules"])])
        for(const callback of this.handlers[Events.InteractionCreate]||[])await callback(interaction);
    });
    return Promise.resolve();
  }
}
module.exports={ActionRowBuilder,AttachmentBuilder:class{},ButtonBuilder,ButtonStyle,
  ChannelType:{GuildText:0},Client,EmbedBuilder:class{},Events,GatewayIntentBits,
  PermissionFlagsBits,Partials:{},REST:class{},Routes:{},
  SlashCommandBuilder:class{},StringSelectMenuBuilder,StringSelectMenuOptionBuilder};
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "node_modules" / "discord.js"
            package.mkdir(parents=True)
            (package / "index.js").write_text(discord_stub, encoding="utf-8")
            (root / "env.token").write_text("DISCORD_TOKEN=fake-token\n", encoding="utf-8")
            source_path = root / "components.sc"
            output_path = root / "components.js"
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            result = subprocess.run(
                ["node", str(output_path)],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"content":"Choose an option:"', result.stdout)
        self.assertIn('"customId":"rules","label":"Rules","style":3', result.stdout)
        self.assertIn('"customId":"topic","options"', result.stdout)
        self.assertIn("INTERACTION:Button clicked by Tester.", result.stdout)
        self.assertIn("INTERACTION:Selected roles (roles, rules).", result.stdout)

    def test_discord_component_ids_need_matching_handlers(self):
        invalid_sources = (
            'bot "Test"\nprefix "!"\ncommand "panel" {\n'
            '  reply "Click."\n  button "ok" label "Okay"\n}\n',
            'bot "Test"\nprefix "!"\ncommand "panel" {\n'
            '  reply "Choose."\n  select "topic" {\n'
            '    option "One" value "one"\n  }\n}\n'
            'on button "topic" {\n  reply "Wrong component type."\n}\n',
            'bot "Test"\nprefix "!"\ncommand "panel" {\n'
            '  reply "Choose."\n  select "topic" {\n  }\n}\n'
            'on select "topic" {\n  reply "No options."\n}\n',
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "invalid_components.sc"
            for source in invalid_sources:
                source_path.write_text(source, encoding="utf-8")
                with self.assertRaises(CompileError):
                    compile_file(
                        source_path,
                        Path(directory) / "invalid_components.js",
                        target="discord",
                    )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for token-only slash test")
    def test_discord_slash_registration_needs_only_the_bot_token(self):
        source = (
            'bot "Token Only"\n'
            'slash "ping" description "Ping the bot" {\n'
            '  reply "Pong."\n'
            '}\n'
        )
        discord_stub = r'''
const Events={ClientReady:"ready"};
const GatewayIntentBits={Guilds:1};
const PermissionFlagsBits={SendMessages:1,AttachFiles:2,EmbedLinks:4};
class Client {
  constructor(){this.handlers={};this.user={id:"bot",tag:"TestBot"};}
  once(name,callback){(this.handlers[name]??=[]).push(callback);}
  on(){}
  login(token){
    if(token!=="fake-token")throw new Error("Missing token");
    setImmediate(async()=>{
      for(const callback of this.handlers[Events.ClientReady]||[])
        await callback({user:this.user,application:{id:"application-from-token"}});
    });
    return Promise.resolve();
  }
}
class SlashCommandBuilder {
  setName(name){this.name=name;return this;}
  setDescription(description){this.description=description;return this;}
  toJSON(){return {name:this.name,description:this.description};}
}
class REST {
  setToken(token){if(token!=="fake-token")throw new Error("Missing token");return this;}
  async put(route,{body}){console.log("REGISTER:"+route+":"+body.length);}
}
module.exports={AttachmentBuilder:class{},ChannelType:{GuildText:0},Client,
  EmbedBuilder:class{},Events,GatewayIntentBits,PermissionFlagsBits,REST,
  Routes:{applicationCommands:id=>"global:"+id,
    applicationGuildCommands:(id,guild)=>"guild:"+id+":"+guild},
  SlashCommandBuilder};
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "node_modules" / "discord.js"
            package.mkdir(parents=True)
            (package / "index.js").write_text(discord_stub, encoding="utf-8")
            (root / "env.token").write_text("DISCORD_TOKEN=fake-token\n", encoding="utf-8")
            source_path = root / "token_only.sc"
            output_path = root / "token_only.js"
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            result = subprocess.run(
                ["node", str(output_path)],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("REGISTER:global:application-from-token:1", result.stdout)

    def test_discord_management_actions_check_permissions_and_add_member_options(self):
        source = (
            'bot "Mod Bot"\n'
            'on message "!clean" {\n'
            '  reply "Cleaning up."\n'
            '  pin_reply\n'
            '  unpin_reply\n'
            '  delete_reply\n'
            '  delete_trigger\n'
            '}\n'
            'on message "!channels" {\n'
            '  create_channel "announcements"\n'
            '  delete_channel "old-announcements"\n'
            '  rename_channel "new-name"\n'
            '  set_topic "Project updates"\n'
            '}\n'
            'slash "timeout" description "Timeout a selected member" {\n'
            '  timeout_member 600\n'
            '  reply "Timeout applied."\n'
            '}\n'
            'slash "kick" description "Kick a selected member" {\n'
            '  kick_member\n'
            '  reply "Member kicked."\n'
            '}\n'
            'slash "ban" description "Ban a selected member" {\n'
            '  ban_member\n'
            '  reply "Member banned."\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "mod_bot.sc"
            output_path = Path(directory) / "mod_bot.js"
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            generated = output_path.read_text(encoding="utf-8")

        for permission in (
            "ManageMessages", "PinMessages", "ManageChannels",
            "ModerateMembers", "KickMembers", "BanMembers",
        ):
            self.assertIn(f"PermissionFlagsBits.{permission}", generated)
        self.assertIn("requireGuildPermission", generated)
        self.assertIn("actorPermissions?.has(permission)", generated)
        self.assertIn("botPermissions?.has(permission)", generated)
        self.assertIn("await message.delete()", generated)
        self.assertIn("await targetMessage.delete()", generated)
        self.assertIn("context.guild.channels.create", generated)
        self.assertIn("Expected exactly one text channel named", generated)
        self.assertIn('addUserOption(option=>option.setName("member")', generated)
        self.assertIn('interaction.options.getMember("member")', generated)
        self.assertIn("selectedMember.timeout(600000", generated)
        self.assertIn("selectedMember.kick(", generated)
        self.assertIn("selectedMember.ban(", generated)

    def test_discord_reactions_dms_roles_welcome_events_and_placeholders(self):
        source = (
            'bot "Extended Bot"\n'
            'on message "!hello" {\n'
            '  react "👋"\n'
            '  reply "Hello, {user}!"\n'
            '  dm "Thanks, {user}."\n'
            '}\n'
            'on reaction "🔥" {\n'
            '  add_role "Verified"\n'
            '  reply "Thanks, {user_mention}!"\n'
            '}\n'
            'on member_join "welcome" {\n'
            '  reply "Welcome {member_mention} to {server}; member {member_count}."\n'
            '  dm "Welcome, {member}!"\n'
            '}\n'
            'slash "verify" description "Assign a member role" {\n'
            '  add_role "Verified"\n'
            '  add_role "Member"\n'
            '  reply "Assigned Verified to {member}."\n'
            '}\n'
            'slash "unverify" description "Remove a member role" {\n'
            '  remove_role "Verified"\n'
            '  reply "Removed Verified from {member}."\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "extended_bot.sc"
            output_path = Path(directory) / "extended_bot.js"
            source_path.write_text(source, encoding="utf-8")
            compile_file(source_path, output_path, target="discord")
            generated = output_path.read_text(encoding="utf-8")

        for expected in (
            "Events.MessageReactionAdd",
            "Events.GuildMemberAdd",
            "GatewayIntentBits.GuildMessageReactions",
            "GatewayIntentBits.GuildMembers",
            "Partials.Reaction",
            "PermissionFlagsBits.AddReactions",
            "PermissionFlagsBits.ManageRoles",
            "selectedMember.roles.add(",
            "selectedMember.roles.remove(",
            "context.guild.members.fetch(user.id)",
            "ScratchCode event role action",
            'user.send(renderText("Welcome, {member}!"',
            "Expected exactly one assignable role named Verified",
            "{member_mention}",
            "{member_count}",
        ):
            self.assertIn(expected, generated)

    def test_discord_new_actions_are_limited_to_supported_handlers(self):
        invalid_sources = (
            'bot "Test"\non member_join "welcome" {\n  add_role "Member"\n}\n',
            'bot "Test"\nslash "react" description "React to a message" {\n  react "👋"\n  reply "Done."\n}\n',
            'bot "Test"\non member_join "welcome" {\n  delete_trigger\n}\n',
            'bot "Test"\nslash "mix" description "Change a role and moderate" {\n  add_role "Member"\n  kick_member\n  reply "Done."\n}\n',
            'bot "Test"\non member_join "welcome" {\n  reply "Welcome!"\n}\non member_join "welcome" {\n  reply "Again!"\n}\n',
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "invalid.sc"
            for source in invalid_sources:
                source_path.write_text(source, encoding="utf-8")
                with self.assertRaises(CompileError):
                    compile_file(source_path, Path(directory) / "invalid.js", target="discord")

    def test_discord_member_moderation_requires_slash_and_valid_timeout(self):
        invalid_sources = (
            'bot "Test"\non message "!kick" {\n  kick_member\n}\n',
            'bot "Test"\nslash "timeout" description "Timeout" {\n  timeout_member 0\n  reply "Done."\n}\n',
            'bot "Test"\nslash "double" description "Double action" {\n  kick_member\n  ban_member\n  reply "Done."\n}\n',
            'bot "Test"\nslash "remove" description "Remove trigger" {\n  delete_trigger\n  reply "Done."\n}\n',
            'bot "Test"\nslash "channel" description "Create channel" {\n  reply "Creating."\n  create_channel "new-channel"\n}\n',
        )
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "invalid.sc"
            for source in invalid_sources:
                source_path.write_text(source, encoding="utf-8")
                with self.assertRaises(CompileError):
                    compile_file(source_path, Path(directory) / "invalid.js", target="discord")

    def test_discord_cli_can_run_compiled_bot_after_confirmation(self):
        output = Path("bot.js")
        with (
            mock.patch.object(cli, "compile_file", return_value=output),
            mock.patch.object(cli, "_ask_run_bot", return_value=True),
            mock.patch.object(cli.shutil, "which", return_value="/usr/bin/node"),
            mock.patch.object(cli.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run,
            mock.patch.dict("os.environ", {"DISCORD_TOKEN": "test-token"}),
            redirect_stdout(StringIO()),
        ):
            result = cli.main(["bot.sc", "--target", "discord"])
        self.assertEqual(result, 0)
        run.assert_called_once_with(["/usr/bin/node", "bot.js"], check=False)

    def test_discord_cli_propagates_runtime_failure_if_run_is_confirmed(self):
        with (
            mock.patch.object(cli, "compile_file", return_value=Path("bot.js")),
            mock.patch.object(cli, "_ask_run_bot", return_value=True),
            mock.patch.object(cli.shutil, "which", return_value="/usr/bin/node"),
            mock.patch.object(cli.subprocess, "run", return_value=SimpleNamespace(returncode=1)) as run,
            mock.patch.dict("os.environ", {"DISCORD_TOKEN": ""}),
            redirect_stdout(StringIO()),
        ):
            result = cli.main(["bot.sc", "--target", "discord"])
        self.assertEqual(result, 1)
        run.assert_called_once_with(["/usr/bin/node", "bot.js"], check=False)


if __name__ == "__main__":
    unittest.main()
