import ast
import json
import re

from .compiler import CompileError, _strip_comment


_NAME = r"[A-Za-z_]\w*"
_REQUEST_VALUE = re.compile(r"request\.(path|query)\.([A-Za-z_]\w*)$")
_BODY_VALUE = re.compile(r"request\.body(?:\.([A-Za-z_]\w*))?$")


def parse_backend(source):
    backend_name = None
    stores = []
    routes = []
    current_route = None

    for line_number, raw in enumerate(source.splitlines(), 1):
        line = _strip_comment(raw)
        if not line:
            continue
        if line == "}":
            if current_route is None:
                raise CompileError(f"line {line_number}: unexpected '}}'")
            current_route = None
            continue

        if current_route is not None:
            if current_route["response"] is not None:
                raise CompileError(
                    f"line {line_number}: `respond` must be the last statement in a route"
                )
            statement = re.fullmatch(r"respond\s+(.+)", line, re.IGNORECASE)
            if statement:
                current_route["response"] = _expression(statement.group(1), stores, line_number)
                current_route["response_line"] = line_number
                continue
            statement = re.fullmatch(
                rf"append\s+(.+)\s+to\s+({_NAME})",
                line,
                re.IGNORECASE,
            )
            if statement:
                value = _expression(statement.group(1), stores, line_number)
                store_name = statement.group(2)
                _require_store(store_name, stores, line_number)
                current_route["actions"].append(
                    {"kind": "append", "store": store_name, "value": value, "line": line_number}
                )
                continue
            statement = re.fullmatch(
                rf"set\s+({_NAME})\s+to\s+(.+)",
                line,
                re.IGNORECASE,
            )
            if statement:
                store_name = statement.group(1)
                _require_store(store_name, stores, line_number)
                value = _expression(statement.group(2), stores, line_number)
                current_route["actions"].append(
                    {"kind": "set", "store": store_name, "value": value, "line": line_number}
                )
                continue
            statement = re.fullmatch(rf"clear\s+({_NAME})", line, re.IGNORECASE)
            if statement:
                store_name = statement.group(1)
                _require_store(store_name, stores, line_number)
                current_route["actions"].append(
                    {"kind": "clear", "store": store_name, "line": line_number}
                )
                continue
            raise CompileError(f"line {line_number}: unknown backend statement '{line}'")

        declaration = re.fullmatch(r"backend\s+(.+)", line, re.IGNORECASE)
        if declaration:
            if backend_name is not None or routes or stores:
                raise CompileError(f"line {line_number}: `backend` must be the first declaration")
            backend_name = _quoted_text(declaration.group(1), line_number)
            continue
        store = re.fullmatch(rf"store\s+({_NAME})", line, re.IGNORECASE)
        if store:
            name = store.group(1)
            if name in stores:
                raise CompileError(f"line {line_number}: duplicate store '{name}'")
            stores.append(name)
            continue

        route = re.fullmatch(
            rf"(GET|POST|PUT|DELETE)\s+({_NAME})\s+"
            r'("(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')\s*\{',
            line,
            re.IGNORECASE,
        )
        if not route:
            raise CompileError(
                f"line {line_number}: expected `backend`, `store`, or an HTTP route such as "
                '`get listItems "/api/items" {`'
            )
        method, name, raw_path = route.groups()
        path = _quoted_text(raw_path, line_number)
        _validate_path(path, line_number)
        if method.upper() == "GET" and path == "/__scratchcode/health":
            raise CompileError(f"line {line_number}: `/__scratchcode/health` is reserved for the runtime")
        if any(existing["name"] == name for existing in routes):
            raise CompileError(f"line {line_number}: duplicate route name '{name}'")
        if any(existing["method"] == method.upper() and existing["path"] == path for existing in routes):
            raise CompileError(f"line {line_number}: duplicate {method.upper()} route '{path}'")
        current_route = {
            "method": method.upper(),
            "name": name,
            "path": path,
            "line": line_number,
            "actions": [],
            "response": None,
        }
        routes.append(current_route)

    if current_route is not None:
        raise CompileError(f"line {current_route['line']}: missing '}}' for route")
    if backend_name is None:
        backend_name = "ScratchCode Backend"
    if not routes:
        raise CompileError("backend projects need at least one HTTP route")
    for route in routes:
        if route["response"] is None:
            raise CompileError(f"line {route['line']}: route '{route['name']}' needs a `respond` statement")
        path_names = re.findall(r"\{([A-Za-z_]\w*)\}", route["path"])
        if len(path_names) != len(set(path_names)):
            raise CompileError(f"line {route['line']}: path parameter names must be unique")
        expressions = [(route["response"], route.get("response_line", route["line"]))]
        expressions.extend(
            (action["value"], action["line"])
            for action in route["actions"]
            if "value" in action
        )
        for value, value_line in expressions:
            if value["kind"] == "path" and value["key"] not in path_names:
                raise CompileError(
                    f"line {value_line}: route '{route['name']}' has no path parameter '{value['key']}'"
                )
    return {"name": backend_name, "stores": stores, "routes": routes}


