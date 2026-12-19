import ast
import hashlib
import json
import math
import re
import struct
import wave
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


class CompileError(ValueError):
    """A source error with a useful line number."""


def _strip_comment(line):
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == "\\" and quote:
            escaped = True
        elif quote:
            if char == quote:
                quote = None
        elif char in ("'", '"'):
            quote = char
        elif char == "#":
            return line[:index].strip()
    return line.strip()


def _parse_source(source):
    root = []
    stack = [("root", root, None)]
    last_node = None

    def append(node):
        nonlocal last_node
        stack[-1][1].append(node)
        last_node = node

    for line_number, raw in enumerate(source.splitlines(), 1):
        line = _strip_comment(raw)
        if not line:
            continue
        if line in ("}", "} else {"):
            if len(stack) == 1:
                raise CompileError(f"line {line_number}: unexpected '}}'")
            last_node = stack.pop()[2]
            if line == "}":
                continue
            line = "else {"
        if line == "else {":
            if not last_node or last_node["kind"] != "if" or "else" in last_node:
                raise CompileError(f"line {line_number}: 'else' must follow an if block")
            last_node["else"] = []
            stack.append(("else", last_node["else"], last_node))
            continue

        opens = line.endswith("{")
        text = line[:-1].strip() if opens else line
        if not text:
            raise CompileError(f"line {line_number}: expected a statement before '{{'")
        node = _parse_header(text, line_number, opens)
        append(node)
        if opens:
            if node["kind"] in (
                "sprite", "event", "if", "repeat", "forever", "repeat_until",
                "embed", "bot_select",
            ):
                node.setdefault("body", [])
                stack.append(("body", node["body"], node))
            else:
                raise CompileError(f"line {line_number}: '{text}' cannot open a block")

    if len(stack) != 1:
        raise CompileError(f"line {len(source.splitlines()) or 1}: missing '}}'")
    if not any(node["kind"] == "sprite" for node in root):
        root.append({"kind": "sprite", "name": "Sprite1", "body": [], "line": 1, "implicit": True})
    return root


