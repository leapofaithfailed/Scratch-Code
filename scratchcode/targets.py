import ast
import base64
import html
import json
import re
from pathlib import Path

from .compiler import (
    CompileError, _image_dimensions, _literal_text, _parse_expr, _parse_source, compile_source,
)


_WEB_CSS = """
body { margin: 0; padding: 24px; background: #f3f5f7; color: #222; font: 16px system-ui, sans-serif; }
#scratchcode { width: min(100%, 640px); margin: 0 auto; }
.scratchcode-toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.scratchcode-toolbar button { border: 0; border-radius: 6px; padding: 9px 16px; background: #4c97ff; color: white; font: inherit; cursor: pointer; }
.scratchcode-canvas { display: block; width: 100%; height: auto; border: 1px solid #d5d9de; background: white; box-shadow: 0 2px 8px #0001; }
"""


def _json(value):
    return (
        json.dumps(value, ensure_ascii=True, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _data_uri(asset_name, media):
    extension = Path(asset_name).suffix.lower()
    media_type = {
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".wav": "audio/wav",
    }.get(extension)
    if not media_type:
        raise CompileError(f"cannot embed asset type '{extension}' in a browser project")
    return f"data:{media_type};base64,{base64.b64encode(media[asset_name]).decode('ascii')}"


def _event_key(node):
    event = node["event"]
    if event in ("key", "message"):
        return event, node["value"]
    if event in ("flag", "clicked"):
        return event, None
    return None


def _web_expression(expression, line, local_vars, global_vars, local_lists, global_lists):
    return _web_ast(_parse_expr(expression, line), line, local_vars, global_vars, local_lists, global_lists)


def _web_ast(node, line, local_vars, global_vars, local_lists, global_lists):
    if isinstance(node, ast.Constant):
        return _json(node.value)
    if isinstance(node, ast.Name):
        aliases = {
            "x": "s.x",
            "y": "s.y",
            "direction": "s.direction",
            "size": "s.size",
            "timer": "((performance.now() - startedAt) / 1000)",
            "mouse_x": "pointer.x",
            "mouse_y": "pointer.y",
            "mouse_down": "pointer.down",
        }
        name = node.id.lower()
        if name in aliases:
            return aliases[name]
        if node.id == "answer" or node.id == "loudness":
            raise CompileError(f"line {line}: '{node.id}' is not available in a browser project")
        if node.id in local_vars or node.id in global_vars:
            return f"readVar(s,{_json(node.id)})"
        raise CompileError(f"line {line}: unknown value '{node.id}'")
    if isinstance(node, ast.UnaryOp):
        operand = _web_ast(node.operand, line, local_vars, global_vars, local_lists, global_lists)
        if isinstance(node.op, ast.Not):
            return f"(!({operand}))"
        if isinstance(node.op, ast.USub):
            return f"(-({operand}))"
        if isinstance(node.op, ast.UAdd):
            return f"(+({operand}))"
    if isinstance(node, ast.BinOp):
        operators = {
            ast.Add: "+",
            ast.Sub: "-",
            ast.Mult: "*",
            ast.Div: "/",
            ast.Mod: "%",
        }
        operator = operators.get(type(node.op))
        if operator:
            left = _web_ast(node.left, line, local_vars, global_vars, local_lists, global_lists)
            right = _web_ast(node.right, line, local_vars, global_vars, local_lists, global_lists)
            return f"(({left}) {operator} ({right}))"
    if isinstance(node, ast.BoolOp) and len(node.values) == 2:
        operator = "&&" if isinstance(node.op, ast.And) else "||"
        left = _web_ast(node.values[0], line, local_vars, global_vars, local_lists, global_lists)
        right = _web_ast(node.values[1], line, local_vars, global_vars, local_lists, global_lists)
        return f"(({left}) {operator} ({right}))"
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        operators = {
            ast.Eq: "==",
            ast.NotEq: "!=",
            ast.Lt: "<",
            ast.Gt: ">",
            ast.LtE: "<=",
            ast.GtE: ">=",
        }
        operator = operators.get(type(node.ops[0]))
        if operator:
            left = _web_ast(node.left, line, local_vars, global_vars, local_lists, global_lists)
            right = _web_ast(node.comparators[0], line, local_vars, global_vars, local_lists, global_lists)
            return f"(({left}) {operator} ({right}))"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        name = node.func.id.lower()
        arguments = node.args
        if any(keyword.arg is not None for keyword in node.keywords):
            raise CompileError(f"line {line}: named function arguments are not supported")
        values = [
            _web_ast(arg, line, local_vars, global_vars, local_lists, global_lists)
            for arg in arguments
        ]
        if name == "random" and len(values) == 2:
            return f"(Math.random() * (({values[1]}) - ({values[0]})) + ({values[0]}))"
        if name == "key_pressed" and len(arguments) == 1 and isinstance(arguments[0], ast.Constant):
            return f"isKeyPressed({_json(str(arguments[0].value))})"
        if name == "touching" and len(arguments) == 1 and isinstance(arguments[0], ast.Constant):
            return f"isTouching(s,{_json(str(arguments[0].value))})"
        if name == "distance_to" and len(arguments) == 1 and isinstance(arguments[0], ast.Constant):
            return f"distanceTo(s,{_json(str(arguments[0].value))})"
        if name == "list_length" and len(arguments) == 1 and isinstance(arguments[0], ast.Constant):
            list_name = str(arguments[0].value)
            if list_name not in local_lists and list_name not in global_lists:
                raise CompileError(f"line {line}: list '{list_name}' is not declared")
            return f"readList(s,{_json(list_name)}).length"
        if name == "list_contains" and len(arguments) == 2 and isinstance(arguments[1], ast.Constant):
            list_name = str(arguments[1].value)
            if list_name not in local_lists and list_name not in global_lists:
                raise CompileError(f"line {line}: list '{list_name}' is not declared")
            return f"readList(s,{_json(list_name)}).includes({values[0]})"
        math_names = {
            "abs": "abs", "floor": "floor", "ceiling": "ceil", "sqrt": "sqrt",
            "sin": "sin", "cos": "cos", "tan": "tan", "asin": "asin",
            "acos": "acos", "atan": "atan", "ln": "log", "log": "log10",
        }
        if name in math_names and len(values) == 1:
            value = values[0]
            if name in ("sin", "cos", "tan"):
                return f"Math.{math_names[name]}(({value}) * Math.PI / 180)"
            if name in ("asin", "acos", "atan"):
                return f"(Math.{math_names[name]}({value}) * 180 / Math.PI)"
            return f"Math.{math_names[name]}({value})"
    raise CompileError(f"line {line}: expression is not supported by the browser target")


def _web_statements(nodes, local_vars, global_vars, local_lists, global_lists, depth=0):
    lines = []
    pad = "  " * depth

    def expression(text, line):
        return _web_expression(text, line, local_vars, global_vars, local_lists, global_lists)

    for node in nodes:
        kind = node["kind"]
        line = node["line"]
        guard = f"{pad}if (stopAll || s.stopped) return;\n"
        if kind == "if":
            condition = expression(node["expr"], line)
            lines.append(f"{guard}{pad}if ({condition}) {{\n")
            lines.extend(_web_statements(node["body"], local_vars, global_vars, local_lists, global_lists, depth + 1))
            if "else" in node:
                lines.append(f"{pad}}} else {{\n")
                lines.extend(_web_statements(node["else"], local_vars, global_vars, local_lists, global_lists, depth + 1))
            lines.append(f"{pad}}}\n")
        elif kind == "repeat":
            count = expression(node["expr"], line)
            lines.append(f"{pad}for (let i=0, limit=Math.max(0,Math.floor({count})); i<limit && !stopAll && !s.stopped; i++) {{\n")
            lines.extend(_web_statements(node["body"], local_vars, global_vars, local_lists, global_lists, depth + 1))
            lines.append(f"{pad}}}\n")
        elif kind == "forever":
            lines.append(f"{pad}while (!stopAll && !s.stopped) {{\n")
            lines.extend(_web_statements(node["body"], local_vars, global_vars, local_lists, global_lists, depth + 1))
            lines.append(f"{pad}  await delay(16);\n{pad}}}\n")
        elif kind == "repeat_until":
            condition = expression(node["expr"], line)
            lines.append(f"{pad}while (!({condition}) && !stopAll && !s.stopped) {{\n")
            lines.extend(_web_statements(node["body"], local_vars, global_vars, local_lists, global_lists, depth + 1))
            lines.append(f"{pad}  await delay(16);\n{pad}}}\n")
        elif kind == "move":
            amount = expression(node["expr"], line)
            lines.append(f"{guard}{pad}s.x += ({amount}) * Math.sin(s.direction * Math.PI / 180);\n")
            lines.append(f"{pad}s.y += ({amount}) * Math.cos(s.direction * Math.PI / 180);\n")
        elif kind == "turn":
            lines.append(f"{guard}{pad}s.direction += ({expression(node['expr'], line)});\n")
        elif kind == "point":
            lines.append(f"{guard}{pad}s.direction = ({expression(node['expr'], line)});\n")
        elif kind == "go_to":
            lines.append(f"{guard}{pad}s.x = ({expression(node['x'], line)});\n")
            lines.append(f"{pad}s.y = ({expression(node['y'], line)});\n")
        elif kind in ("set_x", "set_y"):
            axis = "x" if kind == "set_x" else "y"
            lines.append(f"{guard}{pad}s.{axis} = ({expression(node['expr'], line)});\n")
        elif kind in ("change_x", "change_y"):
            axis = "x" if kind == "change_x" else "y"
            lines.append(f"{guard}{pad}s.{axis} += ({expression(node['expr'], line)});\n")
        elif kind == "wait":
            lines.append(f"{guard}{pad}await delay(Math.max(0,Number({expression(node['expr'], line)}))*1000);\n")
        elif kind in ("set", "change"):
            value = expression(node["expr"], line)
            operation = "setVar" if kind == "set" else "changeVar"
            lines.append(f"{guard}{pad}{operation}(s,{_json(node['name'])},{value});\n")
        elif kind == "list_add":
            value = expression(node["expr"], line)
            lines.append(f"{guard}{pad}readList(s,{_json(node['name'])}).push({value});\n")
        elif kind == "list_delete_all":
            lines.append(f"{guard}{pad}readList(s,{_json(node['name'])}).length = 0;\n")
        elif kind in ("say", "think", "say_for", "think_for"):
            value = expression(node["expr"], line)
            style = "think" if kind in ("think", "think_for") else "say"
            lines.append(f"{guard}{pad}s.bubble = {{text:String({value}),kind:{_json(style)},id:++bubbleId}};\n")
            if kind in ("say_for", "think_for"):
                duration = expression(node["duration"], line)
                lines.append(f"{pad}await delay(Math.max(0,Number({duration}))*1000);\n")
                lines.append(f"{pad}if (s.bubble) s.bubble = null;\n")
        elif kind == "show":
            lines.append(f"{guard}{pad}s.visible = true;\n")
        elif kind == "hide":
            lines.append(f"{guard}{pad}s.visible = false;\n")
        elif kind == "set_size":
            lines.append(f"{guard}{pad}s.size = ({expression(node['expr'], line)});\n")
        elif kind == "change_size":
            lines.append(f"{guard}{pad}s.size += ({expression(node['expr'], line)});\n")
        elif kind == "next_costume":
            lines.append(f"{guard}{pad}s.costume = (s.costume + 1) % s.costumes.length;\n")
        elif kind == "switch_costume":
            value = expression(node["expr"], line)
            lines.append(f"{guard}{pad}{{ const i=s.costumes.findIndex(c=>c.name===String({value})); if(i>=0)s.costume=i; }}\n")
        elif kind == "broadcast":
            value = _literal_text(node["expr"], line)
            lines.append(f"{guard}{pad}startEvent('message',{_json(value)});\n")
        elif kind == "play_sound":
            if _literal_text(node["expr"], line).lower() != "beep":
                raise CompileError(f"line {line}: browser projects only include the generated 'beep' sound")
            lines.append(f"{guard}{pad}playBeep();\n")
        elif kind == "stop":
            lines.append(f"{pad}stopAll = true; s.stopped = true; return;\n")
        elif kind in ("pen_down", "pen_up", "pen_clear", "clone", "delete_clone", "switch_backdrop"):
            raise CompileError(f"line {line}: '{kind}' is not available in browser projects yet")
        else:
            raise CompileError(f"line {line}: '{kind}' is not available in browser projects")
    return lines


def compile_web(source, asset_base, html=False):
    project, media = compile_source(source, asset_base=asset_base)
    root = _parse_source(source)
    sprite_nodes = [node for node in root if node["kind"] == "sprite" and not node.get("implicit")]
    if not sprite_nodes:
        sprite_nodes = [node for node in root if node["kind"] == "sprite"]

    stage = project["targets"][0]
    global_vars = {name: value[1] for name, value in stage["variables"].items()}
    global_lists = set(stage["lists"])
    specs = []
    for node, target in zip(sprite_nodes, project["targets"][1:]):
        if any(script["event"] == "clone" for script in node["body"] if script["kind"] == "event"):
            clone_script = next(script for script in node["body"] if script["kind"] == "event" and script["event"] == "clone")
            raise CompileError(f"line {clone_script['line']}: clone events are not available in browser projects yet")
        local_vars = {name: value[1] for name, value in target["variables"].items()}
        local_lists = set(target["lists"])
        scripts = []
        for script in node["body"]:
            if script["kind"] != "event":
                continue
            event = _event_key(script)
            if event is None:
                raise CompileError(f"line {script['line']}: this event is not available in browser projects")
            event_name, event_value = event
            body = _web_statements(
                script.get("body", []), set(local_vars), set(global_vars),
                local_lists, global_lists, 3,
            )
            scripts.append(
                "      {event:"
                + _json(event_name)
                + ",value:"
                + _json(event_value)
                + ",run:async s=>{\n"
                + "".join(body)
                + "      }},\n"
            )
        costume = target["costumes"][0]
        source_uri = _data_uri(costume["md5ext"], media)
        specs.append(
            "    {name:"
            + _json(node["name"])
            + f",x:{target.get('x', 0)},y:{target.get('y', 0)},direction:{target.get('direction', 90)},size:{target.get('size', 100)},visible:true,"
            + "vars:"
            + _json(local_vars)
            + ",lists:"
            + _json({name: [] for name in local_lists})
            + ",costume:0,costumes:[{name:"
            + _json(costume["name"])
            + ",src:"
            + _json(source_uri)
            + f",width:{costume['rotationCenterX'] * 2},height:{costume['rotationCenterY'] * 2}}}],scripts:[\n"
            + "".join(scripts)
            + "    ]},\n"
        )

    sound = project["targets"][1]["sounds"][0]
    beep_uri = _data_uri(sound["md5ext"], media)
    code = _web_runtime(
        title=next((node["name"] for node in root if node["kind"] == "project"), "ScratchCode"),
        globals_=global_vars,
        lists={name: [] for name in global_lists},
        sprite_specs="".join(specs),
        beep_uri=beep_uri,
    )
    if not html:
        return code
    title = html_escape(next((node["name"] for node in root if node["kind"] == "project"), "ScratchCode"))
    inline_code = re.sub(r"</script", r"<\\/script", code, flags=re.IGNORECASE)
    return (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n"
        "<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{title}</title>\n<style>{_WEB_CSS}</style>\n</head>\n"
        "<body><main id=\"scratchcode\"></main>\n"
        f"<script>\n{inline_code}\n</script>\n</body>\n</html>\n"
    )


def html_escape(value):
    return html.escape(value, quote=True)


def _web_runtime(title, globals_, lists, sprite_specs, beep_uri):
    return f'''(() => {{
  "use strict";
  const GAME_TITLE = {_json(title)};
  const STYLE = {_json(_WEB_CSS)};
  const globalVars = {_json(globals_)};
  const globalLists = {_json(lists)};
  const beepSource = {_json(beep_uri)};
  let stopAll = false;
  let bubbleId = 0;
  let startedAt = performance.now();
  const keys = new Set();
  const pointer = {{x:0,y:0,down:false}};
  const sprites = [
{sprite_specs}  ].map(spec => ({{
    ...spec, stopped:false, bubble:null, image:new Image()
  }}));

  function delay(ms) {{ return new Promise(resolve => setTimeout(resolve, ms)); }}
  function readVar(sprite, name) {{
    return Object.prototype.hasOwnProperty.call(sprite.vars,name) ? sprite.vars[name] : globalVars[name];
  }}
  function setVar(sprite, name, value) {{
    if (Object.prototype.hasOwnProperty.call(sprite.vars,name)) sprite.vars[name] = value;
    else globalVars[name] = value;
  }}
  function changeVar(sprite, name, value) {{ setVar(sprite,name,(Number(readVar(sprite,name))||0)+(Number(value)||0)); }}
  function readList(sprite, name) {{
    if (Object.prototype.hasOwnProperty.call(sprite.lists,name)) return sprite.lists[name];
    if (!Object.prototype.hasOwnProperty.call(globalLists,name)) globalLists[name] = [];
    return globalLists[name];
  }}
  function normalizeKey(key) {{
    const value=String(key).toLowerCase();
    return ({{" ":"space","arrowup":"up arrow","arrowdown":"down arrow","arrowleft":"left arrow","arrowright":"right arrow","enter":"enter"}})[value]||value;
  }}
  function isKeyPressed(key) {{ return keys.has(normalizeKey(key)); }}
  function dimensions(sprite) {{
    const costume=sprite.costumes[sprite.costume]||sprite.costumes[0];
    const image=sprite.image;
    const width=(image.naturalWidth||costume.width)*sprite.size/100;
    const height=(image.naturalHeight||costume.height)*sprite.size/100;
    return {{width,height}};
  }}
  function isTouching(sprite, target) {{
    const name=String(target).toLowerCase();
    const size=dimensions(sprite);
    if(name==="edge") return sprite.x-size.width/2 < -240 || sprite.x+size.width/2 > 240 || sprite.y-size.height/2 < -180 || sprite.y+size.height/2 > 180;
    let other;
    if(name==="mouse-pointer") other={{x:pointer.x,y:pointer.y,size:{{width:1,height:1}}}};
    else other=sprites.find(item=>item!==sprite&&item.name.toLowerCase()===name);
    if(!other) return false;
    const otherSize=other.size||dimensions(other);
    return Math.abs(sprite.x-other.x)<(size.width+otherSize.width)/2 && Math.abs(sprite.y-other.y)<(size.height+otherSize.height)/2;
  }}
  function distanceTo(sprite, target) {{
    const name=String(target).toLowerCase();
    const other=name==="mouse-pointer" ? {{x:pointer.x,y:pointer.y}} : sprites.find(item=>item.name.toLowerCase()===name);
    return other ? Math.hypot(sprite.x-other.x,sprite.y-other.y) : 0;
  }}
  function startEvent(event, value, onlySprite=null) {{
    if(stopAll) return;
    for(const sprite of sprites) {{
      if(onlySprite && sprite!==onlySprite) continue;
      for(const script of sprite.scripts) {{
        if(script.event===event && (script.value===null || script.value===value)) {{
          Promise.resolve(script.run(sprite)).catch(error=>console.error("ScratchCode script error:",error));
        }}
      }}
    }}
  }}
  function drawBubble(ctx, sprite, x, y, width, height) {{
    if(!sprite.bubble) return;
    ctx.font="14px system-ui, sans-serif";
    const text=sprite.bubble.text;
    const boxWidth=Math.min(210,Math.max(70,ctx.measureText(text).width+20));
    const boxHeight=32;
    const left=Math.max(4,Math.min(480-boxWidth-4,x+width/2-boxWidth/2));
    const top=Math.max(4,y-height/2-boxHeight-10);
    ctx.fillStyle="#fff"; ctx.strokeStyle="#444"; ctx.lineWidth=1;
    ctx.beginPath(); ctx.roundRect(left,top,boxWidth,boxHeight,8); ctx.fill(); ctx.stroke();
    ctx.fillStyle="#222"; ctx.textAlign="center"; ctx.textBaseline="middle";
    ctx.fillText(text,left+boxWidth/2,top+boxHeight/2,boxWidth-12);
  }}
  let canvas,ctx;
  function render() {{
    if(!ctx) return;
    ctx.clearRect(0,0,480,360);
    for(const sprite of sprites) {{
      if(!sprite.visible) continue;
      const costume=sprite.costumes[sprite.costume]||sprite.costumes[0];
      const {{width,height}}=dimensions(sprite);
      const x=240+sprite.x-width/2, y=180-sprite.y-height/2;
      if(sprite.image.complete) ctx.drawImage(sprite.image,x,y,width,height);
      drawBubble(ctx,sprite,x,y,width,height);
    }}
    requestAnimationFrame(render);
  }}
  function boot() {{
    let root=document.getElementById("scratchcode");
    if(!root) {{ root=document.createElement("main"); root.id="scratchcode"; document.body.appendChild(root); }}
    if(!document.getElementById("scratchcode-style")) {{
      const style=document.createElement("style"); style.id="scratchcode-style"; style.textContent=STYLE; document.head.appendChild(style);
    }}
    root.innerHTML='<div class="scratchcode-toolbar"><strong></strong><button type="button">Green flag</button></div><canvas class="scratchcode-canvas" width="480" height="360" aria-label="ScratchCode project"></canvas>';
    root.querySelector("strong").textContent=GAME_TITLE;
    canvas=root.querySelector("canvas"); ctx=canvas.getContext("2d");
    for(const sprite of sprites) {{
      sprite.image.src=sprite.costumes[0].src;
      sprite.image.onload=()=>render();
    }}
    const toStage=(event)=>{{
      const rect=canvas.getBoundingClientRect();
      pointer.x=(event.clientX-rect.left)*480/rect.width-240;
      pointer.y=180-(event.clientY-rect.top)*360/rect.height;
    }};
    canvas.addEventListener("pointermove",toStage);
    canvas.addEventListener("pointerdown",event=>{{ pointer.down=true; toStage(event); }});
    window.addEventListener("pointerup",()=>pointer.down=false);
    canvas.addEventListener("click",event=>{{
      toStage(event);
      for(const sprite of [...sprites].reverse()) {{
        if(!sprite.visible) continue;
        const size=dimensions(sprite);
        if(Math.abs(pointer.x-sprite.x)<=size.width/2&&Math.abs(pointer.y-sprite.y)<=size.height/2) {{
          startEvent("clicked",null,sprite); break;
        }}
      }}
    }});
    window.addEventListener("keydown",event=>{{
      const key=normalizeKey(event.key);
      const fresh=!keys.has(key); keys.add(key);
      if(fresh) startEvent("key",key);
    }});
    window.addEventListener("keyup",event=>keys.delete(normalizeKey(event.key)));
    root.querySelector("button").addEventListener("click",()=>{{
      stopAll=false; sprites.forEach(sprite=>sprite.stopped=false);
      startedAt=performance.now(); startEvent("flag",null);
    }});
    render();
  }}
  function playBeep() {{ const audio=new Audio(beepSource); audio.play().catch(error=>console.warn("Could not play sound:",error)); }}
  if(document.readyState==="loading") document.addEventListener("DOMContentLoaded",boot,{{once:true}});
  else boot();
}})();
'''


def _discord_embed(node, sprite_assets):
    values = {}
    fields = []
    for item in node.get("body", []):
        if item["kind"] == "embed_timestamp":
            if values.get("timestamp"):
                raise CompileError(f"line {item['line']}: duplicate embed field 'timestamp'")
            values["timestamp"] = True
            continue
        if item["kind"] != "embed_field":
            raise CompileError(f"line {item['line']}: embeds can contain only embed fields")
        key = "color" if item["field"] == "colour" else item["field"]
        if key == "field":
            name = item["name"]
            value = _literal_text(item["expr"], item["line"])
            if not name or len(name) > 256 or not value or len(value) > 1024:
                raise CompileError(f"line {item['line']}: embed field names/values must be 1-256/1-1024 characters")
            fields.append({"name": name, "value": value, "inline": item.get("inline", False)})
            continue
        if key in values:
            raise CompileError(f"line {item['line']}: duplicate embed field '{key}'")
        values[key] = _literal_text(item["expr"], item["line"])
        limits = {
            "title": 256, "description": 4096, "footer": 2048, "author": 256,
            "url": 2048, "footer_icon": 2048, "author_icon": 2048,
        }
        if key in limits and len(values[key]) > limits[key]:
            raise CompileError(f"line {item['line']}: embed {key} exceeds {limits[key]} characters")
    if not values.get("title") and not values.get("description") and not fields:
        raise CompileError(f"line {node['line']}: embed needs a title, description, or at least one field")
    if len(fields) > 25:
        raise CompileError(f"line {node['line']}: Discord embeds support at most 25 fields")
    total = sum(
        len(value) for key, value in values.items()
        if key not in ("image", "thumbnail", "color", "timestamp", "footer_icon", "author_icon", "url")
    )
    total += sum(len(field["name"]) + len(field["value"]) for field in fields)
    if total > 6000:
        raise CompileError(f"line {node['line']}: embed text exceeds Discord's 6000-character limit")
    if "color" in values:
        color = values["color"].lstrip("#")
        if not re.fullmatch(r"[0-9a-fA-F]{6}", color):
            raise CompileError(f"line {node['line']}: embed color must be a six-digit hex value such as '#5865F2'")
        values["color"] = int(color, 16)
    for key in ("image", "thumbnail"):
        if key in values and values[key] not in sprite_assets:
            raise CompileError(f"line {node['line']}: embed {key} sprite '{values[key]}' is not declared")
    for key in ("url", "footer_icon", "author_icon"):
        if key in values and not re.match(r"^https?://", values[key], re.IGNORECASE):
            raise CompileError(f"line {node['line']}: embed {key} must start with http:// or https://")
    if "footer_icon" in values and not values.get("footer"):
        raise CompileError(f"line {node['line']}: footer_icon requires a footer")
    if "author_icon" in values and not values.get("author"):
        raise CompileError(f"line {node['line']}: author_icon requires an author")
    values["fields"] = fields
    return values


def compile_discord(source, asset_base):
    root = _parse_source(source)
    bots = [node for node in root if node["kind"] == "bot"]
    if len(bots) != 1:
        raise CompileError("Discord projects need exactly one `bot \"Name\"` declaration")
    invalid = [
        node for node in root
        if node["kind"] not in ("bot", "bot_prefix", "project", "event", "sprite")
    ]
    if invalid:
        raise CompileError(
            f"line {invalid[0]['line']}: Discord projects use bot handlers and prefix declarations, not Scratch declarations"
        )
    prefixes = []
    for node in (item for item in root if item["kind"] == "bot_prefix"):
        prefix = node["value"]
        if not prefix or len(prefix) > 5 or any(character.isspace() for character in prefix):
            raise CompileError(f"line {node['line']}: prefixes must be 1-5 non-space characters")
        if prefix in prefixes:
            raise CompileError(f"line {node['line']}: duplicate prefix '{prefix}'")
        prefixes.append(prefix)
    sprite_assets = {}
    filenames = set()
    for sprite in (node for node in root if node["kind"] == "sprite" and not node.get("implicit")):
        if sprite.get("body"):
            raise CompileError(f"line {sprite['line']}: Discord sprites are image assets; they cannot contain scripts")
        if not sprite.get("asset"):
            raise CompileError(f"line {sprite['line']}: Discord sprite assets need `from \"path.png\"`")
        asset_path = Path(asset_base) / sprite["asset"]
        if asset_path.suffix.lower() != ".png":
            raise CompileError(f"line {sprite['line']}: Discord sprite attachments must be PNG files")
        try:
            data = asset_path.read_bytes()
        except OSError as exc:
            raise CompileError(
                f"line {sprite['line']}: cannot read sprite asset '{sprite['asset']}': {exc.strerror}"
            ) from None
        _image_dimensions(data, "png", sprite["line"])
        filename = re.sub(r"[^A-Za-z0-9._-]+", "_", sprite["name"]).strip("._") or "sprite"
        filename += ".png"
        if filename.lower() in filenames:
            raise CompileError(f"line {sprite['line']}: sprite names must produce unique attachment filenames")
        filenames.add(filename.lower())
        sprite_assets[sprite["name"]] = {
            "filename": filename,
            "data": base64.b64encode(data).decode("ascii"),
        }

    handlers = [node for node in root if node["kind"] == "event"]
    if not handlers:
        raise CompileError("Discord projects need at least one bot event handler")
    message_handlers = []
    prefix_handlers = []
    slash_handlers = []
    reaction_handlers = []
    member_join_handlers = []
    button_handlers = []
    select_handlers = []
    seen_messages = set()
    seen_prefix_commands = set()
    seen_slash = set()
    seen_reactions = set()
    seen_member_join_channels = set()
    seen_component_handlers = set()
    component_definitions = {}
    for handler in handlers:
        if handler["event"] not in (
            "bot_message", "bot_prefix_command", "slash", "reaction", "member_join",
            "button_interaction", "select_interaction",
        ):
            raise CompileError(
                f"line {handler['line']}: unsupported Discord handler event '{handler['event']}'"
            )
        trigger = handler["value"]
        targets = {
            "bot_message": (message_handlers, seen_messages),
            "bot_prefix_command": (prefix_handlers, seen_prefix_commands),
            "slash": (slash_handlers, seen_slash),
            "reaction": (reaction_handlers, seen_reactions),
            "member_join": (member_join_handlers, seen_member_join_channels),
            "button_interaction": (button_handlers, seen_component_handlers),
            "select_interaction": (select_handlers, seen_component_handlers),
        }
        target, seen = targets[handler["event"]]
        command_names = [trigger, *handler.get("aliases", [])]
        if handler["event"] == "bot_prefix_command":
            if not prefixes:
                raise CompileError(
                    f"line {handler['line']}: declare at least one `prefix \"!\"` for prefix commands"
                )
            for command_name in command_names:
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", command_name):
                    raise CompileError(
                        f"line {handler['line']}: prefix command names and aliases must be 1-32 letters, numbers, '-' or '_'"
                    )
                normalized_name = command_name.casefold()
                if normalized_name in seen:
                    raise CompileError(
                        f"line {handler['line']}: duplicate prefix command or alias '{command_name}'"
                    )
                seen.add(normalized_name)
        elif trigger in seen:
            label = "member-join channel" if handler["event"] == "member_join" else "Discord trigger"
            raise CompileError(f"line {handler['line']}: duplicate {label} '{trigger}'")
        if handler["event"] != "bot_prefix_command":
            seen.add(trigger)
        if handler["event"] == "slash" and not re.fullmatch(r"[a-z0-9_-]{1,32}", trigger):
            raise CompileError(
                f"line {handler['line']}: slash command names must be 1-32 lowercase letters, numbers, '-' or '_'"
            )
        if handler["event"] == "reaction" and not trigger:
            raise CompileError(f"line {handler['line']}: reaction emoji cannot be empty")
        if handler["event"] == "member_join" and (not trigger or len(trigger) > 100):
            raise CompileError(f"line {handler['line']}: welcome channel names must be 1-100 characters")
        if handler["event"] == "slash":
            description = handler.get("description", "")
            if not description or len(description) > 100:
                raise CompileError(f"line {handler['line']}: slash descriptions must be 1-100 characters")
        if handler["event"] in ("button_interaction", "select_interaction"):
            if not trigger or len(trigger) > 100:
                raise CompileError(f"line {handler['line']}: component IDs must be 1-100 characters")
        actions = []
        sent = False
        member_action_seen = False
        member_dm_seen = False
        role_action_seen = False
        side_effects = {
            "bot_create_channel", "bot_delete_channel", "bot_rename_channel", "bot_set_topic",
            "bot_timeout_member", "bot_kick_member", "bot_ban_member",
            "bot_add_role", "bot_remove_role",
        }
        for statement in handler.get("body", []):
            kind = statement["kind"]
            if handler["event"] == "member_join" and kind in side_effects | {
                "bot_delete_reply", "bot_delete_trigger", "bot_pin_reply", "bot_unpin_reply",
                "bot_react",
            }:
                raise CompileError(
                    f"line {statement['line']}: member-join handlers can send replies or DMs, but cannot manage existing messages or server settings"
                )
            if sent and kind in side_effects:
                raise CompileError(
                    f"line {statement['line']}: perform this action before sending a response"
                )
            if kind in ("bot_reply", "bot_reply_no_mention"):
                actions.append({
                    "kind": "reply",
                    "text": _literal_text(statement["expr"], statement["line"]),
                    "suppress_mentions": kind == "bot_reply_no_mention",
                })
                sent = True
            elif kind == "bot_sprite":
                sprite_name = _literal_text(statement["expr"], statement["line"])
                if sprite_name not in sprite_assets:
                    raise CompileError(
                        f"line {statement['line']}: sprite '{sprite_name}' is not declared with a PNG asset"
                    )
                actions.append({"kind": "sprite", "name": sprite_name})
                sent = True
            elif kind == "embed":
                actions.append({"kind": "embed", "spec": _discord_embed(statement, sprite_assets)})
                sent = True
            elif kind == "bot_button":
                if handler["event"] not in ("bot_message", "bot_prefix_command", "slash", "reaction"):
                    raise CompileError(
                        f"line {statement['line']}: buttons can only be attached to a message, prefix, slash, or reaction response"
                    )
                component_id = statement["value"]
                label = statement["label"]
                style = statement["style"].lower()
                styles = {
                    "primary": "Primary", "secondary": "Secondary",
                    "success": "Success", "danger": "Danger",
                }
                if not component_id or len(component_id) > 100:
                    raise CompileError(f"line {statement['line']}: button IDs must be 1-100 characters")
                if not label or len(label) > 80:
                    raise CompileError(f"line {statement['line']}: button labels must be 1-80 characters")
                if style not in styles:
                    raise CompileError(
                        f"line {statement['line']}: button style must be primary, secondary, success, or danger"
                    )
                if component_id in component_definitions:
                    raise CompileError(f"line {statement['line']}: duplicate component ID '{component_id}'")
                component_definitions[component_id] = "button_interaction"
                actions.append({
                    "kind": "button", "id": component_id, "label": label,
                    "style": styles[style],
                })
            elif kind == "bot_select":
                if handler["event"] not in ("bot_message", "bot_prefix_command", "slash", "reaction"):
                    raise CompileError(
                        f"line {statement['line']}: select menus can only be attached to a message, prefix, slash, or reaction response"
                    )
                component_id = statement["value"]
                if not component_id or len(component_id) > 100:
                    raise CompileError(f"line {statement['line']}: select menu IDs must be 1-100 characters")
                if component_id in component_definitions:
                    raise CompileError(f"line {statement['line']}: duplicate component ID '{component_id}'")
                options = []
                option_values = set()
                for option in statement.get("body", []):
                    if option["kind"] != "bot_select_option":
                        raise CompileError(
                            f"line {option['line']}: select menus can contain only option statements"
                        )
                    label, value = option["label"], option["value"]
                    if not label or len(label) > 100 or not value or len(value) > 100:
                        raise CompileError(
                            f"line {option['line']}: select labels and values must be 1-100 characters"
                        )
                    if value in option_values:
                        raise CompileError(f"line {option['line']}: duplicate select value '{value}'")
                    option_values.add(value)
                    options.append({"label": label, "value": value})
                if not 1 <= len(options) <= 25:
                    raise CompileError(
                        f"line {statement['line']}: select menus need 1-25 options"
                    )
                component_definitions[component_id] = "select_interaction"
                actions.append({"kind": "select", "id": component_id, "options": options})
            elif kind == "bot_edit":
                if not sent:
                    raise CompileError(f"line {statement['line']}: use `edit` after a reply, embed, or sprite response")
                actions.append({"kind": "edit", "text": _literal_text(statement["expr"], statement["line"])})
            elif kind == "bot_delete_reply":
                actions.append({"kind": "delete_reply"})
                sent = False
            elif kind in ("bot_pin_reply", "bot_unpin_reply"):
                action_kind = "pin_reply" if kind == "bot_pin_reply" else "unpin_reply"
                actions.append({"kind": action_kind})
            elif kind == "bot_delete_trigger":
                if handler["event"] not in ("bot_message", "bot_prefix_command"):
                    raise CompileError(
                        f"line {statement['line']}: `delete_trigger` only works in an `on message` or prefix command handler"
                    )
                actions.append({"kind": "delete_trigger"})
            elif kind in ("bot_dm", "bot_react"):
                text = _literal_text(statement["expr"], statement["line"])
                if kind == "bot_react" and handler["event"] not in (
                    "bot_message", "bot_prefix_command", "reaction"
                ):
                    raise CompileError(
                        f"line {statement['line']}: `react` only works in a message, prefix command, or reaction handler"
                    )
                if kind == "bot_react" and not text:
                    raise CompileError(f"line {statement['line']}: reaction emoji cannot be empty")
                actions.append({
                    "kind": "dm" if kind == "bot_dm" else "react",
                    "text" if kind == "bot_dm" else "emoji": text,
                })
            elif kind == "bot_dm_member":
                if handler["event"] != "slash":
                    raise CompileError(
                        f"line {statement['line']}: `dm_member` requires a slash command with a selected member"
                    )
                if member_action_seen:
                    raise CompileError(
                        f"line {statement['line']}: `dm_member` cannot be combined with member moderation"
                    )
                actions.append({
                    "kind": "dm_member",
                    "text": _literal_text(statement["expr"], statement["line"]),
                })
                member_dm_seen = True
            elif kind in ("bot_add_role", "bot_remove_role"):
                if handler["event"] not in (
                    "bot_message", "bot_prefix_command", "reaction", "slash"
                ):
                    raise CompileError(
                        f"line {statement['line']}: role actions require a message, prefix command, reaction, or slash command"
                    )
                if member_action_seen:
                    raise CompileError(
                        f"line {statement['line']}: use role actions separately from member moderation"
                    )
                role_name = _literal_text(statement["expr"], statement["line"])
                if not role_name or len(role_name) > 100:
                    raise CompileError(f"line {statement['line']}: role names must be 1-100 characters")
                role_action_seen = True
                actions.append({
                    "kind": "add_role" if kind == "bot_add_role" else "remove_role",
                    "name": role_name,
                    "target": "selected_member" if handler["event"] == "slash" else "triggering_user",
                })
            elif kind in ("bot_create_channel", "bot_delete_channel", "bot_rename_channel"):
                channel_name = _literal_text(statement["expr"], statement["line"])
                if not channel_name or len(channel_name) > 100:
                    raise CompileError(f"line {statement['line']}: channel names must be 1-100 characters")
                action_kind = {
                    "bot_create_channel": "create_channel",
                    "bot_delete_channel": "delete_channel",
                    "bot_rename_channel": "rename_channel",
                }[kind]
                actions.append({"kind": action_kind, "name": channel_name})
            elif kind == "bot_set_topic":
                topic = _literal_text(statement["expr"], statement["line"])
                if len(topic) > 1024:
                    raise CompileError(f"line {statement['line']}: channel topics must be at most 1024 characters")
                actions.append({"kind": "set_topic", "topic": topic})
            elif kind in ("bot_timeout_member", "bot_kick_member", "bot_ban_member"):
                if handler["event"] != "slash":
                    raise CompileError(f"line {statement['line']}: member moderation actions require a slash command")
                if role_action_seen:
                    raise CompileError(
                        f"line {statement['line']}: use member moderation separately from role actions"
                    )
                if member_dm_seen:
                    raise CompileError(
                        f"line {statement['line']}: use member moderation separately from `dm_member`"
                    )
                if member_action_seen:
                    raise CompileError(f"line {statement['line']}: use only one member moderation action per slash command")
                member_action_seen = True
                if kind == "bot_timeout_member":
                    seconds = int(statement["seconds"])
                    if not 1 <= seconds <= 2_419_200:
                        raise CompileError(f"line {statement['line']}: timeout duration must be 1-2419200 seconds")
                    actions.append({"kind": "timeout_member", "seconds": seconds})
                elif kind == "bot_kick_member":
                    actions.append({"kind": "kick_member"})
                else:
                    actions.append({"kind": "ban_member"})
            else:
                if kind not in {
                    "bot_reply", "bot_reply_no_mention", "bot_sprite", "embed", "bot_edit", "bot_delete_reply",
                    "bot_delete_trigger", "bot_pin_reply", "bot_unpin_reply",
                    "bot_create_channel", "bot_delete_channel", "bot_rename_channel",
                    "bot_set_topic", "bot_timeout_member", "bot_kick_member", "bot_ban_member",
                    "bot_add_role", "bot_remove_role", "bot_dm", "bot_dm_member", "bot_react",
                }:
                    raise CompileError(
                        f"line {statement['line']}: unsupported Discord handler statement '{kind}'"
                    )
        if not actions:
            raise CompileError(f"line {handler['line']}: add a Discord response or action")
        component_count = sum(action["kind"] in ("button", "select") for action in actions)
        if component_count > 5:
            raise CompileError(
                f"line {handler['line']}: a response can contain at most 5 buttons and select menus"
            )
        if component_count and not sent:
            raise CompileError(f"line {handler['line']}: buttons and select menus need a reply, embed, or sprite response")
        if handler["event"] in ("slash", "button_interaction", "select_interaction") and not sent:
            label = "slash commands" if handler["event"] == "slash" else "component handlers"
            raise CompileError(
                f"line {handler['line']}: {label} need a reply, sprite, or embed response"
            )
        target.append((handler, actions))

    interaction_handlers = {
        "button_interaction": button_handlers,
        "select_interaction": select_handlers,
    }
    for interaction_type, configured_handlers in interaction_handlers.items():
        for handler, _actions in configured_handlers:
            declared_type = component_definitions.get(handler["value"])
            if declared_type != interaction_type:
                raise CompileError(
                    f"line {handler['line']}: no matching {interaction_type.replace('_interaction', '')} component declared for ID '{handler['value']}'"
                )
    declared_handlers = {
        handler["value"]: handler["event"]
        for handler in handlers
        if handler["event"] in ("button_interaction", "select_interaction")
    }
    for component_id, component_type in component_definitions.items():
        if declared_handlers.get(component_id) != component_type:
            raise CompileError(
                f"no matching {component_type.replace('_interaction', '')} handler declared for component ID '{component_id}'"
            )

    message_code = []
    for handler, actions in message_handlers:
        message_code.append(f"  [{_json(handler['value'])},async message=>{{\n")
        message_code.append("    const context=message;\n")
        message_code.append("    const user=message.author;\n")
        message_code.append("    let sentMessage=null;\n")
        message_code.extend(_discord_component_lines(actions))
        message_code.append(
            "    const sendMessage=async payload=>{"
            "if(handlerComponents.length)payload={...(typeof payload==='string'?{content:payload}:payload),components:handlerComponents};"
            "await requireBotChannelPermission(context,PermissionFlagsBits.SendMessages,'Send Messages');"
            "if(payload.files)await requireBotChannelPermission(context,PermissionFlagsBits.AttachFiles,'Attach Files');"
            "if(payload.embeds)await requireBotChannelPermission(context,PermissionFlagsBits.EmbedLinks,'Embed Links');"
            "sentMessage=await message.reply(payload);lastBotReplies.set(context.channelId,sentMessage);};\n"
        )
        message_code.append("    const editMessage=async payload=>{if(!sentMessage)throw new Error('No bot message to edit');sentMessage=await sentMessage.edit(payload);};\n")
        message_code.extend(_discord_action_lines(actions, sprite_assets))
        message_code.append("  }],\n")

    prefix_code = []
    for handler, actions in prefix_handlers:
        for command_name in [handler["value"], *handler.get("aliases", [])]:
            prefix_code.append(f"  [{_json(command_name.casefold())},async (message,parsed)=>{{\n")
            prefix_code.append("    const context=message;\n")
            prefix_code.append("    const user=message.author;\n")
            prefix_code.append("    context.prefix=parsed.prefix;\n")
            prefix_code.append("    context.prefixCommand=parsed.command;\n")
            prefix_code.append("    context.prefixArgs=parsed.args;\n")
            prefix_code.append("    context.prefixRawArgs=parsed.rawArgs;\n")
            prefix_code.append("    let sentMessage=null;\n")
            prefix_code.extend(_discord_component_lines(actions))
            prefix_code.append(
                "    const sendMessage=async payload=>{"
                "if(handlerComponents.length)payload={...(typeof payload==='string'?{content:payload}:payload),components:handlerComponents};"
                "await requireBotChannelPermission(context,PermissionFlagsBits.SendMessages,'Send Messages');"
                "if(payload.files)await requireBotChannelPermission(context,PermissionFlagsBits.AttachFiles,'Attach Files');"
                "if(payload.embeds)await requireBotChannelPermission(context,PermissionFlagsBits.EmbedLinks,'Embed Links');"
                "sentMessage=await message.reply(payload);lastBotReplies.set(context.channelId,sentMessage);};\n"
            )
            prefix_code.append("    const editMessage=async payload=>{if(!sentMessage)throw new Error('No bot message to edit');sentMessage=await sentMessage.edit(payload);};\n")
            prefix_code.extend(_discord_action_lines(actions, sprite_assets))
            prefix_code.append("  }],\n")

    reaction_code = []
    for handler, actions in reaction_handlers:
        reaction_code.append(f"  [{_json(handler['value'])},async (message,user)=>{{\n")
        reaction_code.append(
            "    const context={guild:message.guild,channel:message.channel,client:message.client,"
            "channelId:message.channelId,user,author:user};\n"
        )
        reaction_code.append("    let sentMessage=null;\n")
        reaction_code.extend(_discord_component_lines(actions))
        reaction_code.append(
            "    const sendMessage=async payload=>{"
            "if(handlerComponents.length)payload={...(typeof payload==='string'?{content:payload}:payload),components:handlerComponents};"
            "await requireBotChannelPermission(context,PermissionFlagsBits.SendMessages,'Send Messages');"
            "if(payload.files)await requireBotChannelPermission(context,PermissionFlagsBits.AttachFiles,'Attach Files');"
            "if(payload.embeds)await requireBotChannelPermission(context,PermissionFlagsBits.EmbedLinks,'Embed Links');"
            "sentMessage=await message.reply(payload);lastBotReplies.set(context.channelId,sentMessage);};\n"
        )
        reaction_code.append("    const editMessage=async payload=>{if(!sentMessage)throw new Error('No bot message to edit');sentMessage=await sentMessage.edit(payload);};\n")
        reaction_code.extend(_discord_action_lines(actions, sprite_assets))
        reaction_code.append("  }],\n")

    member_join_code = []
    for handler, actions in member_join_handlers:
        channel_name = handler["value"]
        member_join_code.append(f"  [{_json(channel_name)},async member=>{{\n")
        member_join_code.append("    const user=member.user;\n")
        member_join_code.append(
            "    const context={guild:member.guild,channel:await findUniqueTextChannel(member.guild,"
            f"{_json(channel_name)}),client,user,author:user,member}};\n"
        )
        member_join_code.append("    let sentMessage=null;\n")
        member_join_code.extend(_discord_component_lines(actions))
        member_join_code.append(
            "    const sendMessage=async payload=>{"
            "if(handlerComponents.length)payload={...(typeof payload==='string'?{content:payload}:payload),components:handlerComponents};"
            "await requireBotChannelPermission(context,PermissionFlagsBits.SendMessages,'Send Messages');"
            "if(payload.files)await requireBotChannelPermission(context,PermissionFlagsBits.AttachFiles,'Attach Files');"
            "if(payload.embeds)await requireBotChannelPermission(context,PermissionFlagsBits.EmbedLinks,'Embed Links');"
            "sentMessage=await context.channel.send(payload);"
            "lastBotReplies.set(context.channelId,sentMessage);};\n"
        )
        member_join_code.append("    const editMessage=async payload=>{if(!sentMessage)throw new Error('No bot message to edit');sentMessage=await sentMessage.edit(payload);};\n")
        member_join_code.extend(_discord_action_lines(actions, sprite_assets))
        member_join_code.append("  }],\n")

    slash_data = []
    slash_code = []
    for handler, actions in slash_handlers:
        command = handler["value"]
        description = handler.get("description", f"ScratchCode command: /{command}")
        member_action = next(
            (action["kind"] for action in actions if action["kind"] in (
                "timeout_member", "kick_member", "ban_member", "dm_member",
            )),
            None,
        )
        has_role_action = any(action["kind"] in ("add_role", "remove_role") for action in actions)
        member_option = ""
        if member_action or has_role_action:
            descriptions = {
                "timeout_member": "Member to timeout",
                "kick_member": "Member to kick",
                "ban_member": "Member to ban",
                "dm_member": "Member to send a direct message to",
            }
            if member_action == "dm_member" and has_role_action:
                option_description = "Member to message or update"
            else:
                option_description = descriptions[member_action] if member_action else "Member whose roles to update"
            member_option = (
                ".addUserOption(option=>option.setName(\"member\")"
                f".setDescription({_json(option_description)}).setRequired(true))"
            )
        slash_data.append(
            f"  new SlashCommandBuilder().setName({_json(command)}).setDescription({_json(description)})"
            f"{member_option}.toJSON(),\n"
        )
        slash_code.append(f"  [{_json(command)},async interaction=>{{\n")
        slash_code.append("    const context=interaction;\n")
        slash_code.append("    const user=interaction.user;\n")
        slash_code.append("    let sentMessage=null;\n")
        slash_code.extend(_discord_component_lines(actions))
        slash_code.append(
            "    const sendMessage=async payload=>{"
            "if(handlerComponents.length)payload={...(typeof payload==='string'?{content:payload}:payload),components:handlerComponents};"
            "await requireBotChannelPermission(context,PermissionFlagsBits.SendMessages,'Send Messages');"
            "if(payload.files)await requireBotChannelPermission(context,PermissionFlagsBits.AttachFiles,'Attach Files');"
            "if(payload.embeds)await requireBotChannelPermission(context,PermissionFlagsBits.EmbedLinks,'Embed Links');"
            "if(!interaction.replied&&!interaction.deferred){"
            "await interaction.reply(payload);sentMessage=await interaction.fetchReply();"
            "}else{sentMessage=await interaction.followUp(payload);}"
            "lastBotReplies.set(context.channelId,sentMessage);};\n"
        )
        slash_code.append("    const editMessage=async payload=>{if(!sentMessage)throw new Error('No bot message to edit');sentMessage=await sentMessage.edit(payload);};\n")
        slash_code.extend(_discord_action_lines(actions, sprite_assets))
        slash_code.append("  }],\n")

    button_code = []
    for handler, actions in button_handlers:
        button_code.append(f"  [{_json(handler['value'])},async interaction=>{{\n")
        button_code.append("    const context=interaction;\n")
        button_code.append("    const user=interaction.user;\n")
        button_code.append("    let sentMessage=null;\n")
        button_code.extend(_discord_component_lines(actions))
        button_code.append(
            "    const sendMessage=async payload=>{"
            "if(handlerComponents.length)payload={...(typeof payload==='string'?{content:payload}:payload),components:handlerComponents};"
            "await requireBotChannelPermission(context,PermissionFlagsBits.SendMessages,'Send Messages');"
            "if(payload.files)await requireBotChannelPermission(context,PermissionFlagsBits.AttachFiles,'Attach Files');"
            "if(payload.embeds)await requireBotChannelPermission(context,PermissionFlagsBits.EmbedLinks,'Embed Links');"
            "if(!interaction.replied&&!interaction.deferred){"
            "await interaction.reply(payload);sentMessage=await interaction.fetchReply();"
            "}else{sentMessage=await interaction.followUp(payload);}"
            "lastBotReplies.set(context.channelId,sentMessage);};\n"
        )
        button_code.append("    const editMessage=async payload=>{if(!sentMessage)throw new Error('No bot message to edit');sentMessage=await sentMessage.edit(payload);};\n")
        button_code.extend(_discord_action_lines(actions, sprite_assets))
        button_code.append("  }],\n")

    select_code = []
    for handler, actions in select_handlers:
        select_code.append(f"  [{_json(handler['value'])},async interaction=>{{\n")
        select_code.append("    const context=interaction;\n")
        select_code.append("    const user=interaction.user;\n")
        select_code.append("    let sentMessage=null;\n")
        select_code.extend(_discord_component_lines(actions))
        select_code.append(
            "    const sendMessage=async payload=>{"
            "if(handlerComponents.length)payload={...(typeof payload==='string'?{content:payload}:payload),components:handlerComponents};"
            "await requireBotChannelPermission(context,PermissionFlagsBits.SendMessages,'Send Messages');"
            "if(payload.files)await requireBotChannelPermission(context,PermissionFlagsBits.AttachFiles,'Attach Files');"
            "if(payload.embeds)await requireBotChannelPermission(context,PermissionFlagsBits.EmbedLinks,'Embed Links');"
            "if(!interaction.replied&&!interaction.deferred){"
            "await interaction.reply(payload);sentMessage=await interaction.fetchReply();"
            "}else{sentMessage=await interaction.followUp(payload);}"
            "lastBotReplies.set(context.channelId,sentMessage);};\n"
        )
        select_code.append("    const editMessage=async payload=>{if(!sentMessage)throw new Error('No bot message to edit');sentMessage=await sentMessage.edit(payload);};\n")
        select_code.extend(_discord_action_lines(actions, sprite_assets))
        select_code.append("  }],\n")

    wants_messages = bool(message_handlers or prefix_handlers)
    intents = ["GatewayIntentBits.Guilds"]
    if wants_messages:
        intents.extend(["GatewayIntentBits.GuildMessages", "GatewayIntentBits.MessageContent"])
    if reaction_handlers:
        intents.append("GatewayIntentBits.GuildMessageReactions")
    if member_join_handlers:
        intents.append("GatewayIntentBits.GuildMembers")
    partials = (
        "[Partials.Message,Partials.Channel,Partials.Reaction]"
        if reaction_handlers else "[]"
    )
    message_listener = ""
    if wants_messages:
        message_listener = '''client.on(Events.MessageCreate, async message => {
  if (message.author.bot) return;
  try {
    const exactHandler=messageHandlers.get(message.content);
    if (exactHandler) {
      await exactHandler(message);
      return;
    }
    for (const prefix of prefixes) {
      if (!message.content.startsWith(prefix)) continue;
      const parsed=parsePrefixCommand(message.content.slice(prefix.length));
      if (!parsed || !parsed.command) continue;
      const handler=prefixHandlers.get(parsed.command.toLowerCase());
      if (!handler) continue;
      parsed.prefix=prefix;
      await handler(message,parsed);
      return;
    }
  } catch (error) {
    console.error("Message handler failed:", error);
    if (error instanceof ScratchCodePermissionError) {
      await message.reply({content:error.message,allowedMentions:{parse:[]}}).catch(console.error);
    } else {
      await message.reply({content:"Command failed.",allowedMentions:{parse:[]}}).catch(console.error);
    }
  }
});
'''
    prefix_values = sorted(prefixes, key=len, reverse=True)
    slash_listener = ""
    if slash_handlers or button_handlers or select_handlers:
        slash_listener = '''client.on(Events.InteractionCreate, async interaction => {
  let handler;
  if(interaction.isChatInputCommand()) handler=slashHandlers.get(interaction.commandName);
  else if(interaction.isButton()) handler=buttonHandlers.get(interaction.customId);
  else if(interaction.isStringSelectMenu()) handler=selectHandlers.get(interaction.customId);
  else return;
  if (handler) {
    try { await handler(interaction); }
    catch (error) {
      console.error("Discord interaction failed:", error);
      const content=error instanceof ScratchCodePermissionError?error.message:"Command failed.";
      if (interaction.replied || interaction.deferred) {
        await interaction.followUp({content,ephemeral:true,allowedMentions:{parse:[]}}).catch(console.error);
      } else {
        await interaction.reply({content,ephemeral:true,allowedMentions:{parse:[]}}).catch(console.error);
      }
    }
  }
});
'''
    reaction_listener = ""
    if reaction_handlers:
        reaction_listener = '''client.on(Events.MessageReactionAdd, async (reaction,user) => {
  try {
    if (user.bot) return;
    if (reaction.partial) reaction=await reaction.fetch();
    let message=reaction.message;
    if (message.partial) message=await message.fetch();
    const handler=reactionHandlers.get(reaction.emoji.toString());
    if (handler) await handler(message,user);
  } catch (error) {
    console.error("Reaction handler failed:",error);
  }
});
'''
    member_join_listener = ""
    if member_join_handlers:
        member_join_listener = '''client.on(Events.GuildMemberAdd, async member => {
  for (const handler of memberJoinHandlers.values()) {
    try { await handler(member); }
    catch (error) { console.error("Member-join handler failed:",error); }
  }
});
'''
    registration = ""
    if slash_handlers:
        registration = '''  const rest = new REST({version:"10"}).setToken(token);
  const clientId=process.env.DISCORD_CLIENT_ID||process.env.CLIENT_ID||ready.application.id;
  const guildId=process.env.DISCORD_GUILD_ID||process.env.GUILD_ID;
  const commandRoute=guildId
    ? Routes.applicationGuildCommands(clientId,guildId)
    : Routes.applicationCommands(clientId);
  try {
    await rest.put(commandRoute, {body:slashCommands});
    console.log(guildId ? "Registered guild slash commands." : "Registered global slash commands.");
  } catch (error) {
    console.error("Could not register slash commands:", error);
    process.exitCode = 1;
  }
'''
    sprite_data = [
        f"  [{_json(name)},{{filename:{_json(asset['filename'])},data:{_json(asset['data'])}}}],\n"
        for name, asset in sprite_assets.items()
    ]
    return f'''// Generated by ScratchCode. Install discord.js v14 and configure env.token.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const {{
  ActionRowBuilder, AttachmentBuilder, ButtonBuilder, ButtonStyle, ChannelType, Client,
  EmbedBuilder, Events, GatewayIntentBits, Partials, PermissionFlagsBits, REST, Routes,
  SlashCommandBuilder, StringSelectMenuBuilder, StringSelectMenuOptionBuilder
}} = require("discord.js");

function loadEnvFile() {{
  const override=process.env.SCRATCHCODE_ENV_FILE;
  const candidates=override
    ? [path.resolve(override)]
    : [
        path.resolve(process.cwd(),"env.token"),
        path.resolve(__dirname,"env.token"),
        path.resolve(__dirname,"../../env.token")
      ];
  const envFile=candidates.find(file=>fs.existsSync(file));
  if(!envFile) {{
    if(override) throw new Error("SCRATCHCODE_ENV_FILE does not point to an existing file");
    return;
  }}
  const lines=fs.readFileSync(envFile,"utf8").split(/\\r?\\n/);
  for(let index=0;index<lines.length;index++) {{
    let line=lines[index].trim();
    if(!line||line.startsWith("#")) continue;
    if(line.startsWith("export ")) line=line.slice(7).trim();
    const equals=line.indexOf("=");
    if(equals<1) throw new Error("Invalid env.token line "+(index+1)+": expected NAME=value");
    const name=line.slice(0,equals).trim();
    let value=line.slice(equals+1).trim();
    if(!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) {{
      throw new Error("Invalid variable name on env.token line "+(index+1));
    }}
    if((value.startsWith('"')&&value.endsWith('"'))||(value.startsWith("'")&&value.endsWith("'"))) {{
      value=value.slice(1,-1);
    }}
    if(process.env[name]===undefined) process.env[name]=value;
  }}
}}
try {{
  loadEnvFile();
}} catch(error) {{
  console.error("Could not load env.token:",error.message);
  process.exit(1);
}}

const token = process.env.DISCORD_TOKEN;
if (!token) {{
  console.error("Set DISCORD_TOKEN in env.token or in the environment before starting this bot.");
  process.exit(1);
}}

class ScratchCodePermissionError extends Error {{}}
async function requireGuildPermission(context, permission, label, actionChannel=context.channel) {{
  if(!context.guild) throw new ScratchCodePermissionError(label+" is only available in a server.");
  const [actorMember,botMember]=await Promise.all([
    context.guild.members.fetch(context.user?.id||context.author.id),
    context.guild.members.fetch(context.client.user.id)
  ]);
  const actorPermissions=actionChannel?.permissionsFor?.(actorMember)||actorMember.permissions;
  const botPermissions=actionChannel?.permissionsFor?.(botMember)||botMember.permissions;
  if(!actorPermissions?.has(permission)) {{
    throw new ScratchCodePermissionError("You need "+label+" permission to use this action.");
  }}
  if(!botPermissions?.has(permission)) {{
    throw new ScratchCodePermissionError("The bot needs "+label+" permission to perform this action.");
  }}
}}
async function requireBotChannelPermission(context, permission, label) {{
  if(!context.guild) return;
  const botMember=await context.guild.members.fetch(context.client.user.id);
  const permissions=context.channel?.permissionsFor?.(botMember)||botMember.permissions;
  if(!permissions?.has(permission)) {{
    throw new ScratchCodePermissionError("The bot needs "+label+" permission in this channel.");
  }}
}}
function renderText(text,context,user) {{
  const member=context.options?.getMember?.("member")||context.member
    ||context.guild?.members.cache.get(user.id);
  const args=context.prefixArgs||[];
  const values={{
    user:context.guild?.members.cache.get(user.id)?.displayName||user.globalName||user.username,
    user_mention:"<@"+user.id+">",
    user_id:user.id,
    member:member?.displayName||user.globalName||user.username,
    member_mention:member?.user?.id?"<@"+member.user.id+">":"<@"+user.id+">",
    member_id:member?.user?.id||user.id,
    server:context.guild?.name||"",
    server_id:context.guild?.id||"",
    member_count:context.guild?.memberCount??"",
    channel:context.channel?.name||"",
    channel_id:context.channelId||"",
    prefix:context.prefix||"",
    command:context.prefixCommand||"",
    args:args.join(" "),
    raw_args:context.prefixRawArgs||"",
    arg_count:String(args.length),
    selection:context.values?.[0]||"",
    selection_values:context.values?.join(", ")||""
  }};
  return text.replace(/\\{{(user|user_mention|user_id|member|member_mention|member_id|server|server_id|member_count|channel|channel_id|prefix|command|args|raw_args|arg_count|selection|selection_values|arg\\d+)\\}}/g,
    (_,key)=>{{
      const argument=key.match(/^arg(\\d+)$/);
      return String(argument?args[Number(argument[1])-1]??"":values[key]??"");
    }});
}}
function parsePrefixCommand(content) {{
  const tokens=[];
  let token="";
  let quote=null;
  let escaped=false;
  let started=false;
  let commandEnd=-1;
  for(let index=0;index<content.length;index++) {{
    const character=content[index];
    if(escaped){{token+=character;escaped=false;continue;}}
    if(quote&&character==="\\\\"){{escaped=true;continue;}}
    if(quote) {{
      if(character===quote)quote=null;
      else token+=character;
      started=true;
    }} else if(character==="\\\""||character==="'") {{
      quote=character;
      started=true;
    }} else if(/\\s/.test(character)) {{
      if(started) {{
        tokens.push(token);
        token="";
        started=false;
        if(commandEnd<0)commandEnd=index;
      }}
    }} else {{
      token+=character;
      started=true;
    }}
  }}
  if(quote)return null;
  if(started)tokens.push(token);
  if(!tokens.length)return null;
  if(commandEnd<0)commandEnd=content.length;
  return {{command:tokens[0],args:tokens.slice(1),rawArgs:content.slice(commandEnd).trim()}};
}}
async function findUniqueTextChannel(guild,name) {{
  const channels=await guild.channels.fetch();
  const matches=[...channels.values()].filter(channel=>channel?.type===ChannelType.GuildText&&channel.name===name);
  if(matches.length!==1) throw new Error("Expected exactly one text channel named "+name);
  return matches[0];
}}

const client = new Client({{intents:[{",".join(intents)}],partials:{partials}}});
const messageHandlers = new Map([
{"".join(message_code)}]);
const prefixes={_json(prefix_values)};
const prefixHandlers = new Map([
{"".join(prefix_code)}]);
const slashHandlers = new Map([
{"".join(slash_code)}]);
const buttonHandlers = new Map([
{"".join(button_code)}]);
const selectHandlers = new Map([
{"".join(select_code)}]);
const reactionHandlers = new Map([
{"".join(reaction_code)}]);
const memberJoinHandlers = new Map([
{"".join(member_join_code)}]);
const slashCommands = [
{"".join(slash_data)}];
const lastBotReplies = new Map();
const lastPinnedBotReplies = new Map();
const spriteAssets = new Map([
{"".join(sprite_data)}]);
function makeSpriteAttachment(name) {{
  const asset=spriteAssets.get(name);
  if(!asset) throw new Error("Unknown sprite asset: "+name);
  return new AttachmentBuilder(Buffer.from(asset.data,"base64"),{{name:asset.filename}});
}}

client.once(Events.ClientReady, async ready => {{
  console.log({_json(bots[0]["name"])} + " is online as " + ready.user.tag);
{registration} }});

{message_listener}{slash_listener}{reaction_listener}{member_join_listener}
client.login(token).catch(error => {{
  console.error("Could not connect to Discord:", error);
  process.exitCode = 1;
}});
'''


def _discord_component_lines(actions):
    lines = ["    const handlerComponents=[];\n"]
    for action in actions:
        if action["kind"] == "button":
            lines.append("    {\n      const row=new ActionRowBuilder();\n")
            lines.append(
                "      row.addComponents(new ButtonBuilder()"
                f".setCustomId({_json(action['id'])})"
                f".setLabel({_json(action['label'])})"
                f".setStyle(ButtonStyle.{action['style']}));\n"
            )
            lines.append("      handlerComponents.push(row);\n    }\n")
        elif action["kind"] == "select":
            lines.append("    {\n      const row=new ActionRowBuilder();\n")
            lines.append(
                "      const menu=new StringSelectMenuBuilder()"
                f".setCustomId({_json(action['id'])});\n"
            )
            for option in action["options"]:
                lines.append(
                    "      menu.addOptions(new StringSelectMenuOptionBuilder()"
                    f".setLabel({_json(option['label'])})"
                    f".setValue({_json(option['value'])}));\n"
                )
            lines.append("      row.addComponents(menu);\n      handlerComponents.push(row);\n    }\n")
    return lines


def _discord_action_lines(actions, sprite_assets):
    lines = []
    for action in actions:
        if action["kind"] in ("button", "select"):
            continue
        if action["kind"] == "reply":
            text = f"renderText({_json(action['text'])},context,user)"
            payload = (
                f"{{content:{text},allowedMentions:{{parse:[]}}}}"
                if action.get("suppress_mentions")
                else text
            )
            lines.append(f"    await sendMessage({payload});\n")
        elif action["kind"] == "dm":
            lines.append(
                f"    await user.send(renderText({_json(action['text'])},context,user));\n"
            )
        elif action["kind"] == "dm_member":
            lines.append("    {\n      const selectedMember=interaction.options.getMember(\"member\");\n")
            lines.append("      if(!selectedMember)throw new Error('The selected member is not in this server');\n")
            lines.append(
                f"      await selectedMember.send(renderText({_json(action['text'])},context,user));\n    }}\n"
            )
        elif action["kind"] == "react":
            lines.append(
                "    await requireGuildPermission(context,PermissionFlagsBits.AddReactions,'Add Reactions');\n"
            )
            lines.append(f"    await message.react({_json(action['emoji'])});\n")
        elif action["kind"] == "sprite":
            lines.append(
                f"    await sendMessage({{files:[makeSpriteAttachment({_json(action['name'])})]}});\n"
            )
        elif action["kind"] == "edit":
            lines.append(
                f"    await editMessage(renderText({_json(action['text'])},context,user));\n"
            )
        elif action["kind"] == "delete_reply":
            lines.append("    await requireGuildPermission(context,PermissionFlagsBits.ManageMessages,'Manage Messages');\n")
            lines.append("    {\n      const targetMessage=sentMessage||lastBotReplies.get(context.channelId);\n")
            lines.append("      if(!targetMessage)throw new Error('No bot reply is available to delete in this channel');\n")
            lines.append("      await targetMessage.delete();\n")
            lines.append("      if(lastBotReplies.get(context.channelId)===targetMessage)lastBotReplies.delete(context.channelId);\n")
            lines.append("      if(lastPinnedBotReplies.get(context.channelId)===targetMessage)lastPinnedBotReplies.delete(context.channelId);\n")
            lines.append("      sentMessage=null;\n    }\n")
        elif action["kind"] == "delete_trigger":
            lines.append("    await requireGuildPermission(context,PermissionFlagsBits.ManageMessages,'Manage Messages');\n")
            lines.append("    await message.delete();\n")
        elif action["kind"] == "pin_reply":
            lines.append("    await requireGuildPermission(context,PermissionFlagsBits.PinMessages,'Pin Messages');\n")
            lines.append("    {\n      const targetMessage=sentMessage||lastBotReplies.get(context.channelId);\n")
            lines.append("      if(!targetMessage)throw new Error('No bot reply is available to pin in this channel');\n")
            lines.append("      await targetMessage.pin();\n")
            lines.append("      lastPinnedBotReplies.set(context.channelId,targetMessage);\n    }\n")
        elif action["kind"] == "unpin_reply":
            lines.append("    await requireGuildPermission(context,PermissionFlagsBits.PinMessages,'Pin Messages');\n")
            lines.append("    {\n      const targetMessage=lastPinnedBotReplies.get(context.channelId);\n")
            lines.append("      if(!targetMessage)throw new Error('No bot reply pinned by this process is available in this channel');\n")
            lines.append("      await targetMessage.unpin();\n")
            lines.append("      lastPinnedBotReplies.delete(context.channelId);\n    }\n")
        elif action["kind"] == "create_channel":
            lines.append("    await requireGuildPermission(context,PermissionFlagsBits.ManageChannels,'Manage Channels');\n")
            lines.append(f"    await context.guild.channels.create({{name:{_json(action['name'])}}});\n")
        elif action["kind"] == "delete_channel":
            lines.append("    if(!context.guild)throw new ScratchCodePermissionError('Manage Channels is only available in a server');\n")
            lines.append("    {\n      const channels=await context.guild.channels.fetch();\n")
            lines.append(
                f"      const matches=[...channels.values()].filter(channel=>channel?.type===ChannelType.GuildText&&channel.name==={_json(action['name'])});\n"
            )
            lines.append(
                f"      if(matches.length!==1)throw new Error({_json('Expected exactly one text channel named ' + action['name'])});\n"
            )
            lines.append("      await requireGuildPermission(context,PermissionFlagsBits.ManageChannels,'Manage Channels',matches[0]);\n")
            lines.append("      await matches[0].delete();\n    }\n")
        elif action["kind"] in ("rename_channel", "set_topic"):
            lines.append("    await requireGuildPermission(context,PermissionFlagsBits.ManageChannels,'Manage Channels');\n")
            lines.append(
                "    if(!context.channel||context.channel.type!==ChannelType.GuildText)"
                "throw new Error('This action requires a server text channel');\n"
            )
            if action["kind"] == "rename_channel":
                lines.append(f"    await context.channel.setName({_json(action['name'])});\n")
            else:
                lines.append(f"    await context.channel.setTopic({_json(action['topic'])});\n")
        elif action["kind"] in ("timeout_member", "kick_member", "ban_member"):
            permissions = {
                "timeout_member": ("ModerateMembers", "Moderate Members"),
                "kick_member": ("KickMembers", "Kick Members"),
                "ban_member": ("BanMembers", "Ban Members"),
            }
            permission, label = permissions[action["kind"]]
            lines.append(
                f"    await requireGuildPermission(context,PermissionFlagsBits.{permission},{_json(label)});\n"
            )
            lines.append('    const selectedMember=interaction.options.getMember("member");\n')
            lines.append("    if(!selectedMember)throw new Error('The selected member is not in this server');\n")
            if action["kind"] == "timeout_member":
                duration = action["seconds"] * 1000
                lines.append(
                    f"    await selectedMember.timeout({duration},'ScratchCode moderation command');\n"
                )
            elif action["kind"] == "kick_member":
                lines.append("    await selectedMember.kick('ScratchCode moderation command');\n")
            else:
                lines.append("    await selectedMember.ban({reason:'ScratchCode moderation command'});\n")
        elif action["kind"] in ("add_role", "remove_role"):
            lines.append(
                "    {\n      await requireGuildPermission(context,PermissionFlagsBits.ManageRoles,'Manage Roles');\n"
            )
            if action["target"] == "selected_member":
                lines.append('      const selectedMember=interaction.options.getMember("member");\n')
                lines.append("      if(!selectedMember)throw new Error('The selected member is not in this server');\n")
            else:
                lines.append("      const selectedMember=await context.guild.members.fetch(user.id);\n")
            lines.append("      const roles=await context.guild.roles.fetch();\n")
            lines.append(
                f"      const matches=[...roles.values()].filter(role=>role.id!==context.guild.id&&role.name==={_json(action['name'])});\n"
            )
            lines.append(
                f"      if(matches.length!==1)throw new Error({_json('Expected exactly one assignable role named ' + action['name'])});\n"
            )
            operation = "add" if action["kind"] == "add_role" else "remove"
            reason = (
                "ScratchCode role command"
                if action["target"] == "selected_member"
                else "ScratchCode event role action"
            )
            lines.append(
                f"      await selectedMember.roles.{operation}(matches[0],{_json(reason)});\n    }}\n"
            )
        elif action["kind"] == "embed":
            spec = action["spec"]
            lines.append("    {\n      const embed=new EmbedBuilder();\n")
            if spec.get("title"):
                lines.append(f"      embed.setTitle(renderText({_json(spec['title'])},context,user));\n")
            if spec.get("description"):
                lines.append(f"      embed.setDescription(renderText({_json(spec['description'])},context,user));\n")
            if "color" in spec:
                lines.append(f"      embed.setColor({spec['color']});\n")
            if spec.get("footer"):
                footer_icon = (
                    f",iconURL:renderText({_json(spec['footer_icon'])},context,user)"
                    if spec.get("footer_icon") else ""
                )
                lines.append(
                    f"      embed.setFooter({{text:renderText({_json(spec['footer'])},context,user){footer_icon}}});\n"
                )
            if spec.get("author"):
                author_icon = (
                    f",iconURL:renderText({_json(spec['author_icon'])},context,user)"
                    if spec.get("author_icon") else ""
                )
                lines.append(
                    f"      embed.setAuthor({{name:renderText({_json(spec['author'])},context,user){author_icon}}});\n"
                )
            if spec.get("url"):
                lines.append(f"      embed.setURL(renderText({_json(spec['url'])},context,user));\n")
            if spec["fields"]:
                fields = []
                for field in spec["fields"]:
                    fields.append(
                        "{"
                        f"name:renderText({_json(field['name'])},context,user),"
                        f"value:renderText({_json(field['value'])},context,user),"
                        f"inline:{str(field['inline']).lower()}"
                        "}"
                    )
                lines.append(f"      embed.addFields(...[{','.join(fields)}]);\n")
            if spec.get("timestamp"):
                lines.append("      embed.setTimestamp();\n")
            images = [spec[key] for key in ("image", "thumbnail") if key in spec]
            files = list(dict.fromkeys(images))
            for key in ("image", "thumbnail"):
                if key in spec:
                    file_name = sprite_assets[spec[key]]["filename"]
                    setter = "setImage" if key == "image" else "setThumbnail"
                    lines.append(f"      embed.{setter}({_json('attachment://' + file_name)});\n")
            file_option = (
                "files:[" + ",".join(f"makeSpriteAttachment({_json(name)})" for name in files) + "]"
                if files else ""
            )
            separator = "," if file_option else ""
            lines.append(
                f"      await sendMessage({{embeds:[embed]{separator}{file_option}}});\n"
            )
            lines.append("    }\n")
    return lines