def compile_backend(source):
    backend = parse_backend(source)
    store_data = "\n".join(f"stores[{_json(name)}]=[];" for name in backend["stores"])
    route_data = []
    for route in backend["routes"]:
        actions = []
        for action in route["actions"]:
            store = f"stores[{_json(action['store'])}]"
            if action["kind"] == "append":
                actions.append(f"{store}.push({_javascript_value(action['value'])});")
            elif action["kind"] == "set":
                actions.append(f"{store}={_javascript_value(action['value'])};")
            else:
                actions.append(f"{store}.length=0;")
        action_code = "".join(actions)
        route_data.append(
            "  {method:"
            + _json(route["method"])
            + ",name:"
            + _json(route["name"])
            + ",path:"
            + _json(route["path"])
            + ",run:async request=>{"
            + action_code
            + "return "
            + _javascript_value(route["response"])
            + ";}},"
        )
    return f'''// Generated by ScratchCode from a .scb backend source.
"use strict";
const http=require("node:http");
const {{URL}}=require("node:url");
const stores=Object.create(null);
{store_data}
const routes=[
{chr(10).join(route_data)}
];
const backendName={_json(backend["name"])};
const maxBodyBytes=1024*1024;
function matchRoute(template,pathname) {{
  const expected=template.split("/");
  const actual=pathname.split("/");
  if(expected.length!==actual.length)return null;
  const params=Object.create(null);
  for(let index=0;index<expected.length;index++) {{
    const segment=expected[index];
    if(segment.startsWith("{{")&&segment.endsWith("}}")) {{
      params[segment.slice(1,-1)]=decodeURIComponent(actual[index]);
    }} else if(segment!==actual[index]) {{
      return null;
    }}
  }}
  return params;
}}
function readBody(request) {{
  return new Promise((resolve,reject)=>{{
    const chunks=[];
    let size=0;
    let tooLarge=false;
    request.on("data",chunk=>{{
      size+=chunk.length;
      if(size>maxBodyBytes){{tooLarge=true;chunks.length=0;return;}}
      chunks.push(chunk);
    }});
    request.on("end",()=>{{
      if(tooLarge){{reject(Object.assign(new Error("Request body is too large"),{{status:413}}));return;}}
      if(!chunks.length){{resolve(null);return;}}
      try{{resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")));}}
      catch{{reject(Object.assign(new Error("Request body must be valid JSON"),{{status:400}}));}}
    }});
    request.on("error",reject);
  }});
}}
function sendJson(response,status,value) {{
  response.writeHead(status,{{"Content-Type":"application/json; charset=utf-8",
    "Access-Control-Allow-Origin":"*","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS",
    "Access-Control-Allow-Headers":"Content-Type"}});
  response.end(status===204?"":JSON.stringify(value));
}}
const server=http.createServer(async(request,response)=>{{
  if(request.method==="OPTIONS"){{sendJson(response,204,null);return;}}
  const url=new URL(request.url,"http://localhost");
  if(request.method==="GET"&&url.pathname==="/__scratchcode/health"){{sendJson(response,200,{{status:"ok"}});return;}}
  for(const route of routes) {{
    if(route.method!==request.method)continue;
    let params;
    try{{params=matchRoute(route.path,url.pathname);}}
    catch{{continue;}}
    if(params===null)continue;
    try{{
      const body=await readBody(request);
      const query=Object.fromEntries(url.searchParams.entries());
      const value=await route.run({{body,params,query,stores}});
      sendJson(response,200,value===undefined?null:value);
    }}catch(error){{
      sendJson(response,error.status||500,{{error:error.status?error.message:"Backend route failed"}});
      if(!error.status)console.error("Route "+route.name+" failed:",error);
    }}
    return;
  }}
  sendJson(response,404,{{error:"Route not found"}});
}});
const port=Number(process.env.SCRATCHCODE_BACKEND_PORT||process.env.BACKEND_PORT||4174);
const host=process.env.SCRATCHCODE_HOST||"127.0.0.1";
server.on("error",error=>{{console.error("Backend server failed:",error.message);process.exitCode=1;}});
server.listen(port,host,()=>console.log(backendName+" listening on http://"+host+":"+port));
'''