def _parse_header(text, line, opens):
    def match(pattern, kind, **extra):
        found = re.fullmatch(pattern, text, re.IGNORECASE)
        if not found:
            return None
        node = {"kind": kind, "line": line, **extra}
        node.update(found.groupdict())
        return node

    if not opens and (node := match(r'project\s+(?P<name>.+)', "project")):
        node["name"] = _literal_text(node["name"], line)
        return node
    if not opens and (node := match(r'bot\s+(?P<name>.+)', "bot")):
        node["name"] = _literal_text(node["name"], line)
        return node
    if not opens and (node := match(r'prefix\s+(?P<value>.+)', "bot_prefix")):
        node["value"] = _literal_text(node["value"], line)
        return node
    if opens and (node := match(
        r'sprite\s+(?P<name>[\w -]+?)(?:\s+from\s+(?P<asset>.+))?',
        "sprite",
    )):
        node["name"] = node["name"].strip()
        if node.get("asset"):
            node["asset"] = _literal_text(node["asset"], line)
        return node
    if opens and (node := match(r"when\s+flag", "event")):
        node["event"] = "flag"
        return node
    if opens and (node := match(r'when\s+key\s+(?P<value>.+)', "event")):
        node.update(event="key", value=_literal_text(node["value"], line))
        return node
    if opens and (node := match(r"when\s+clicked", "event")):
        node["event"] = "clicked"
        return node
    if opens and (node := match(r"when\s+clone", "event")):
        node["event"] = "clone"
        return node
    if opens and (node := match(r'when\s+message\s+(?P<value>.+)', "event")):
        node.update(event="message", value=_literal_text(node["value"], line))
        return node
    if opens and (node := match(r'on\s+message\s+(?P<value>.+)', "event")):
        node.update(event="bot_message", value=_literal_text(node["value"], line))
        return node
    if opens and (node := match(
        r'command\s+(?P<value>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
        r'(?:\s+aliases\s+(?P<aliases>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\'))?',
        "event",
    )):
        aliases = _literal_text(node["aliases"], line) if node.get("aliases") else ""
        node.update(
            event="bot_prefix_command",
            value=_literal_text(node["value"], line),
            aliases=[alias.strip() for alias in aliases.split(",") if alias.strip()],
        )
        return node
    if opens and (node := match(r'on\s+reaction\s+(?P<value>.+)', "event")):
        node.update(event="reaction", value=_literal_text(node["value"], line))
        return node
    if opens and (node := match(
        r'on\s+member_join\s+(?P<value>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')',
        "event",
    )):
        node.update(event="member_join", value=_literal_text(node["value"], line))
        return node
    if opens and (node := match(
        r'slash\s+(?P<value>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
        r'(?:\s+description\s+(?P<description>.+))?',
        "event",
    )):
        node.update(event="slash", value=_literal_text(node["value"], line))
        node["description"] = (
            _literal_text(node["description"], line)
            if node.get("description")
            else f"ScratchCode command: /{node['value']}"
        )
        return node
    if opens and (node := match(r"embed", "embed")):
        return node
    if opens and (node := match(
        r'select\s+(?P<value>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')',
        "bot_select",
    )):
        node["value"] = _literal_text(node["value"], line)
        return node
    if opens and (node := match(
        r'on\s+(?P<component>button|select)\s+(?P<value>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')',
        "event",
    )):
        node.update(
            event="button_interaction" if node["component"].lower() == "button" else "select_interaction",
            value=_literal_text(node["value"], line),
        )
        return node
    if opens and (node := match(r"if\s+(?P<expr>.+)", "if")):
        return node
    if opens and (node := match(r"repeat\s+(?P<expr>.+)", "repeat")):
        return node
    if opens and (node := match(r"forever", "forever")):
        return node
    if opens and (node := match(r"repeat_until\s+(?P<expr>.+)", "repeat_until")):
        return node
    if opens:
        raise CompileError(f"line {line}: unknown block header '{text}'")

    if node := match(r"var\s+(?P<name>[A-Za-z_]\w*)\s*=\s*(?P<expr>.+)", "var"):
        return node
    if node := match(r"list\s+(?P<name>[A-Za-z_]\w*)", "list"):
        return node
    if node := match(r"set\s+(?P<name>[A-Za-z_]\w*)\s+to\s+(?P<expr>.+)", "set"):
        return node
    if node := match(r"change\s+(?P<name>[A-Za-z_]\w*)\s+by\s+(?P<expr>.+)", "change"):
        return node
    if node := match(r"reply\s+(?P<expr>.+)", "bot_reply"):
        return node
    if node := match(r"reply_no_mention\s+(?P<expr>.+)", "bot_reply_no_mention"):
        return node
    if node := match(r"reply_sprite\s+(?P<expr>.+)", "bot_sprite"):
        return node
    if node := match(r"edit\s+(?P<expr>.+)", "bot_edit"):
        return node
    if node := match(
        r'(?P<field>title|description|color|colour|footer|footer_icon|author|author_icon|url|image|thumbnail)\s+(?P<expr>.+)',
        "embed_field",
    ):
        node["field"] = node["field"].lower()
        return node
    if node := match(
        r'field\s+(?P<name>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
        r'\s+(?P<expr>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
        r'(?:\s+(?P<inline>inline))?',
        "embed_field",
    ):
        node["field"] = "field"
        node["name"] = _literal_text(node["name"], line)
        node["inline"] = bool(node.get("inline"))
        return node
    if node := match(
        r'button\s+(?P<value>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
        r'\s+label\s+(?P<label>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
        r'(?:\s+style\s+(?P<style>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\'))?',
        "bot_button",
    ):
        node["value"] = _literal_text(node["value"], line)
        node["label"] = _literal_text(node["label"], line)
        node["style"] = _literal_text(node["style"], line) if node.get("style") else "primary"
        return node
    if node := match(
        r'option\s+(?P<label>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
        r'\s+value\s+(?P<value>"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')',
        "bot_select_option",
    ):
        node["label"] = _literal_text(node["label"], line)
        node["value"] = _literal_text(node["value"], line)
        return node
    for pattern, kind in (
        (r"say\s+(?P<expr>.+)\s+for\s+(?P<duration>.+)", "say_for"),
        (r"think\s+(?P<expr>.+)\s+for\s+(?P<duration>.+)", "think_for"),
        (r"move\s+(?P<expr>.+)", "move"),
        (r"turn\s+(?P<expr>.+)", "turn"),
        (r"wait\s+(?P<expr>.+)", "wait"),
        (r"say\s+(?P<expr>.+)", "say"),
        (r"think\s+(?P<expr>.+)", "think"),
        (r"set_x\s+(?P<expr>.+)", "set_x"),
        (r"set_y\s+(?P<expr>.+)", "set_y"),
        (r"change_x\s+(?P<expr>.+)", "change_x"),
        (r"change_y\s+(?P<expr>.+)", "change_y"),
        (r"point\s+(?P<expr>.+)", "point"),
        (r"set_size\s+(?P<expr>.+)", "set_size"),
        (r"change_size\s+(?P<expr>.+)", "change_size"),
        (r"switch_costume\s+(?P<expr>.+)", "switch_costume"),
        (r"switch_backdrop\s+(?P<expr>.+)", "switch_backdrop"),
        (r"broadcast\s+(?P<expr>.+)", "broadcast"),
        (r"play_sound\s+(?P<expr>.+)", "play_sound"),
        (r"create_channel\s+(?P<expr>.+)", "bot_create_channel"),
        (r"delete_channel\s+(?P<expr>.+)", "bot_delete_channel"),
        (r"rename_channel\s+(?P<expr>.+)", "bot_rename_channel"),
        (r"set_topic\s+(?P<expr>.+)", "bot_set_topic"),
        (r"timeout_member\s+(?P<seconds>\d+)", "bot_timeout_member"),
        (r"add_role\s+(?P<expr>.+)", "bot_add_role"),
        (r"remove_role\s+(?P<expr>.+)", "bot_remove_role"),
        (r"dm\s+(?P<expr>.+)", "bot_dm"),
        (r"dm_member\s+(?P<expr>.+)", "bot_dm_member"),
        (r"react\s+(?P<expr>.+)", "bot_react"),
        (r"add\s+(?P<expr>.+)\s+to\s+(?P<name>[A-Za-z_]\w*)", "list_add"),
        (r"clear\s+(?P<name>[A-Za-z_]\w*)", "list_delete_all"),
        (r"go_to\s+(?P<x>.+?)\s*,\s*(?P<y>.+)", "go_to"),
        (r"clone", "clone"),
    ):
        if node := match(pattern, kind):
            return node
    simple = {
        "show": "show", "hide": "hide", "next_costume": "next_costume",
        "stop": "stop", "pen_down": "pen_down", "pen_up": "pen_up",
        "clear": "pen_clear", "delete_clone": "delete_clone",
        "delete_reply": "bot_delete_reply", "delete_trigger": "bot_delete_trigger",
        "pin_reply": "bot_pin_reply", "unpin_reply": "bot_unpin_reply",
        "kick_member": "bot_kick_member", "ban_member": "bot_ban_member",
    }
    if text.lower() == "timestamp":
        return {"kind": "embed_timestamp", "line": line}
    if text.lower() in simple:
        return {"kind": simple[text.lower()], "line": line}
    if text.lower().startswith("delete ") and text.lower().endswith(" from"):
        raise CompileError(f"line {line}: use 'delete_all' to clear a list")
    raise CompileError(f"line {line}: unknown statement '{text}'")


