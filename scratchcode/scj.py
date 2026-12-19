import ast
import json
import os
import re
import shutil
import subprocess
import tempfile

from .compiler import CompileError


_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_JAVA_KEYWORDS = {
    "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char",
    "class", "const", "continue", "default", "do", "double", "else", "enum",
    "extends", "final", "finally", "float", "for", "goto", "if", "implements",
    "import", "instanceof", "int", "interface", "long", "native", "new", "package",
    "private", "protected", "public", "return", "short", "static", "strictfp",
    "super", "switch", "synchronized", "this", "throw", "throws", "transient",
    "try", "void", "volatile", "while", "true", "false", "null", "var",
}


def _strip_comment(line):
    quote = None
    escaped = False
    index = 0
    while index < len(line):
        character = line[index]
        if escaped:
            escaped = False
        elif quote:
            if character == "\\":
                escaped = True
            elif character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
        elif character == "#" or line.startswith("//", index):
            return line[:index].strip()
        index += 1
    return line.strip()


def parse_scj(source):
    class_node = None
    main_node = None
    stack = []
    last_closed = None
    lines = source.splitlines()

    def append(node):
        if not stack:
            raise CompileError(f"line {node['line']}: expected a class declaration")
        stack[-1][1].append(node)

    def close_block(line_number):
        nonlocal last_closed
        if not stack:
            raise CompileError(f"line {line_number}: unexpected '}}'")
        _kind, _body, last_closed = stack.pop()

    for line_number, raw in enumerate(lines, 1):
        text = _strip_comment(raw)
        if not text:
            continue
        if text.endswith(";"):
            text = text[:-1].rstrip()
        if text == "}":
            close_block(line_number)
            continue
        if text == "else {":
            if not last_closed or last_closed["kind"] != "if" or "else" in last_closed:
                raise CompileError(f"line {line_number}: 'else' must follow an if block")
            last_closed["else"] = []
            stack.append(("else", last_closed["else"], last_closed))
            continue
        if text == "} else {":
            close_block(line_number)
            if not last_closed or last_closed["kind"] != "if" or "else" in last_closed:
                raise CompileError(f"line {line_number}: 'else' must follow an if block")
            last_closed["else"] = []
            stack.append(("else", last_closed["else"], last_closed))
            continue

        opens = text.endswith("{")
        header = text[:-1].strip() if opens else text
        if not header:
            raise CompileError(f"line {line_number}: expected a statement before '{{'")

        if opens:
            if class_node is None and not stack:
                found = re.fullmatch(rf"class\s+({_NAME})", header)
                if not found:
                    raise CompileError(f"line {line_number}: expected `class Name {{`")
                name = found.group(1)
                if name in _JAVA_KEYWORDS:
                    raise CompileError(f"line {line_number}: '{name}' is not a valid Java class name")
                class_node = {"kind": "class", "name": name, "body": [], "line": line_number}
                stack.append(("class", class_node["body"], class_node))
                last_closed = None
                continue
            if len(stack) == 1 and stack[0][0] == "class":
                if header != "main()":
                    raise CompileError(f"line {line_number}: classes can contain only a `main() {{` block")
                if main_node is not None:
                    raise CompileError(f"line {line_number}: a class can contain only one main block")
                main_node = {"kind": "main", "body": [], "line": line_number}
                append(main_node)
                stack.append(("main", main_node["body"], main_node))
                last_closed = None
                continue
            if not stack:
                raise CompileError(f"line {line_number}: unexpected block")
            if not any(kind in ("main", "if", "else", "repeat", "while") for kind, _, _ in stack):
                raise CompileError(f"line {line_number}: blocks must be inside main()")
            if_match = re.fullmatch(r"if\s*\((.+)\)", header)
            repeat_match = re.fullmatch(r"repeat\s*\((.+)\)", header)
            while_match = re.fullmatch(r"while\s*\((.+)\)", header)
            if if_match:
                node = {"kind": "if", "expr": if_match.group(1), "body": [], "line": line_number}
            elif repeat_match:
                node = {"kind": "repeat", "expr": repeat_match.group(1), "body": [], "line": line_number}
            elif while_match:
                node = {"kind": "while", "expr": while_match.group(1), "body": [], "line": line_number}
            else:
                raise CompileError(
                    f"line {line_number}: expected `if (condition)`, `repeat (count)`, or `while (condition)`"
                )
            append(node)
            stack.append((node["kind"], node["body"], node))
            last_closed = None
            continue

        if not stack or not any(kind in ("main", "if", "else", "repeat", "while") for kind, _, _ in stack):
            raise CompileError(f"line {line_number}: statements must be inside main()")
        node = _parse_statement(header, line_number)
        append(node)
        last_closed = None

    if stack:
        raise CompileError(f"line {len(lines) or 1}: missing '}}'")
    if class_node is None:
        raise CompileError("line 1: expected `class Name {`")
    if main_node is None:
        raise CompileError(f"line {class_node['line']}: class needs a `main() {{` block")
    if len(class_node["body"]) != 1 or class_node["body"][0] is not main_node:
        raise CompileError(f"line {class_node['line']}: classes can contain only the main block")
    return class_node


