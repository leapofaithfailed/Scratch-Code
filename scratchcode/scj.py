import ast
import json
import os
import re
import shutil
import subprocess
import tempfile

from .compiler import CompileError


_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_SCJ_BUILTINS = {
    "abs", "sqrt", "floor", "ceil", "round", "min", "max", "pow", "sin",
    "cos", "tan", "log", "exp", "random", "size", "length", "contains",
}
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
    functions = {}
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
                if header == "main()":
                    if main_node is not None:
                        raise CompileError(f"line {line_number}: a class can contain only one main block")
                    main_node = {"kind": "main", "body": [], "line": line_number}
                    node = main_node
                else:
                    node = _parse_function_header(header, line_number)
                    if node is None:
                        raise CompileError(
                            f"line {line_number}: expected `main() {{` or `function name(...) {{`"
                        )
                    if node["name"] in functions:
                        raise CompileError(
                            f"line {line_number}: function '{node['name']}' is already defined"
                        )
                    functions[node["name"]] = node
                append(node)
                stack.append((node["kind"], node["body"], node))
                last_closed = None
                continue
            if not stack:
                raise CompileError(f"line {line_number}: unexpected block")
            if not any(kind in ("main", "function", "if", "else", "repeat", "while") for kind, _, _ in stack):
                raise CompileError(f"line {line_number}: blocks must be inside main() or a function")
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

        if not stack or not any(kind in ("main", "function", "if", "else", "repeat", "while") for kind, _, _ in stack):
            raise CompileError(f"line {line_number}: statements must be inside main() or a function")
        node = _parse_statement(header, line_number)
        append(node)
        last_closed = None

    if stack:
        raise CompileError(f"line {len(lines) or 1}: missing '}}'")
    if class_node is None:
        raise CompileError("line 1: expected `class Name {`")
    if main_node is None:
        raise CompileError(f"line {class_node['line']}: class needs a `main() {{` block")
    if main_node not in class_node["body"] or any(
        node["kind"] not in ("main", "function") for node in class_node["body"]
    ):
        raise CompileError(f"line {class_node['line']}: classes can contain only main and function blocks")
    if _has_return(main_node["body"]):
        raise CompileError(f"line {main_node['line']}: return can only be used inside a function")
    for function in functions.values():
        if not _returns_on_all_paths(function["body"]):
            raise CompileError(
                f"line {function['line']}: function '{function['name']}' must return a value on every path"
            )
    return class_node


def _parse_function_header(header, line):
    found = re.fullmatch(
        rf"function\s+(?:(int|double|boolean|String)\s+)?({_NAME})\s*\((.*)\)",
        header,
    )
    if not found:
        return None
    return_type, name, raw_parameters = found.groups()
    if name in _JAVA_KEYWORDS:
        raise CompileError(f"line {line}: '{name}' is not a valid function name")
    if name in _SCJ_BUILTINS:
        raise CompileError(f"line {line}: '{name}' is reserved for a built-in function")
    parameters = []
    seen = set()
    for parameter in filter(None, (part.strip() for part in raw_parameters.split(","))):
        parsed = re.fullmatch(rf"(?:(int|double|boolean|String)\s+)?({_NAME})", parameter)
        if not parsed:
            raise CompileError(f"line {line}: invalid function parameter '{parameter}'")
        parameter_type, parameter_name = parsed.groups()
        if parameter_name in _JAVA_KEYWORDS:
            raise CompileError(f"line {line}: '{parameter_name}' is not a valid parameter name")
        if parameter_name in seen:
            raise CompileError(f"line {line}: duplicate parameter '{parameter_name}'")
        seen.add(parameter_name)
        parameters.append({
            "type": parameter_type or "String",
            "name": parameter_name,
        })
    return {
        "kind": "function",
        "name": name,
        "return_type": return_type or "String",
        "parameters": parameters,
        "body": [],
        "line": line,
    }


def _has_return(statements):
    return any(
        statement["kind"] == "return"
        or (
            statement["kind"] == "if"
            and _has_return(statement["body"])
            and ("else" in statement and _has_return(statement["else"]))
        )
        for statement in statements
    )