def _literal_text(text, line):
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        raise CompileError(f"line {line}: expected text in quotes") from None
    if not isinstance(value, str):
        raise CompileError(f"line {line}: expected text in quotes")
    return value


class _Builder:
    def __init__(self, project_name, sprites, globals_, lists, asset_base):
        self.project_name = project_name
        self.sprites = sprites
        self.global_vars = globals_
        self.global_lists = lists
        self.asset_base = Path(asset_base)
        self.media = {}
        self.targets = []
        self.broadcasts = {}

    def compile(self):
        stage = self._target("Stage", True, 0)
        stage["variables"] = {
            entry["name"]: [entry["name"], entry.get("value", 0)]
            for entry in self.global_vars
        }
        stage["lists"] = {entry["name"]: [entry["name"], []] for entry in self.global_lists}
        for sprite_index, sprite in enumerate(self.sprites, 1):
            target = self._target(sprite["name"], False, sprite_index, sprite)
            target["_source"] = sprite
            target["variables"] = {}
            target["lists"] = {}
            self.targets.append(target)
            for node in sprite["body"]:
                if node["kind"] == "var":
                    target["variables"][node["name"]] = [
                        node["name"], self._literal_value(node["expr"], node["line"])
                    ]
                elif node["kind"] == "list":
                    target["lists"][node["name"]] = [node["name"], []]
        self.targets.insert(0, stage)
        for target in self.targets:
            source = target.pop("_source", None)
            if source:
                self._compile_statements(target, source["body"], only_scripts=True)
        result = {
            "targets": self.targets,
            "monitors": [],
            "extensions": [],
            "meta": {"semver": "3.0.0", "vm": "0.2.0", "agent": "ScratchCode"},
        }
        if any(block["opcode"].startswith("pen_")
               for target in self.targets for block in target["blocks"].values()):
            result["extensions"] = ["pen"]
        return result

    def _target(self, name, is_stage, index, sprite=None):
        if sprite and sprite.get("asset"):
            asset_path = self.asset_base / sprite["asset"]
            try:
                asset_data = asset_path.read_bytes()
            except OSError as exc:
                raise CompileError(
                    f"line {sprite['line']}: cannot read sprite asset '{sprite['asset']}': {exc.strerror}"
                ) from None
            data_format = asset_path.suffix.lower().lstrip(".")
            if data_format not in ("svg", "png"):
                raise CompileError(
                    f"line {sprite['line']}: sprite assets must be SVG or PNG files"
                )
            width, height = _image_dimensions(asset_data, data_format, sprite["line"])
            costume_name = asset_path.stem or name
            center = (width / 2, height / 2)
        else:
            costume_name, asset_data, center = _costume(name, is_stage)
            data_format = "svg"
        digest = hashlib.md5(asset_data).hexdigest()
        md5ext = f"{digest}.{data_format}"
        self.media[md5ext] = asset_data
        costume = {
            "name": costume_name,
            "bitmapResolution": 1,
            "dataFormat": data_format,
            "assetId": digest,
            "md5ext": md5ext,
            "rotationCenterX": center[0],
            "rotationCenterY": center[1],
        }
        return {
            "isStage": is_stage,
            "name": name,
            "variables": {},
            "lists": {},
            "broadcasts": self.broadcasts,
            "blocks": {},
            "comments": {},
            "currentCostume": 0,
            "costumes": [costume],
            "sounds": [_beep_sound()],
            "volume": 100,
            "layerOrder": index,
            **({
                "tempo": 60,
                "videoTransparency": 50,
                "videoState": "on",
                "textToSpeechLanguage": None,
            } if is_stage else {
                "visible": True,
                "x": 0,
                "y": 0,
                "size": 100,
                "direction": 90,
                "draggable": False,
                "rotationStyle": "all around",
            }),
        }

    def _compile_statements(self, target, statements, only_scripts=False):
        if only_scripts:
            for node in statements:
                if node["kind"] not in ("var", "list", "event"):
                    raise CompileError(
                        f"line {node['line']}: put commands inside an event block such as 'when flag'"
                    )
            visible = [node for node in statements if node["kind"] == "event"]
        else:
            visible = [node for node in statements if node["kind"] not in ("var", "list")]
        for node in visible:
            if node["kind"] != "event":
                self._stack(target, [node], None)
                continue
            block = self._block(target, self._hat_opcode(node), None, top=True)
            self._set_hat_fields(target, block, node)
            block["next"] = self._stack(target, node.get("body", []), block["id"])

    def _hat_opcode(self, node):
        opcodes = {
            "flag": "event_whenflagclicked",
            "key": "event_whenkeypressed",
            "clicked": "event_whenthisspriteclicked",
            "message": "event_whenbroadcastreceived",
            "clone": "control_start_as_clone",
        }
        try:
            return opcodes[node["event"]]
        except KeyError:
            raise CompileError(
                f"line {node['line']}: '{node['event']}' handlers are only available for the Discord target"
            ) from None

    def _set_hat_fields(self, target, block, node):
        if node["event"] == "key":
            block["fields"]["KEY_OPTION"] = [node["value"], None]
        elif node["event"] == "message":
            block["fields"]["BROADCAST_OPTION"] = self._broadcast(node["value"])

    def _stack(self, target, nodes, parent):
        ids = []
        for node in nodes:
            if node["kind"] == "event":
                raise CompileError(f"line {node['line']}: event hats must be directly inside a sprite")
            if node["kind"] in ("var", "list"):
                raise CompileError(
                    f"line {node['line']}: declare variables and lists at the top of a sprite or project"
                )
            if node["kind"] in ("project", "sprite"):
                continue
            ids.append(self._statement(target, node, parent))
        for left, right in zip(ids, ids[1:]):
            target["blocks"][left]["next"] = right
            target["blocks"][right]["parent"] = left
        return ids[0] if ids else None

    def _statement(self, target, node, parent):
        kind = node["kind"]
        line = node["line"]
        if kind in ("if", "repeat", "forever", "repeat_until"):
            opcode = {"if": "control_if", "repeat": "control_repeat",
                      "forever": "control_forever", "repeat_until": "control_repeat_until"}[kind]
            block = self._block(target, opcode, parent)
            if kind == "if":
                self._input_expr(target, block, "CONDITION", node["expr"], line, boolean=True)
                block["inputs"]["SUBSTACK"] = [2, self._stack(target, node["body"], block["id"])]
                if "else" in node:
                    block["opcode"] = "control_if_else"
                    block["inputs"]["SUBSTACK2"] = [2, self._stack(target, node["else"], block["id"])]
            elif kind == "repeat":
                self._input_expr(target, block, "TIMES", node["expr"], line, numeric=True)
                block["inputs"]["SUBSTACK"] = [2, self._stack(target, node["body"], block["id"])]
            elif kind == "repeat_until":
                self._input_expr(target, block, "CONDITION", node["expr"], line, boolean=True)
                block["inputs"]["SUBSTACK"] = [2, self._stack(target, node["body"], block["id"])]
            else:
                block["inputs"]["SUBSTACK"] = [2, self._stack(target, node["body"], block["id"])]
            return block["id"]

        simple = {
            "move": ("motion_movesteps", "STEPS", True),
            "turn": ("motion_turnright", "NUM", True),
            "wait": ("control_wait", "DURATION", True),
            "set_x": ("motion_setx", "X", True),
            "set_y": ("motion_sety", "Y", True),
            "change_x": ("motion_changexby", "DX", True),
            "change_y": ("motion_changeyby", "DY", True),
            "point": ("motion_pointindirection", "DIRECTION", True),
            "set_size": ("looks_setsizeto", "SIZE", True),
            "change_size": ("looks_changesizeby", "CHANGE", True),
            "say": ("looks_say", "MESSAGE", False),
            "think": ("looks_think", "MESSAGE", False),
            "broadcast": ("event_broadcast", "BROADCAST_INPUT", False),
        }
        if kind in simple:
            opcode, input_name, numeric = simple[kind]
            block = self._block(target, opcode, parent)
            if kind == "broadcast":
                name = _literal_text(node["expr"], line)
                self._input_menu(target, block, input_name, "event_broadcast_menu", "BROADCAST_OPTION",
                                 self._broadcast(name))
            else:
                self._input_expr(target, block, input_name, node["expr"], line, numeric=numeric)
            return block["id"]
        if kind in ("show", "hide", "next_costume", "stop", "pen_down", "pen_up",
                    "pen_clear", "delete_clone", "list_delete_all"):
            opcode = {
                "show": "looks_show", "hide": "looks_hide", "next_costume": "looks_nextcostume",
                "stop": "control_stop", "pen_down": "pen_penDown", "pen_up": "pen_penUp",
                "pen_clear": "pen_clear", "delete_clone": "control_delete_this_clone",
            }.get(kind)
            if kind == "list_delete_all":
                name = self._find_list(target, node["name"], line)
                block = self._block(target, "data_deletealloflist", parent)
                block["fields"]["LIST"] = name
                return block["id"]
            block = self._block(target, opcode, parent)
            if kind == "stop":
                block["fields"]["STOP_OPTION"] = ["all", None]
                block["mutation"] = {"tagName": "mutation", "children": [], "hasnext": "false"}
            return block["id"]
        if kind == "switch_costume":
            block = self._block(target, "looks_switchcostumeto", parent)
            self._input_menu(target, block, "COSTUME", "looks_costume", "COSTUME", self._menu_value(node["expr"], line))
            return block["id"]
        if kind == "switch_backdrop":
            block = self._block(target, "looks_switchbackdropto", parent)
            self._input_menu(target, block, "BACKDROP", "looks_backdrops", "BACKDROP", self._menu_value(node["expr"], line))
            return block["id"]
        if kind == "play_sound":
            sound = _literal_text(node["expr"], line)
            if sound.lower() != "beep":
                raise CompileError(f"line {line}: the generated sprite has one sound named 'beep'")
            block = self._block(target, "sound_play", parent)
            self._input_menu(target, block, "SOUND_MENU", "sound_sounds_menu", "SOUND_MENU", ["beep", target["sounds"][0]["assetId"]])
            return block["id"]
        if kind in ("say_for", "think_for"):
            block = self._block(target, "looks_sayforsecs" if kind == "say_for" else "looks_thinkforsecs", parent)
            self._input_expr(target, block, "MESSAGE", node["expr"], line)
            self._input_expr(target, block, "SECS", node["duration"], line, numeric=True)
            return block["id"]
        if kind == "go_to":
            block = self._block(target, "motion_gotoxy", parent)
            self._input_expr(target, block, "X", node["x"], line, numeric=True)
            self._input_expr(target, block, "Y", node["y"], line, numeric=True)
            return block["id"]
        if kind == "clone":
            block = self._block(target, "control_create_clone_of", parent)
            self._input_menu(target, block, "CLONE_OPTION", "control_create_clone_of_menu",
                             "CLONE_OPTION", ["_myself_", None])
            return block["id"]
        if kind == "list_add":
            name = self._find_list(target, node["name"], line)
            block = self._block(target, "data_addtolist", parent)
            block["fields"]["LIST"] = name
            self._input_expr(target, block, "ITEM", node["expr"], line)
            return block["id"]
        if kind in ("set", "change"):
            name, variable_id = self._find_variable(target, node["name"], line)
            opcode = "data_setvariableto" if kind == "set" else "data_changevariableby"
            block = self._block(target, opcode, parent)
            block["fields"]["VARIABLE"] = [name, variable_id]
            self._input_expr(target, block, "VALUE", node["expr"], line, numeric=(kind == "change"))
            return block["id"]
        raise CompileError(f"line {line}: unsupported statement '{kind}'")

    def _block(self, target, opcode, parent, top=False):
        block_id = _id()
        block = {
            "opcode": opcode,
            "next": None,
            "parent": parent,
            "inputs": {},
            "fields": {},
            "shadow": False,
            "topLevel": top,
        }
        if top:
            block["x"] = 40
            block["y"] = 40 + sum(1 for b in target["blocks"].values() if b["topLevel"]) * 120
        target["blocks"][block_id] = block
        block["id"] = block_id
        return block

    def _input_expr(self, target, block, name, expression, line, numeric=False, boolean=False):
        parsed = _parse_expr(expression, line)
        child = self._reporter(target, parsed, block["id"], line)
        if child:
            if boolean:
                block["inputs"][name] = [2, child]
            else:
                fallback_type = 4 if numeric else 10
                block["inputs"][name] = [3, child, [fallback_type, ""]]
        else:
            value = _constant(parsed)
            if boolean:
                raise CompileError(f"line {line}: a boolean block is required here")
            shadow_type = 4 if numeric or isinstance(value, (int, float)) and not isinstance(value, bool) else 10
            block["inputs"][name] = [1, [shadow_type, _scratch_text(value)]]

    def _reporter(self, target, expr, parent, line):
        if isinstance(expr, ast.Constant):
            return None
        if isinstance(expr, ast.Name):
            variable = self._lookup_variable(target, expr.id)
            if variable:
                name, variable_id = variable
                block = self._block(target, "data_variable", parent)
                block["fields"]["VARIABLE"] = [name, variable_id]
                return block["id"]
            aliases = {
                "x": "motion_xposition", "y": "motion_yposition",
                "direction": "motion_direction", "size": "looks_size",
                "timer": "sensing_timer", "answer": "sensing_answer",
                "mouse_x": "sensing_mousex", "mouse_y": "sensing_mousey",
                "mouse_down": "sensing_mousedown", "loudness": "sensing_loudness",
            }
            if expr.id.lower() in aliases:
                return self._block(target, aliases[expr.id.lower()], parent)["id"]
            raise CompileError(f"line {line}: unknown value '{expr.id}'")
        if isinstance(expr, ast.UnaryOp):
            if isinstance(expr.op, ast.Not):
                block = self._block(target, "operator_not", parent)
                self._input_expr(target, block, "OPERAND", ast.unparse(expr.operand), line, boolean=True)
                return block["id"]
            if isinstance(expr.op, ast.USub):
                block = self._block(target, "operator_subtract", parent)
                block["inputs"]["NUM1"] = [1, [4, "0"]]
                self._input_expr(target, block, "NUM2", ast.unparse(expr.operand), line, numeric=True)
                return block["id"]
        if isinstance(expr, ast.BinOp):
            opcode = {
                ast.Add: "operator_add", ast.Sub: "operator_subtract",
                ast.Mult: "operator_multiply", ast.Div: "operator_divide",
                ast.Mod: "operator_mod",
            }.get(type(expr.op))
            if opcode:
                block = self._block(target, opcode, parent)
                self._input_expr(target, block, "NUM1", ast.unparse(expr.left), line, numeric=True)
                self._input_expr(target, block, "NUM2", ast.unparse(expr.right), line, numeric=True)
                return block["id"]
        if isinstance(expr, ast.BoolOp):
            opcode = "operator_and" if isinstance(expr.op, ast.And) else "operator_or"
            if len(expr.values) != 2:
                raise CompileError(f"line {line}: join boolean expressions with parentheses")
            block = self._block(target, opcode, parent)
            self._input_expr(target, block, "OPERAND1", ast.unparse(expr.values[0]), line, boolean=True)
            self._input_expr(target, block, "OPERAND2", ast.unparse(expr.values[1]), line, boolean=True)
            return block["id"]
        if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
            op = expr.ops[0]
            opcode = {
                ast.Eq: "operator_equals", ast.NotEq: "operator_equals",
                ast.Lt: "operator_lt", ast.Gt: "operator_gt",
                ast.LtE: "operator_gt", ast.GtE: "operator_lt",
            }.get(type(op))
            if opcode:
                block = self._block(target, opcode, parent)
                self._input_expr(target, block, "OPERAND1", ast.unparse(expr.left), line)
                self._input_expr(target, block, "OPERAND2", ast.unparse(expr.comparators[0]), line)
                if isinstance(op, (ast.NotEq, ast.LtE, ast.GtE)):
                    invert = self._block(target, "operator_not", parent)
                    invert["inputs"]["OPERAND"] = [2, block["id"]]
                    block["parent"] = invert["id"]
                    return invert["id"]
                return block["id"]
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
            name = expr.func.id.lower()
            args = [ast.unparse(arg) for arg in expr.args]
            if name == "random" and len(args) == 2:
                block = self._block(target, "operator_random", parent)
                self._input_expr(target, block, "FROM", args[0], line, numeric=True)
                self._input_expr(target, block, "TO", args[1], line, numeric=True)
                return block["id"]
            if name in ("list_length", "list_contains") and len(args) == (1 if name == "list_length" else 2):
                list_name = _literal_text(args[-1], line)
                list_field = self._find_list(target, list_name, line)
                opcode = "data_lengthoflist" if name == "list_length" else "data_listcontainsitem"
                block = self._block(target, opcode, parent)
                block["fields"]["LIST"] = list_field
                if name == "list_contains":
                    self._input_expr(target, block, "ITEM", args[0], line)
                return block["id"]
            if name in ("key_pressed", "touching", "distance_to") and len(args) == 1:
                menu_name = _literal_text(args[0], line)
                if name == "key_pressed":
                    return self._menu_reporter(target, "sensing_keypressed", "KEY_OPTION",
                                               "sensing_keyoptions", "KEY_OPTION", menu_name, parent)
                if name == "touching":
                    return self._menu_reporter(target, "sensing_touchingobject", "TOUCHINGOBJECTMENU",
                                               "sensing_touchingobjectmenu", "TOUCHINGOBJECTMENU",
                                               menu_name, parent)
                return self._menu_reporter(target, "sensing_distanceto", " DISTANCETOMENU",
                                           "sensing_distancetomenu", " DISTANCETOMENU", menu_name, parent)
            if name in ("abs", "floor", "ceiling", "sqrt", "sin", "cos", "tan",
                        "asin", "acos", "atan", "ln", "log", "e ^", "10 ^") and len(args) == 1:
                op_name = {"floor": "floor", "ceiling": "ceiling", "sqrt": "sqrt",
                           "asin": "asin", "acos": "acos", "atan": "atan"}.get(name, name)
                block = self._block(target, "operator_mathop", parent)
                block["fields"]["OPERATOR"] = [op_name, None]
                self._input_expr(target, block, "NUM", args[0], line, numeric=True)
                return block["id"]
        raise CompileError(f"line {line}: unsupported expression '{ast.unparse(expr)}'")

    def _menu_reporter(self, target, opcode, input_name, menu_opcode, field, value, parent):
        block = self._block(target, opcode, parent)
        menu = self._block(target, menu_opcode, block["id"])
        menu["shadow"] = True
        menu["fields"][field] = [value, None]
        block["inputs"][input_name.strip()] = [1, menu["id"]]
        return block["id"]

    def _input_menu(self, target, block, input_name, menu_opcode, field, value):
        menu = self._block(target, menu_opcode, block["id"])
        menu["shadow"] = True
        menu["fields"][field] = value if isinstance(value, list) else [value, None]
        block["inputs"][input_name] = [1, menu["id"]]

    def _menu_value(self, expression, line):
        parsed = _parse_expr(expression, line)
        return _literal_text(expression, line) if isinstance(parsed, ast.Constant) and isinstance(parsed.value, str) else ast.unparse(parsed)

    def _find_variable(self, target, name, line):
        if name in target["variables"]:
            return name, name
        for key, value in target["variables"].items():
            if value[0] == name:
                return value[0], key
        if name in self.targets[0]["variables"]:
            return name, name
        raise CompileError(f"line {line}: variable '{name}' is not declared")

    def _lookup_variable(self, target, name):
        if name in target["variables"]:
            return name, name
        if name in self.targets[0]["variables"]:
            return name, name
        return None

    def _find_list(self, target, name, line=None):
        if name in target["lists"]:
            return [name, name]
        if name in self.targets[0]["lists"]:
            return [name, name]
        suffix = f" on line {line}" if line else ""
        raise CompileError(f"list '{name}' is not declared{suffix}")

    def _broadcast(self, name):
        if name not in self.broadcasts:
            self.broadcasts[name] = _id()
        return [name, self.broadcasts[name]]

    def _literal_value(self, expression, line):
        return _literal_value(expression, line)