def _parse_statement(text, line):
    output = re.fullmatch(r"(print|println|System\.out\.print|System\.out\.println)\s*\((.*)\)", text)
    if output:
        expression = output.group(2).strip()
        if not expression:
            expression = '""'
        return {
            "kind": "print",
            "newline": output.group(1) not in ("print", "System.out.print"),
            "expr": expression,
            "line": line,
        }
    output = re.fullmatch(r"(print|println)\s+(.+)", text)
    if output:
        return {
            "kind": "print", "newline": output.group(1) == "println",
            "expr": output.group(2), "line": line,
        }

    declaration = re.fullmatch(
        rf"(let|var|int|double|boolean|String)\s+({_NAME})\s*=\s*(.+)",
        text,
    )
    if declaration:
        declared_type, name, expression = declaration.groups()
        if name in _JAVA_KEYWORDS:
            raise CompileError(f"line {line}: '{name}' is not a valid variable name")
        return {
            "kind": "declare",
            "type": "var" if declared_type in ("let", "var") else declared_type,
            "name": name,
            "expr": expression,
            "line": line,
        }

    assignment = re.fullmatch(rf"(?:set\s+)?({_NAME})(?:\s+to|\s*=)\s*(.+)", text)
    if assignment:
        name, expression = assignment.groups()
        if name in _JAVA_KEYWORDS:
            raise CompileError(f"line {line}: '{name}' is not a valid variable name")
        return {"kind": "assign", "name": name, "expr": expression, "line": line}

    increment = re.fullmatch(rf"({_NAME})(\+\+|--)", text)
    if increment:
        return {"kind": "increment", "name": increment.group(1), "operator": increment.group(2), "line": line}

    raise CompileError(f"line {line}: unknown .scj statement '{text}'")


def _java_expression(expression, line):
    normalized = []
    quote = None
    escaped = False
    index = 0
    while index < len(expression):
        character = expression[index]
        if escaped:
            normalized.append(character)
            escaped = False
        elif quote:
            normalized.append(character)
            if character == "\\":
                escaped = True
            elif character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
            normalized.append(character)
        elif expression.startswith("&&", index):
            normalized.append(" and ")
            index += 1
        elif expression.startswith("||", index):
            normalized.append(" or ")
            index += 1
        elif character == "!" and not expression.startswith("!=", index):
            normalized.append(" not ")
        else:
            normalized.append(character)
        index += 1
    try:
        node = ast.parse("".join(normalized).strip(), mode="eval").body
    except SyntaxError as exc:
        raise CompileError(f"line {line}: invalid expression: {exc.msg}") from None
    return _java_ast(node, line)