def _returns_on_all_paths(statements):
    for statement in statements:
        if statement["kind"] == "return":
            return True
        if (
            statement["kind"] == "if"
            and "else" in statement
            and _returns_on_all_paths(statement["body"])
            and _returns_on_all_paths(statement["else"])
        ):
            return True
    return False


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

    list_declaration = re.fullmatch(rf"list\s+({_NAME})(?:\s*=\s*(.+))?", text)
    if list_declaration:
        name, expression = list_declaration.groups()
        if name in _JAVA_KEYWORDS:
            raise CompileError(f"line {line}: '{name}' is not a valid list name")
        return {"kind": "declare_list", "name": name, "expr": expression or "[]", "line": line}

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

    list_add = re.fullmatch(rf"add\s+(.+)\s+to\s+({_NAME})", text)
    if list_add:
        expression, name = list_add.groups()
        return {"kind": "list_add", "name": name, "expr": expression, "line": line}

    list_clear = re.fullmatch(rf"clear\s+({_NAME})", text)
    if list_clear:
        return {"kind": "list_clear", "name": list_clear.group(1), "line": line}

    returned = re.fullmatch(r"return\s+(.+)", text)
    if returned:
        return {"kind": "return", "expr": returned.group(1), "line": line}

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
            return _java_interpolated_string(node.value)
        if isinstance(node.value, bool):
            return "true" if node.value else "false"
        if isinstance(node.value, (int, float)):
            return repr(node.value)
    if isinstance(node, ast.Name):
        if node.id.lower() in ("true", "false"):
            return node.id.lower()
        if re.fullmatch(_NAME, node.id) and node.id not in _JAVA_KEYWORDS:
            return node.id
    if isinstance(node, (ast.List, ast.Tuple)):
        if not node.elts:
            return "new java.util.ArrayList<>()"
        elements = ", ".join(_java_ast(value, line) for value in node.elts)
        return f"new java.util.ArrayList<>(java.util.Arrays.asList({elements}))"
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
    if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
        return f"{_java_ast(node.value, line)}.get({_java_ast(node.slice, line)})"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        functions = {
            "abs": ("Math.abs", 1),
            "sqrt": ("Math.sqrt", 1),
            "floor": ("Math.floor", 1),
            "ceil": ("Math.ceil", 1),
            "round": ("Math.round", 1),
            "min": ("Math.min", 2),
            "max": ("Math.max", 2),
            "pow": ("Math.pow", 2),
            "sin": ("Math.sin", 1),
            "cos": ("Math.cos", 1),
            "tan": ("Math.tan", 1),
            "log": ("Math.log", 1),
            "exp": ("Math.exp", 1),
        }
        function = functions.get(node.func.id)
        if function and len(node.args) == function[1] and not node.keywords:
            arguments = ", ".join(_java_ast(arg, line) for arg in node.args)
            return f"{function[0]}({arguments})"
        if node.func.id == "random" and len(node.args) == 2 and not node.keywords:
            lower = _java_ast(node.args[0], line)
            upper = _java_ast(node.args[1], line)
            return f"({lower} + (int)(Math.random() * (({upper}) - ({lower}) + 1)))"
        if node.func.id in ("size", "length") and len(node.args) == 1 and not node.keywords:
            method = "size" if node.func.id == "size" else "length"
            return f"{_java_ast(node.args[0], line)}.{method}()"
        if node.func.id == "contains" and len(node.args) == 2 and not node.keywords:
            return (
                f"{_java_ast(node.args[0], line)}.contains"
                f"({_java_ast(node.args[1], line)})"
            )
        if re.fullmatch(_NAME, node.func.id) and not node.keywords:
            arguments = ", ".join(_java_ast(arg, line) for arg in node.args)
            return f"{node.func.id}({arguments})"
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and re.fullmatch(_NAME, node.func.value.id)
        and re.fullmatch(_NAME, node.func.attr)
        and not node.keywords
    ):
        arguments = ", ".join(_java_ast(arg, line) for arg in node.args)
        return f"{node.func.value.id}.{node.func.attr}({arguments})"
    raise CompileError(f"line {line}: expression is not supported in .scj")