def _parse_expr(expression, line):
    try:
        return ast.parse(expression, mode="eval").body
    except SyntaxError as exc:
        raise CompileError(f"line {line}: invalid expression: {exc.msg}") from None


def _literal_value(expression, line):
    parsed = _parse_expr(expression, line)
    if isinstance(parsed, ast.Constant) and isinstance(parsed.value, (int, float, str)):
        return parsed.value
    if isinstance(parsed, ast.UnaryOp) and isinstance(parsed.op, (ast.USub, ast.UAdd)):
        if isinstance(parsed.operand, ast.Constant) and isinstance(parsed.operand.value, (int, float)):
            return -parsed.operand.value if isinstance(parsed.op, ast.USub) else parsed.operand.value
    raise CompileError(f"line {line}: variable defaults must be a number or text value")


def _constant(node):
    if isinstance(node, ast.Constant):
        return node.value
    raise CompileError("expected a literal value")


def _scratch_text(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _costume(name, is_stage):
    if is_stage:
        return "backdrop1", (
            b'<svg xmlns="http://www.w3.org/2000/svg" width="480" height="360">'
            b'<rect width="480" height="360" fill="white"/></svg>'
        ), (240, 180)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
        '<circle cx="50" cy="50" r="42" fill="#4c97ff" stroke="#3373cc" stroke-width="4"/>'
        '<text x="50" y="56" text-anchor="middle" font-family="sans-serif" font-size="12" fill="white">'
        + _xml_escape(name[:12]) + "</text></svg>"
    ).encode()
    return "costume1", svg, (50, 50)