def _java_ast(node, line):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return json.dumps(node.value, ensure_ascii=True)
        if isinstance(node.value, bool):
            return "true" if node.value else "false"
        if isinstance(node.value, (int, float)):
            return repr(node.value)
    if isinstance(node, ast.Name):
        if node.id.lower() in ("true", "false"):
            return node.id.lower()
        if re.fullmatch(_NAME, node.id) and node.id not in _JAVA_KEYWORDS:
            return node.id
    if isinstance(node, ast.BinOp):
        operators = {
            ast.Add: "+", ast.Sub: "-", ast.Mult: "*",
            ast.Div: "/", ast.Mod: "%",
        }
        operator = operators.get(type(node.op))
        if operator:
            return f"({_java_ast(node.left, line)} {operator} {_java_ast(node.right, line)})"
    if isinstance(node, ast.UnaryOp):
        operators = {ast.Not: "!", ast.USub: "-", ast.UAdd: "+"}
        operator = operators.get(type(node.op))
        if operator:
            return f"({operator}{_java_ast(node.operand, line)})"
    if isinstance(node, ast.BoolOp):
        operator = "&&" if isinstance(node.op, ast.And) else "||"
        return "(" + f" {operator} ".join(_java_ast(value, line) for value in node.values) + ")"
    if isinstance(node, ast.Compare):
        operators = {
            ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.Gt: ">",
            ast.LtE: "<=", ast.GtE: ">=",
        }
        parts = []
        left = node.left
        for operation, right in zip(node.ops, node.comparators):
            operator = operators.get(type(operation))
            if not operator:
                break
            parts.append(
                f"({_java_ast(left, line)} {operator} {_java_ast(right, line)})"
            )
            left = right
        if len(parts) == len(node.ops):
            return parts[0] if len(parts) == 1 else "(" + " && ".join(parts) + ")"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        functions = {
            "abs": ("Math.abs", 1),
            "sqrt": ("Math.sqrt", 1),
            "floor": ("Math.floor", 1),
            "ceil": ("Math.ceil", 1),
            "round": ("Math.round", 1),
        }
        function = functions.get(node.func.id)
        if function and len(node.args) == function[1] and not node.keywords:
            return f"{function[0]}({_java_ast(node.args[0], line)})"
        if node.func.id == "random" and len(node.args) == 2 and not node.keywords:
            lower = _java_ast(node.args[0], line)
            upper = _java_ast(node.args[1], line)
            return f"({lower} + (int)(Math.random() * (({upper}) - ({lower}) + 1)))"
    raise CompileError(f"line {line}: expression is not supported in .scj")


def compile_scj(source):
    program = parse_scj(source)
    output = [
        f"public class {program['name']} {{",
        "    public static void main(String[] args) {",
    ]
    loop_counter = [0]
    _emit_statements(program["body"][0]["body"], output, 2, loop_counter)
    output.extend(("    }", "}"))
    return program["name"], "\n".join(output) + "\n"


def _emit_statements(statements, output, indentation, loop_counter):
    prefix = "    " * indentation
    for statement in statements:
        line = statement["line"]
        output.append(f"{prefix}// .scj line {line}")
        kind = statement["kind"]
        if kind == "print":
            method = "println" if statement["newline"] else "print"
            expression = _java_expression(statement["expr"], line)
            output.append(f"{prefix}System.out.{method}({expression});")
        elif kind == "declare":
            expression = _java_expression(statement["expr"], line)
            output.append(f"{prefix}{statement['type']} {statement['name']} = {expression};")
        elif kind == "assign":
            expression = _java_expression(statement["expr"], line)
            output.append(f"{prefix}{statement['name']} = {expression};")
        elif kind == "increment":
            output.append(f"{prefix}{statement['name']}{statement['operator']};")
        elif kind == "if":
            condition = _java_expression(statement["expr"], line)
            output.append(f"{prefix}if ({condition}) {{")
            _emit_statements(statement["body"], output, indentation + 1, loop_counter)
            if "else" in statement:
                output.append(f"{prefix}}} else {{")
                _emit_statements(statement["else"], output, indentation + 1, loop_counter)
            output.append(f"{prefix}}}")
        elif kind == "while":
            condition = _java_expression(statement["expr"], line)
            output.append(f"{prefix}while ({condition}) {{")
            _emit_statements(statement["body"], output, indentation + 1, loop_counter)
            output.append(f"{prefix}}}")
        elif kind == "repeat":
            loop_counter[0] += 1
            counter = f"__scj_loop_{loop_counter[0]}"
            count = _java_expression(statement["expr"], line)
            output.append(f"{prefix}for (int {counter} = 0; {counter} < ({count}); {counter}++) {{")
            _emit_statements(statement["body"], output, indentation + 1, loop_counter)
            output.append(f"{prefix}}}")