def _expression(text, stores, line):
    text = text.strip()
    request_value = _REQUEST_VALUE.fullmatch(text)
    if request_value:
        return {"kind": request_value.group(1), "key": request_value.group(2)}
    body_value = _BODY_VALUE.fullmatch(text)
    if body_value:
        return {"kind": "body", "key": body_value.group(1)}
    if text in stores:
        return {"kind": "store", "name": text}
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        try:
            value = ast.literal_eval(text)
        except (ValueError, SyntaxError):
            raise CompileError(f"line {line}: unsupported backend value '{text}'") from None
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return {"kind": "literal", "value": value}
    raise CompileError(f"line {line}: unsupported backend value '{text}'")


def _javascript_value(value):
    if value["kind"] == "literal":
        return _json(value["value"])
    if value["kind"] == "store":
        return f"stores[{_json(value['name'])}]"
    if value["kind"] == "body" and value.get("key"):
        return f"request.body?.[{_json(value['key'])}]"
    if value["kind"] == "body":
        return "request.body"
    if value["kind"] == "path":
        return f"request.params[{_json(value['key'])}]"
    if value["kind"] == "query":
        return f"request.query[{_json(value['key'])}]"
    raise AssertionError(f"unknown backend value {value['kind']}")


def _quoted_text(text, line):
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        raise CompileError(f"line {line}: expected quoted text") from None
    if not isinstance(value, str):
        raise CompileError(f"line {line}: expected quoted text")
    return value


def _require_store(name, stores, line):
    if name not in stores:
        raise CompileError(f"line {line}: store '{name}' must be declared before its use")


def _validate_path(path, line):
    if not path.startswith("/") or "?" in path or "#" in path or "\\" in path:
        raise CompileError(f"line {line}: route paths must start with '/' and cannot include a query or fragment")
    segments = path.split("/")[1:]
    for segment in segments:
        if not segment or segment in (".", ".."):
            raise CompileError(f"line {line}: route paths cannot contain empty or relative path segments")
        if segment.startswith("{") and segment.endswith("}"):
            if not re.fullmatch(rf"\{{{_NAME}\}}", segment):
                raise CompileError(f"line {line}: path parameters must use '{{name}}' segments")
        elif "{" in segment or "}" in segment or not re.fullmatch(r"[A-Za-z0-9._~-]+", segment):
            raise CompileError(f"line {line}: invalid route path segment '{segment}'")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