def _image_dimensions(data, data_format, line):
    if data_format == "png":
        if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
            raise CompileError(f"line {line}: invalid PNG sprite asset")
        width, height = struct.unpack(">II", data[16:24])
    else:
        try:
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            raise CompileError(f"line {line}: invalid SVG sprite asset: {exc}") from None
        if root.tag.rsplit("}", 1)[-1] != "svg":
            raise CompileError(f"line {line}: SVG sprite asset must have an <svg> root")
        view_box = root.get("viewBox", "").replace(",", " ").split()
        view_width = view_height = None
        if len(view_box) == 4:
            try:
                view_width, view_height = float(view_box[2]), float(view_box[3])
            except ValueError:
                pass

        def dimension(attribute, fallback):
            value = root.get(attribute, "")
            match = re.match(r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)", value)
            return float(match.group(1)) if match else fallback

        width = dimension("width", view_width or 100)
        height = dimension("height", view_height or 100)
    if width <= 0 or height <= 0:
        raise CompileError(f"line {line}: sprite asset dimensions must be positive")
    return width, height


def _beep_sound():
    data = _beep_bytes()
    digest = hashlib.md5(data).hexdigest()
    return {
        "name": "beep",
        "assetId": digest,
        "dataFormat": "wav",
        "format": "",
        "rate": 22050,
        "sampleCount": 2205,
        "md5ext": f"{digest}.wav",
    }