def parse_minecraft_scj(source):
    plugin = {
        "version": "1.0.0",
        "api_version": "1.13",
        "commands": [],
        "events": [],
        "config": {},
    }
    active_block = None
    opened = False
    closed = False
    lines = source.splitlines()

    def quoted(value, line):
        try:
            result = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            raise CompileError(f"line {line}: expected text in quotes") from None
        if not isinstance(result, str):
            raise CompileError(f"line {line}: expected text in quotes")
        return result

    def parse_action(text, line):
        match = re.fullmatch(r"(message|broadcast)\s+(.+)", text)
        if not match:
            return None
        return {"kind": match.group(1), "text": quoted(match.group(2), line), "line": line}

    for line_number, raw in enumerate(lines, 1):
        text = _strip_comment(raw)
        if not text:
            continue
        if text.endswith(";"):
            text = text[:-1].rstrip()
        if closed:
            raise CompileError(f"line {line_number}: unexpected content after plugin block")
        if not opened:
            found = re.fullmatch(rf"plugin\s+({_NAME})\s*\{{", text)
            if not found:
                raise CompileError(f"line {line_number}: expected `plugin Name {{`")
            name = found.group(1)
            if name in _JAVA_KEYWORDS:
                raise CompileError(f"line {line_number}: '{name}' is not a valid Java class name")
            plugin["name"] = name
            opened = True
            continue

        if text == "}":
            if active_block is None:
                closed = True
            else:
                active_block = None
            continue

        if active_block is not None:
            action = parse_action(text, line_number)
            if action is not None:
                active_block["actions"].append(action)
                continue
            if active_block["kind"] == "command":
                found = re.fullmatch(
                    r"(description|permission|permission_message|usage)\s+(.+)",
                    text,
                )
                if found:
                    key, value = found.groups()
                    if key in active_block:
                        raise CompileError(
                            f"line {line_number}: command property '{key}' is already set"
                        )
                    active_block[key] = quoted(value, line_number)
                    continue
            raise CompileError(f"line {line_number}: unknown Minecraft plugin statement '{text}'")

        command = re.fullmatch(
            r'command\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')\s*\{',
            text,
        )
        if command:
            name = quoted(command.group(1), line_number)
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
                raise CompileError(
                    f"line {line_number}: command names must use lowercase letters, numbers, '-' or '_'"
                )
            if any(entry["name"] == name for entry in plugin["commands"]):
                raise CompileError(f"line {line_number}: command '{name}' is already defined")
            active_block = {
                "kind": "command",
                "name": name,
                "actions": [],
                "line": line_number,
            }
            plugin["commands"].append(active_block)
            continue

        event = re.fullmatch(r"on\s+(join|quit|chat)\s*\{", text)
        if event:
            active_block = {
                "kind": "event",
                "event": event.group(1),
                "actions": [],
                "line": line_number,
            }
            plugin["events"].append(active_block)
            continue

        config = re.fullmatch(
            r'config\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
            r'\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')',
            text,
        )
        if config:
            key = quoted(config.group(1), line_number)
            value = quoted(config.group(2), line_number)
            if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
                raise CompileError(
                    f"line {line_number}: config keys may contain only letters, numbers, '-' or '_'"
                )
            if key in plugin["config"]:
                raise CompileError(f"line {line_number}: config key '{key}' is already defined")
            plugin["config"][key] = value
            continue

        metadata = re.fullmatch(r"(version|api_version)\s+(.+)", text)
        if metadata:
            key, value = metadata.groups()
            plugin[key] = quoted(value, line_number)
            continue

        raise CompileError(f"line {line_number}: unknown Minecraft plugin statement '{text}'")

    if not opened:
        raise CompileError("line 1: expected `plugin Name {`")
    if not closed:
        raise CompileError(f"line {len(lines) or 1}: missing '}}'")
    if not re.fullmatch(r"\d+(?:\.\d+){1,2}", plugin["api_version"]):
        raise CompileError("plugin api_version must look like `1.20` or `1.20.4`")
    for command in plugin["commands"]:
        if not command["actions"]:
            raise CompileError(
                f"line {command['line']}: command '{command['name']}' needs a message or broadcast"
            )
    for event in plugin["events"]:
        if not event["actions"]:
            raise CompileError(
                f"line {event['line']}: {event['event']} event needs a message or broadcast"
            )
    return plugin