def _java_interpolated_string(value):
    protected = value.replace("{{", "\0").replace("}}", "\1")
    matches = list(re.finditer(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})", protected))
    if not matches:
        return json.dumps(protected.replace("\0", "{").replace("\1", "}"), ensure_ascii=True)
    parts = []
    start = 0
    for match in matches:
        literal = protected[start:match.start()].replace("\0", "{").replace("\1", "}")
        if literal:
            parts.append(json.dumps(literal, ensure_ascii=True))
        parts.append(f"String.valueOf({match.group(1)})")
        start = match.end()
    literal = protected[start:].replace("\0", "{").replace("\1", "}")
    if literal:
        parts.append(json.dumps(literal, ensure_ascii=True))
    return "(" + " + ".join(parts) + ")"


def compile_scj(source):
    program = parse_scj(source)
    main = next(node for node in program["body"] if node["kind"] == "main")
    output = [
        f"public class {program['name']} {{",
        "    public static void main(String[] args) {",
    ]
    loop_counter = [0]
    _emit_statements(main["body"], output, 2, loop_counter)
    output.append("    }")
    for function in (node for node in program["body"] if node["kind"] == "function"):
        parameters = ", ".join(
            f"{parameter['type']} {parameter['name']}"
            for parameter in function["parameters"]
        )
        output.extend((
            "",
            f"    public static {function['return_type']} {function['name']}({parameters}) {{",
        ))
        _emit_statements(function["body"], output, 2, [0])
        output.append("    }")
    output.append("}")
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
        elif kind == "declare_list":
            expression = _java_expression(statement["expr"], line)
            output.append(
                f"{prefix}java.util.List<Object> {statement['name']} = "
                f"new java.util.ArrayList<>({expression});"
            )
        elif kind == "assign":
            expression = _java_expression(statement["expr"], line)
            output.append(f"{prefix}{statement['name']} = {expression};")
        elif kind == "list_add":
            expression = _java_expression(statement["expr"], line)
            output.append(f"{prefix}{statement['name']}.add({expression});")
        elif kind == "list_clear":
            output.append(f"{prefix}{statement['name']}.clear();")
        elif kind == "increment":
            output.append(f"{prefix}{statement['name']}{statement['operator']};")
        elif kind == "return":
            expression = _java_expression(statement["expr"], line)
            output.append(f"{prefix}return {expression};")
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
        "permissions": {},
        "functions": [],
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
        guarded = re.fullmatch(
            r'if_permission\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
            r'\s+(message|broadcast)\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')',
            text,
        )
        if guarded:
            permission = quoted(guarded.group(1), line)
            action = {
                "kind": guarded.group(2),
                "value_kind": "text",
                "text": quoted(guarded.group(3), line),
                "line": line,
            }
            return {
                "kind": "permission_check",
                "permission": permission,
                "action": action,
                "line": line,
            }

        schedule = re.fullmatch(
            r"(delay|every)\s+(\d+)\s+(message|broadcast)\s+(.+)",
            text,
        )
        if schedule:
            schedule_kind, seconds, action_kind, value = schedule.groups()
            duration = int(seconds)
            if duration < 0 or (schedule_kind == "every" and duration == 0):
                raise CompileError(f"line {line}: scheduled task duration is invalid")
            action = parse_action(f"{action_kind} {value}", line)
            return {
                "kind": "schedule",
                "schedule": schedule_kind,
                "seconds": duration,
                "action": action,
                "line": line,
            }

        if text == "reload_config":
            return {"kind": "reload_config", "line": line}

        match = re.fullmatch(r"(message|broadcast)\s+(.+)", text)
        if not match:
            match = re.fullmatch(r"heal(?:\s+(.+))?", text)
            if match:
                amount = match.group(1)
                if amount:
                    _java_expression(amount, line)
                return {"kind": "heal", "amount": amount, "line": line}
            match = re.fullmatch(r"feed(?:\s+(.+))?", text)
            if match:
                amount = match.group(1)
                if amount:
                    _java_expression(amount, line)
                return {"kind": "feed", "amount": amount, "line": line}
            match = re.fullmatch(r"teleport\s+(.+?)\s*,\s*(.+?)\s*,\s*(.+)", text)
            if match:
                coordinates = list(match.groups())
                for expression in coordinates:
                    _java_expression(expression, line)
                return {"kind": "teleport", "coordinates": coordinates, "line": line}
            match = re.fullmatch(r"give\s+([A-Za-z0-9_]+)(?:\s+(.+))?", text)
            if match:
                material, amount = match.groups()
                if amount:
                    _java_expression(amount, line)
                return {
                    "kind": "give",
                    "material": material.upper(),
                    "amount": amount or "1",
                    "line": line,
                }
            match = re.fullmatch(r"effect\s+([A-Za-z0-9_]+)\s+(.+?)\s+(.+)", text)
            if match:
                effect, duration, amplifier = match.groups()
                _java_expression(duration, line)
                _java_expression(amplifier, line)
                return {
                    "kind": "effect",
                    "effect": effect.upper(),
                    "duration": duration,
                    "amplifier": amplifier,
                    "line": line,
                }
            match = re.fullmatch(r"kick\s+(.+)", text)
            if match:
                value = match.group(1).strip()
                if value.startswith(("'", '"')):
                    return {"kind": "kick", "value_kind": "text", "text": quoted(value, line), "line": line}
                _java_expression(value, line)
                return {"kind": "kick", "value_kind": "expression", "expr": value, "line": line}
            match = re.fullmatch(r"set_time\s+(.+)", text)
            if match:
                _java_expression(match.group(1), line)
                return {"kind": "set_time", "expr": match.group(1), "line": line}
            match = re.fullmatch(r"weather\s+(clear|rain|thunder)", text)
            if match:
                return {"kind": "weather", "weather": match.group(1), "line": line}
            match = re.fullmatch(r"gamemode\s+(survival|creative|adventure|spectator)", text)
            if match:
                return {"kind": "gamemode", "mode": match.group(1).upper(), "line": line}
            return None
        value = match.group(2).strip()
        if value.startswith(("'", '"')):
            return {
                "kind": match.group(1),
                "value_kind": "text",
                "text": quoted(value, line),
                "line": line,
            }
        _java_expression(value, line)
        return {
            "kind": match.group(1),
            "value_kind": "expression",
            "expr": value,
            "line": line,
        }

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
                player_only = re.fullmatch(r"player_only\s+(true|false)", text)
                if player_only:
                    if "player_only" in active_block:
                        raise CompileError(f"line {line_number}: player_only is already set")
                    active_block["player_only"] = player_only.group(1) == "true"
                    continue
                subcommand = re.fullmatch(
                    r'subcommand\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
                    r'\s+(message|broadcast)\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
                    r'(?:\s+permission\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\'))?',
                    text,
                )
                if subcommand:
                    name = quoted(subcommand.group(1), line_number)
                    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
                        raise CompileError(f"line {line_number}: invalid subcommand name '{name}'")
                    if any(item["name"] == name for item in active_block["subcommands"]):
                        raise CompileError(f"line {line_number}: subcommand '{name}' is already defined")
                    nested_action = {
                        "kind": subcommand.group(2),
                        "value_kind": "text",
                        "text": quoted(subcommand.group(3), line_number),
                        "line": line_number,
                    }
                    active_block["subcommands"].append({
                        "name": name,
                        "permission": quoted(subcommand.group(4), line_number)
                        if subcommand.group(4) else None,
                        "action": nested_action,
                    })
                    continue
                found = re.fullmatch(
                    r"(description|permission|permission_message|player_only_message|usage)\s+(.+)",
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
                "subcommands": [],
                "line": line_number,
            }
            plugin["commands"].append(active_block)
            continue

        function = re.fullmatch(
            rf"function\s+(?:(int|double|boolean|String)\s+)?({_NAME})"
            r"\s*\((.*?)\)\s*=\s*(.+)",
            text,
        )
        if function:
            return_type, name, parameters, expression = function.groups()
            signature = (
                f"function {return_type + ' ' if return_type else ''}"
                f"{name}({parameters})"
            )
            definition = _parse_function_header(signature, line_number)
            if definition is None:
                raise CompileError(f"line {line_number}: invalid function declaration")
            if name in {"onEnable", "render"} or name.startswith(("handleCommand", "onScj")):
                raise CompileError(f"line {line_number}: '{name}' is reserved by the Minecraft plugin runtime")
            if any(existing["name"] == name for existing in plugin["functions"]):
                raise CompileError(f"line {line_number}: function '{name}' is already defined")
            _java_expression(expression, line_number)
            definition["expr"] = expression
            plugin["functions"].append(definition)
            continue

        event = re.fullmatch(
            r"on\s+(join|quit|chat|block_break|block_place|death|respawn|interact)\s*\{",
            text,
        )
        if event:
            active_block = {
                "kind": "event",
                "event": event.group(1),
                "actions": [],
                "line": line_number,
            }
            plugin["events"].append(active_block)
            continue

        permission = re.fullmatch(
            r'permission\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
            r'\s+default\s+(true|false|op)'
            r'(?:\s+description\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\'))?',
            text,
        )
        if permission:
            name = quoted(permission.group(1), line_number)
            default = permission.group(2)
            description = quoted(permission.group(3), line_number) if permission.group(3) else ""
            if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
                raise CompileError(f"line {line_number}: invalid permission name '{name}'")
            if name in plugin["permissions"]:
                raise CompileError(f"line {line_number}: permission '{name}' is already defined")
            plugin["permissions"][name] = {"default": default, "description": description}
            continue

        config = re.fullmatch(
            r'config\s+("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')'
            r'\s+(?:(string|int|double|boolean)\s+)?(.+)',
            text,
        )
        if config:
            key = quoted(config.group(1), line_number)
            value_type = config.group(2) or "string"
            raw_value = config.group(3)
            if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
                raise CompileError(
                    f"line {line_number}: config keys may contain only letters, numbers, '-' or '_'"
                )
            if key in plugin["config"]:
                raise CompileError(f"line {line_number}: config key '{key}' is already defined")
            if value_type == "string":
                value = quoted(raw_value, line_number)
            elif value_type == "int":
                if not re.fullmatch(r"-?\d+", raw_value):
                    raise CompileError(f"line {line_number}: expected an integer config value")
                value = int(raw_value)
            elif value_type == "double":
                if not re.fullmatch(r"-?(?:\d+(?:\.\d*)?|\.\d+)", raw_value):
                    raise CompileError(f"line {line_number}: expected a decimal config value")
                value = float(raw_value)
            else:
                if raw_value not in ("true", "false"):
                    raise CompileError(f"line {line_number}: expected true or false config value")
                value = raw_value == "true"
            plugin["config"][key] = {"type": value_type, "value": value}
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
        if not command["actions"] and not command["subcommands"]:
            raise CompileError(
                f"line {command['line']}: command '{command['name']}' needs a message or broadcast"
            )
        command_actions = list(command["actions"]) + [
            subcommand["action"] for subcommand in command["subcommands"]
        ]
        if command.get("player_only") is False and _actions_require_player(command_actions):
            raise CompileError(
                f"line {command['line']}: '{command['name']}' uses player actions but sets player_only false"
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
    actions = []
    for command in plugin["commands"]:
        actions.extend(_walk_minecraft_actions(command["actions"]))
        for subcommand in command["subcommands"]:
            actions.extend(_walk_minecraft_actions([subcommand["action"]]))
    for event in plugin["events"]:
        actions.extend(_walk_minecraft_actions(event["actions"]))
    imports = {"org.bukkit.plugin.java.JavaPlugin"}
    if plugin["commands"]:
        imports.update({
            "org.bukkit.command.Command",
            "org.bukkit.command.CommandSender",
            "org.bukkit.command.PluginCommand",
            "org.bukkit.entity.Player",
        })
    if plugin["events"]:
        imports.update({
            "org.bukkit.entity.Player",
            "org.bukkit.event.EventHandler",
            "org.bukkit.event.Listener",
        })
    event_imports = {
        "join": "org.bukkit.event.player.PlayerJoinEvent",
        "quit": "org.bukkit.event.player.PlayerQuitEvent",
        "chat": "org.bukkit.event.player.AsyncPlayerChatEvent",
        "block_break": "org.bukkit.event.block.BlockBreakEvent",
        "block_place": "org.bukkit.event.block.BlockPlaceEvent",
        "death": "org.bukkit.event.entity.PlayerDeathEvent",
        "respawn": "org.bukkit.event.player.PlayerRespawnEvent",
        "interact": "org.bukkit.event.player.PlayerInteractEvent",
    }
    imports.update(event_imports[event["event"]] for event in plugin["events"])
    kinds = {action["kind"] for action in actions}
    needs_reload_config = bool(plugin["config"]) or "reload_config" in kinds
    if kinds.intersection({"broadcast", "schedule"}) or any(
        event["event"] == "chat" for event in plugin["events"]
    ):
        imports.add("org.bukkit.Bukkit")
    if kinds.intersection({"teleport"}):
        imports.add("org.bukkit.Location")
    if kinds.intersection({"set_time", "weather"}):
        imports.add("org.bukkit.World")
    if "give" in kinds:
        imports.update({"org.bukkit.Material", "org.bukkit.inventory.ItemStack"})
    if "effect" in kinds:
        imports.update({"org.bukkit.potion.PotionEffect", "org.bukkit.potion.PotionEffectType"})
    if "gamemode" in kinds:
        imports.add("org.bukkit.GameMode")

    output = [f"import {name};" for name in sorted(imports)]
    output.extend((
        "",
        f"public final class {class_name} extends JavaPlugin"
        + (" implements Listener {" if plugin["events"] else " {"),
        "    @Override",
        "    public void onEnable() {",
    ))
    if needs_reload_config:
        output.append("        reloadScratchConfig();")
    if plugin["events"]:
        output.append("        getServer().getPluginManager().registerEvents(this, this);")
    for index, command in enumerate(plugin["commands"]):
        output.extend((
            f"        PluginCommand command{index} = getCommand({_java_string(command['name'])});",
            f"        if (command{index} == null) {{",
            f'            throw new IllegalStateException("Command {command["name"]} is missing from plugin.yml");',
            "        }",
            f"        command{index}.setExecutor(this::handleCommand{index});",
        ))
    output.extend(("    }", ""))

    for index, command in enumerate(plugin["commands"]):
        command_actions = list(command["actions"]) + [
            subcommand["action"] for subcommand in command["subcommands"]
        ]
        needs_player = command.get("player_only") or _actions_require_player(command_actions)
        output.extend((
            f"    private boolean handleCommand{index}(CommandSender sender, Command command, String label, String[] args) {{",
            "        Player player = sender instanceof Player ? (Player) sender : null;",
            '        String playerName = player == null ? "Console" : player.getName();',
        ))
        if needs_player:
            message = _java_string(
                command.get("player_only_message", "Only players can use this command.")
            )
            output.extend((
                "        if (player == null) {",
                f"            sender.sendMessage({message});",
                "            return true;",
                "        }",
            ))
        if _actions_need_world(command_actions):
            output.append("        World world = player.getWorld();")
        for subcommand in command["subcommands"]:
            output.extend((
                f'        if (args.length > 0 && args[0].equalsIgnoreCase({_java_string(subcommand["name"])})) {{',
            ))
            if subcommand["permission"]:
                output.extend((
                    f"            if (!sender.hasPermission({_java_string(subcommand['permission'])})) {{",
                    '                sender.sendMessage("You do not have permission to use this subcommand.");',
                    "                return true;",
                    "            }",
                ))
            _emit_minecraft_actions(
                [subcommand["action"]],
                output,
                "sender",
                "player",
                "playerName",
                "args",
                3,
            )
            output.extend(("            return true;", "        }"))
        _emit_minecraft_actions(command["actions"], output, "sender", "player", "playerName", "args", 2)
        output.extend(("        return true;", "    }", ""))

    event_types = {
        "join": ("PlayerJoinEvent", "onScjJoin", "event.getPlayer()"),
        "quit": ("PlayerQuitEvent", "onScjQuit", "event.getPlayer()"),
        "chat": ("AsyncPlayerChatEvent", "onScjChat", "event.getPlayer()"),
        "block_break": ("BlockBreakEvent", "onScjBlockBreak", "event.getPlayer()"),
        "block_place": ("BlockPlaceEvent", "onScjBlockPlace", "event.getPlayer()"),
        "death": ("PlayerDeathEvent", "onScjDeath", "event.getEntity()"),
        "respawn": ("PlayerRespawnEvent", "onScjRespawn", "event.getPlayer()"),
        "interact": ("PlayerInteractEvent", "onScjInteract", "event.getPlayer()"),
    }
    for index, event in enumerate(plugin["events"]):
        event_type, method_name, player_getter = event_types[event["event"]]
        output.extend((
            "    @EventHandler",
            f"    public void {method_name}{index}({event_type} event) {{",
            f"        Player player = {player_getter};",
            "        String playerName = player.getName();",
        ))
        if _actions_need_world(event["actions"]):
            output.append("        World world = player.getWorld();")
        if event["event"] == "chat":
            output.append("        Bukkit.getScheduler().runTask(this, () -> {")
            _emit_minecraft_actions(
                event["actions"], output, "player", "player", "playerName", "new String[0]", 3
            )
            output.append("        });")
        else:
            _emit_minecraft_actions(
                event["actions"], output, "player", "player", "playerName", "new String[0]", 2
            )
        output.extend(("    }", ""))

    for function in plugin["functions"]:
        parameters = ", ".join(
            f"{parameter['type']} {parameter['name']}"
            for parameter in function["parameters"]
        )
        expression = _java_expression(function["expr"], function["line"])
        output.extend((
            f"    private {function['return_type']} {function['name']}({parameters}) {{",
            f"        return {expression};",
            "    }",
            "",
        ))

    if needs_reload_config:
        output.extend(("    private void reloadScratchConfig() {", "        reloadConfig();"))
        for key, setting in plugin["config"].items():
            output.append(
                f"        getConfig().addDefault({_java_string(key)}, "
                f"{_minecraft_config_java(setting)});"
            )
        if plugin["config"]:
            output.append("        getConfig().options().copyDefaults(true);")
        output.extend(("        saveConfig();", "    }", ""))
    output.extend((
        "    private String render(String text, String playerName, String[] args) {",
        '        String rendered = text.replace("{player}", playerName);',
        '        rendered = rendered.replace("{args}", String.join(" ", args));',
        "        for (int index = 0; index < args.length; index++) {",
        '            rendered = rendered.replace("{arg:" + index + "}", args[index]);',
        "        }",
        '        rendered = rendered.replaceAll("\\\\{arg:[0-9]+\\\\}", "");',
    ))
    for key, setting in plugin["config"].items():
        output.append(
            f"        rendered = rendered.replace({_java_string('{config:' + key + '}')}, "
            f"String.valueOf(getConfig().get({_java_string(key)}, "
            f"{_minecraft_config_java(setting)})));"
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
            descriptor.extend((
                f"  {command['name']}:",
                f"    description: {json.dumps(command.get('description', 'ScratchCode command'), ensure_ascii=True)}",
                f"    usage: {json.dumps(command.get('usage', '/' + command['name']), ensure_ascii=True)}",
            ))
            for key, yaml_key in (
                ("permission", "permission"),
                ("permission_message", "permission-message"),
            ):
                if key in command:
                    descriptor.append(
                        f"    {yaml_key}: {json.dumps(command[key], ensure_ascii=True)}"
                    )
    if plugin["permissions"]:
        descriptor.append("permissions:")
        for name, permission in plugin["permissions"].items():
            descriptor.extend((
                f"  {name}:",
                f"    default: {permission['default']}",
            ))
            if permission["description"]:
                descriptor.append(
                    f"    description: {json.dumps(permission['description'], ensure_ascii=True)}"
                )
    config_yaml = "\n".join(
        f"{key}: {_minecraft_config_yaml(setting)}"
        for key, setting in plugin["config"].items()
    )
    return class_name, java_source, "\n".join(descriptor) + "\n", config_yaml


def _java_string(value):
    return json.dumps(value, ensure_ascii=True)


def _minecraft_config_java(setting):
    value = setting["value"]
    if setting["type"] == "string":
        return _java_string(value)
    if setting["type"] == "boolean":
        return "true" if value else "false"
    return str(value)


def _minecraft_config_yaml(setting):
    value = setting["value"]
    if setting["type"] == "string":
        return json.dumps(value, ensure_ascii=True)
    if setting["type"] == "boolean":
        return "true" if value else "false"
    return str(value)


def _walk_minecraft_actions(actions):
    for action in actions:
        yield action
        if action["kind"] in ("schedule", "permission_check"):
            yield from _walk_minecraft_actions([action["action"]])


def _actions_require_player(actions):
    player_actions = {
        "heal", "feed", "teleport", "give", "effect", "kick",
        "set_time", "weather", "gamemode",
    }
    return any(action["kind"] in player_actions for action in _walk_minecraft_actions(actions))


def _actions_need_world(actions):
    return any(
        action["kind"] in {"teleport", "set_time", "weather"}
        for action in _walk_minecraft_actions(actions)
    )


def _emit_minecraft_actions(
    actions, output, recipient, player, player_name, args, indentation
):
    prefix = "    " * indentation
    for action in actions:
        kind = action["kind"]
        if kind == "permission_check":
            output.append(
                f"{prefix}if ({recipient}.hasPermission({_java_string(action['permission'])})) {{"
            )
            _emit_minecraft_actions(
                [action["action"]], output, recipient, player, player_name, args, indentation + 1
            )
            output.append(f"{prefix}}}")
            continue
        if kind == "schedule":
            method = "runTaskLater" if action["schedule"] == "delay" else "runTaskTimer"
            delay = f"{action['seconds']}L * 20L"
            period = f", {delay}" if action["schedule"] == "every" else ""
            output.append(
                f"{prefix}Bukkit.getScheduler().{method}(this, () -> {{"
            )
            _emit_minecraft_actions(
                [action["action"]], output, recipient, player, player_name, args, indentation + 1
            )
            output.append(f"{prefix}}}, {delay}{period});")
            continue
        if kind in ("message", "broadcast", "kick"):
            if action["value_kind"] == "text":
                message = _java_string(action["text"])
            else:
                expression = _java_expression(action["expr"], action["line"])
                message = f"String.valueOf({expression})"
            rendered = f"render({message}, {player_name}, {args})"
            if kind == "message":
                output.append(f"{prefix}{recipient}.sendMessage({rendered});")
            elif kind == "broadcast":
                output.append(f"{prefix}Bukkit.broadcastMessage({rendered});")
            else:
                output.append(f"{prefix}{player}.kickPlayer({rendered});")
        elif kind == "reload_config":
            output.append(f"{prefix}reloadScratchConfig();")
        elif kind == "heal":
            if action["amount"]:
                amount = _java_expression(action["amount"], action["line"])
                output.append(
                    f"{prefix}{player}.setHealth(Math.min({player}.getMaxHealth(), "
                    f"{player}.getHealth() + ({amount})));"
                )
            else:
                output.append(f"{prefix}{player}.setHealth({player}.getMaxHealth());")
        elif kind == "feed":
            amount = _java_expression(action["amount"], action["line"]) if action["amount"] else "20"
            output.append(
                f"{prefix}{player}.setFoodLevel(Math.min(20, {player}.getFoodLevel() + ({amount})));"
            )
        elif kind == "teleport":
            coordinates = ", ".join(
                _java_expression(expression, action["line"])
                for expression in action["coordinates"]
            )
            output.append(f"{prefix}{player}.teleport(new Location(world, {coordinates}));")
        elif kind == "give":
            amount = _java_expression(action["amount"], action["line"])
            output.append(
                f"{prefix}{player}.getInventory().addItem(new ItemStack("
                f"Material.{action['material']}, (int) ({amount})));"
            )
        elif kind == "effect":
            duration = _java_expression(action["duration"], action["line"])
            amplifier = _java_expression(action["amplifier"], action["line"])
            output.append(
                f"{prefix}{player}.addPotionEffect(new PotionEffect("
                f"PotionEffectType.getByName({_java_string(action['effect'])}), "
                f"(int) (({duration}) * 20), (int) ({amplifier})));"
            )
        elif kind == "set_time":
            expression = _java_expression(action["expr"], action["line"])
            output.append(f"{prefix}world.setTime((long) ({expression}));")
        elif kind == "weather":
            storm = "false" if action["weather"] == "clear" else "true"
            thunder = "true" if action["weather"] == "thunder" else "false"
            output.append(f"{prefix}world.setStorm({storm});")
            output.append(f"{prefix}world.setThundering({thunder});")
        elif kind == "gamemode":
            output.append(f"{prefix}{player}.setGameMode(GameMode.{action['mode']});")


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