def _beep_bytes():
    sample_rate = 22050
    sample_count = 2205
    frames = b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * 660 * sample / sample_rate)))
        for sample in range(sample_count)
    )
    import io
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(frames)
    return output.getvalue()


def _xml_escape(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


_counter = 0


def _id():
    global _counter
    _counter += 1
    return hashlib.md5(f"scratchcode-{_counter}".encode()).hexdigest()[:20]


def compile_source(source, asset_base=None):
    """Compile ScratchCode source text to a Scratch project dictionary and media."""
    global _counter
    _counter = 0
    root = _parse_source(source)
    project_name = "ScratchCode Project"
    global_vars = []
    global_lists = []
    sprites = []
    for node in root:
        if node["kind"] == "project":
            project_name = node["name"]
        elif node["kind"] == "sprite":
            sprites.append(node)
        elif node["kind"] == "var":
            global_vars.append({"name": node["name"], "value": _literal_value(node["expr"], node["line"])})
        elif node["kind"] == "list":
            global_lists.append({"name": node["name"]})
        else:
            raise CompileError(f"line {node['line']}: expected a project, sprite, variable, or list")
    if not sprites:
        sprites = [{"kind": "sprite", "name": "Sprite1", "body": [], "line": 1}]

    builder = _Builder(project_name, sprites, global_vars, global_lists, asset_base or Path.cwd())
    project = builder.compile()
    for target in project["targets"]:
        for block in target["blocks"].values():
            block.pop("id", None)
    media = dict(builder.media)
    for target in project["targets"]:
        sound = target["sounds"][0]
        media[sound["md5ext"]] = _beep_bytes()
    return project, media


def compile_file(source_path, output_path=None, target="scratch", minecraft_api=None):
    """Compile ScratchCode source for its Scratch, web, Discord, backend, or Java targets."""
    source_path = Path(source_path)
    default_output = output_path is None
    if target not in ("scratch", "html", "js", "discord", "backend", "java", "jar", "minecraft"):
        raise CompileError(f"unknown target '{target}'")
    if source_path.is_dir():
        if target != "jar":
            raise CompileError("SCJ project folders support only the jar target")
        if default_output:
            basename = re.sub(
                r"[^\w.-]+", "_", source_path.name, flags=re.UNICODE
            ).strip("._") or "ScratchCode_Project"
            target_directory = Path.cwd() / "build" / "target"
            target_directory.mkdir(parents=True, exist_ok=True)
            output_path = target_directory / f"{basename}.jar"
        output_path = Path(output_path)
        if output_path.suffix.lower() != ".jar":
            raise CompileError("the jar target needs a .jar output path")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        from .scj import compile_scj_project

        return compile_scj_project(source_path, output_path)

    source = source_path.read_text(encoding="utf-8")
    if source_path.suffix.lower() == ".scj" and target not in ("java", "jar", "minecraft"):
        raise CompileError(".scj files support only the java, jar, and minecraft targets")
    if target in ("java", "jar", "minecraft") and source_path.suffix.lower() != ".scj":
        raise CompileError("the java, jar, and minecraft targets require a .scj source file")
    asset_base = source_path.resolve().parent
    if target in ("java", "jar", "minecraft"):
        if target == "minecraft":
            from .scj import compile_minecraft_scj

            class_name, compiled_text, plugin_yml, config_yml = compile_minecraft_scj(source)
        else:
            from .scj import compile_scj

            class_name, compiled_text = compile_scj(source)
        output_extension = ".java" if target == "java" else ".jar"
        project = media = None
    elif target == "scratch":
        project, media = compile_source(source, asset_base=asset_base)
        output_extension = ".sb3"
        compiled_text = None
    elif target in ("html", "js"):
        from .targets import compile_web
        compiled_text = compile_web(source, asset_base, html=target == "html")
        output_extension = ".html" if target == "html" else ".js"
        project = media = None
    else:
        if target == "discord":
            from .targets import compile_discord
            compiled_text = compile_discord(source, asset_base)
        else:
            from .backend import compile_backend
            compiled_text = compile_backend(source)
        output_extension = ".js"
        project = media = None
    if default_output:
        root = []
        if target in ("java", "jar", "minecraft"):
            title = class_name
        elif target == "backend":
            from .backend import parse_backend
            title = parse_backend(source)["name"]
        else:
            root = _parse_source(source)
            title = next((node["name"] for node in root if node["kind"] == "project"), None)
            if title is None and target == "discord":
                title = next((node["name"] for node in root if node["kind"] == "bot"), None)
        title = title or source_path.stem
        basename = re.sub(r"[^\w.-]+", "_", title, flags=re.UNICODE).strip("._") or source_path.stem
        build_root = Path.cwd() / "build"
        target_directory = build_root / "target"
        assets_directory = build_root / "assets"
        target_directory.mkdir(parents=True, exist_ok=True)
        assets_directory.mkdir(parents=True, exist_ok=True)
        _copy_build_assets(root, asset_base, assets_directory)
        output_path = target_directory / f"{basename}{output_extension}"
    output_path = Path(output_path)
    if target == "java" and output_path.suffix.lower() != ".java":
        raise CompileError("the java target needs a .java output path")
    if target in ("jar", "minecraft") and output_path.suffix.lower() != ".jar":
        raise CompileError(f"the {target} target needs a .jar output path")
    if target == "java" and output_path.stem != class_name:
        raise CompileError(
            f"Java source filename must match its class name '{class_name}'"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if target == "scratch":
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("project.json", json.dumps(project, ensure_ascii=False, separators=(",", ":")))
            for name, content in media.items():
                archive.writestr(name, content)
    elif target == "jar":
        from .scj import build_jar

        build_jar(compiled_text, class_name, output_path)
    elif target == "minecraft":
        from .scj import build_minecraft_jar

        build_minecraft_jar(
            compiled_text, plugin_yml, config_yml, class_name, minecraft_api, output_path
        )
    else:
        output_path.write_text(compiled_text, encoding="utf-8")
    return output_path


def _copy_build_assets(nodes, asset_base, assets_directory):
    for node in nodes:
        if node["kind"] != "sprite" or not node.get("asset"):
            continue
        asset_path = Path(asset_base) / node["asset"]
        try:
            data = asset_path.read_bytes()
        except OSError as exc:
            raise CompileError(
                f"line {node['line']}: cannot copy sprite asset '{node['asset']}': {exc.strerror}"
            ) from None
        destination = assets_directory / asset_path.name
        if destination.exists() and destination.read_bytes() != data:
            digest = hashlib.md5(data).hexdigest()[:8]
            destination = assets_directory / f"{asset_path.stem}-{digest}{asset_path.suffix}"
        if not destination.exists():
            destination.write_bytes(data)