def is_minecraft_plugin_source(source):
    for raw in source.splitlines():
        text = _strip_comment(raw)
        if text:
            return re.match(r"plugin\b", text) is not None
    return False


def compile_minecraft_scj(source):
    plugin = parse_minecraft_scj(source)
    class_name = plugin["name"]
    output = [
        "import org.bukkit.Bukkit;",
        "import org.bukkit.command.Command;",
        "import org.bukkit.command.CommandSender;",
        "import org.bukkit.command.PluginCommand;",
        "import org.bukkit.entity.Player;",
        "import org.bukkit.event.EventHandler;",
        "import org.bukkit.event.Listener;",
        "import org.bukkit.event.player.AsyncPlayerChatEvent;",
        "import org.bukkit.event.player.PlayerJoinEvent;",
        "import org.bukkit.event.player.PlayerQuitEvent;",
        "import org.bukkit.plugin.java.JavaPlugin;",
        "",
        f"public final class {class_name} extends JavaPlugin implements Listener {{",
        "    @Override",
        "    public void onEnable() {",
    ]
    for key, value in plugin["config"].items():
        output.append(
            f"        getConfig().addDefault({_java_string(key)}, {_java_string(value)});"
        )
    if plugin["config"]:
        output.extend(("        getConfig().options().copyDefaults(true);", "        saveConfig();"))
    if plugin["events"]:
        output.append("        getServer().getPluginManager().registerEvents(this, this);")
    for index, command in enumerate(plugin["commands"]):
        command_name = _java_string(command["name"])
        output.extend((
            f"        PluginCommand command{index} = getCommand({command_name});",
            f"        if (command{index} == null) {{",
            f'            throw new IllegalStateException("Command {command["name"]} is missing from plugin.yml");',
            "        }",
            f"        command{index}.setExecutor(this::handleCommand{index});",
        ))
    output.extend(("    }", ""))

    for index, command in enumerate(plugin["commands"]):
        output.extend((
            f"    private boolean handleCommand{index}(CommandSender sender, Command command, String label, String[] args) {{",
            '        String playerName = sender instanceof Player ? ((Player) sender).getName() : "Console";',
        ))
        _emit_minecraft_actions(command["actions"], output, "sender", "playerName", 2)
        output.extend(("        return true;", "    }", ""))

    event_types = {
        "join": ("PlayerJoinEvent", "onScjJoin"),
        "quit": ("PlayerQuitEvent", "onScjQuit"),
        "chat": ("AsyncPlayerChatEvent", "onScjChat"),
    }
    for index, event in enumerate(plugin["events"]):
        event_type, method_name = event_types[event["event"]]
        output.extend((
            "    @EventHandler",
            f"    public void {method_name}{index}({event_type} event) {{",
            "        Player player = event.getPlayer();",
            "        String playerName = player.getName();",
        ))
        if event["event"] == "chat":
            output.append("        Bukkit.getScheduler().runTask(this, () -> {")
            _emit_minecraft_actions(event["actions"], output, "player", "playerName", 3)
            output.append("        });")
        else:
            _emit_minecraft_actions(event["actions"], output, "player", "playerName", 2)
        output.extend(("    }", ""))

    output.extend((
        "    private String render(String text, String playerName) {",
        '        String rendered = text.replace("{player}", playerName);',
    ))
    for key, value in plugin["config"].items():
        output.append(
            f"        rendered = rendered.replace({_java_string('{config:' + key + '}')}, "
            f"getConfig().getString({_java_string(key)}, {_java_string(value)}));"
        )
    output.extend(("        return rendered;", "    }", "}"))
    java_source = "\n".join(output) + "\n"

    descriptor = [
        f"name: {json.dumps(class_name, ensure_ascii=True)}",
        f"version: {json.dumps(plugin['version'], ensure_ascii=True)}",
        f"main: {class_name}",
        f"api-version: {json.dumps(plugin['api_version'], ensure_ascii=True)}",
    ]
    if plugin["commands"]:
        descriptor.append("commands:")
        for command in plugin["commands"]:
            descriptor.append(f"  {command['name']}:")
            descriptor.append(
                f"    description: {json.dumps(command.get('description', 'ScratchCode command'), ensure_ascii=True)}"
            )
            descriptor.append(
                f"    usage: {json.dumps(command.get('usage', '/' + command['name']), ensure_ascii=True)}"
            )
            for key, yaml_key in (
                ("permission", "permission"),
                ("permission_message", "permission-message"),
            ):
                if key in command:
                    descriptor.append(
                        f"    {yaml_key}: {json.dumps(command[key], ensure_ascii=True)}"
                    )
    config_yaml = "\n".join(
        f"{key}: {json.dumps(value, ensure_ascii=True)}"
        for key, value in plugin["config"].items()
    )
    return class_name, java_source, "\n".join(descriptor) + "\n", config_yaml


def _java_string(value):
    return json.dumps(value, ensure_ascii=True)


def _emit_minecraft_actions(actions, output, recipient, player_name, indentation):
    prefix = "    " * indentation
    for action in actions:
        rendered = f"render({_java_string(action['text'])}, {player_name})"
        if action["kind"] == "message":
            output.append(f"{prefix}{recipient}.sendMessage({rendered});")
        else:
            output.append(f"{prefix}Bukkit.broadcastMessage({rendered});")


def build_jar(java_source, class_name, output_path):
    build_project_jar({class_name: java_source}, class_name, output_path)


def build_project_jar(java_sources, main_class, output_path):
    javac = shutil.which("javac")
    jar = shutil.which("jar")
    if not javac or not jar:
        raise CompileError("building .jar files requires a JDK with both javac and jar on PATH")
    output_path = os.fspath(output_path)
    with tempfile.TemporaryDirectory(prefix="scratchcode-scj-") as directory:
        source_paths = []
        classes_directory = os.path.join(directory, "classes")
        os.mkdir(classes_directory)
        for class_name, java_source in java_sources.items():
            source_path = os.path.join(directory, f"{class_name}.java")
            with open(source_path, "w", encoding="utf-8") as source_file:
                source_file.write(java_source)
            source_paths.append(source_path)
        compiled = subprocess.run(
            [javac, "-encoding", "UTF-8", "-d", classes_directory, *source_paths],
            check=False,
            capture_output=True,
            text=True,
        )
        if compiled.returncode:
            diagnostic = compiled.stderr.strip() or compiled.stdout.strip()
            raise CompileError(f"javac could not compile the .scj program:\n{diagnostic}")

        descriptor, staged_jar = tempfile.mkstemp(
            prefix=".scratchcode-", suffix=".jar", dir=os.path.dirname(output_path) or "."
        )
        os.close(descriptor)
        os.unlink(staged_jar)
        try:
            packaged = subprocess.run(
                [
                    jar, "--create", "--file", staged_jar,
                    "--main-class", main_class, "-C", classes_directory, ".",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            if packaged.returncode:
                diagnostic = packaged.stderr.strip() or packaged.stdout.strip()
                raise CompileError(f"jar could not package the .scj program:\n{diagnostic}")
            os.replace(staged_jar, output_path)
        finally:
            if os.path.exists(staged_jar):
                os.unlink(staged_jar)


def build_minecraft_jar(java_source, plugin_yml, config_yml, class_name, api_paths, output_path):
    if not api_paths:
        raise CompileError(
            "Minecraft plugin builds need a Bukkit-compatible API JAR; "
            "pass --minecraft-api PATH"
        )
    if isinstance(api_paths, (str, os.PathLike)):
        api_paths = [api_paths]
    normalized_api_paths = [os.fspath(path) for path in api_paths]
    for path in normalized_api_paths:
        if not os.path.exists(path):
            raise CompileError(f"Minecraft API path does not exist: {path}")
    javac = shutil.which("javac")
    jar = shutil.which("jar")
    if not javac or not jar:
        raise CompileError("building Minecraft plugins requires a JDK with both javac and jar on PATH")

    output_path = os.fspath(output_path)
    with tempfile.TemporaryDirectory(prefix="scratchcode-minecraft-") as directory:
        source_path = os.path.join(directory, f"{class_name}.java")
        classes_directory = os.path.join(directory, "classes")
        os.mkdir(classes_directory)
        with open(source_path, "w", encoding="utf-8") as source_file:
            source_file.write(java_source)
        with open(os.path.join(classes_directory, "plugin.yml"), "w", encoding="utf-8") as descriptor:
            descriptor.write(plugin_yml)
        if config_yml:
            with open(os.path.join(classes_directory, "config.yml"), "w", encoding="utf-8") as config:
                config.write(config_yml + "\n")

        compiled = subprocess.run(
            [
                javac, "-encoding", "UTF-8", "-classpath",
                os.pathsep.join(normalized_api_paths), "-d", classes_directory, source_path,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if compiled.returncode:
            diagnostic = compiled.stderr.strip() or compiled.stdout.strip()
            raise CompileError(f"javac could not compile the Minecraft plugin:\n{diagnostic}")

        descriptor, staged_jar = tempfile.mkstemp(
            prefix=".scratchcode-", suffix=".jar", dir=os.path.dirname(output_path) or "."
        )
        os.close(descriptor)
        os.unlink(staged_jar)
        try:
            packaged = subprocess.run(
                [
                    jar, "--create", "--file", staged_jar,
                    "-C", classes_directory, ".",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            if packaged.returncode:
                diagnostic = packaged.stderr.strip() or packaged.stdout.strip()
                raise CompileError(f"jar could not package the Minecraft plugin:\n{diagnostic}")
            os.replace(staged_jar, output_path)
        finally:
            if os.path.exists(staged_jar):
                os.unlink(staged_jar)


def compile_scj_project(project_path, output_path):
    project_path = os.fspath(project_path)
    with os.scandir(project_path) as entries:
        source_paths = sorted(
            (
                (entry.name, entry.path)
                for entry in entries
                if entry.is_file() and entry.name.lower().endswith(".scj")
            ),
            key=lambda source: source[0],
        )
    if not source_paths:
        raise CompileError(f"no .scj files found in project folder '{project_path}'")

    java_sources = {}
    source_classes = {}
    for source_name, source_path in source_paths:
        try:
            with open(source_path, encoding="utf-8") as source_file:
                class_name, java_source = compile_scj(source_file.read())
        except (CompileError, OSError, UnicodeError) as exc:
            raise CompileError(f"{source_name}: {exc}") from exc
        if class_name in java_sources:
            raise CompileError(
                f"{source_name}: class '{class_name}' is also declared in "
                f"'{source_classes[class_name]}'"
            )
        java_sources[class_name] = java_source
        source_classes[class_name] = source_name

    if len(java_sources) == 1:
        main_class = next(iter(java_sources))
    else:
        main_source = next(
            (name for name, _path in source_paths if name == "Main.scj"),
            None,
        )
        if main_source is None or source_classes.get("Main") != "Main.scj":
            raise CompileError(
                "multi-file .scj projects need a Main.scj file declaring `class Main`"
            )
        main_class = "Main"

    build_project_jar(java_sources, main_class, output_path)
    return output_path
