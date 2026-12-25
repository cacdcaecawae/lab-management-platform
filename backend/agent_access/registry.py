"""What a tool is: which arguments it takes, who gets it, and how it reaches the site's own REST API as the member."""
import json
import re
from dataclasses import dataclass
from io import BytesIO
from typing import Callable
from urllib.parse import urlencode

from django.core.handlers.wsgi import WSGIRequest
from django.urls import resolve
from rest_framework import serializers

from accounts.models import User
from core import modules

TOOLS = {}


class Refused(Exception):
    """An answer the model should read and act on, in the words of the page."""


@dataclass
class Tool:
    name: str
    description: str
    run: Callable
    modules: set
    args: dict
    write: bool
    when: Callable

    def open_to(self, user, enabled):
        return bool(not self.modules or self.modules & enabled) and self.when(user)

    def described(self):
        return {
            "name": self.name, "description": self.description,
            "inputSchema": {
                "type": "object", "properties": {name: schema(field) for name, field in self.args.items()},
                "required": [name for name, field in self.args.items() if field.required], "additionalProperties": False,
            },
            # Without these Codex asks before every single lookup.
            "annotations": {"readOnlyHint": not self.write, "destructiveHint": self.write, "openWorldHint": False},
        }

    def checked(self, given):
        """The endpoints ignore a misspelt name and answer for the default week instead: refused here."""
        if unknown := set(given) - set(self.args):
            raise Refused(f"没有这些参数：{'、'.join(sorted(unknown))}。可用：{'、'.join(self.args) or '无'}")
        form = type("Arguments", (serializers.Serializer,), dict(self.args))(data=given)
        if not form.is_valid():
            raise Refused("参数有误：" + json.dumps(form.errors, ensure_ascii=False))
        return form.validated_data


def tool(description, *, module=(), args=None, write=False, when=lambda user: True):
    """module: one key, or several of which any one is enough."""
    def register(run):
        keys = {module} if isinstance(module, str) else set(module)
        TOOLS[run.__name__] = Tool(run.__name__, description, run, keys, args or {}, write, when)
        return run
    return register


def available(user):
    enabled = modules.for_user(user)
    return {name: item for name, item in TOOLS.items() if item.open_to(user, enabled)}


def schema(field):
    if isinstance(field, serializers.ListField):
        spec = {"type": "array", "items": schema(field.child)}
    elif isinstance(field, serializers.BooleanField):
        spec = {"type": "boolean"}
    elif isinstance(field, serializers.IntegerField):
        spec = {"type": "integer"}
    elif isinstance(field, serializers.ChoiceField):
        spec = {"type": "string", "enum": list(field.choices)}
    elif isinstance(field, serializers.DateTimeField):
        spec = {"type": "string", "format": "date-time"}
    elif isinstance(field, serializers.DateField):
        spec = {"type": "string", "format": "date"}
    elif isinstance(field, serializers.CharField):
        spec = {"type": "string"}
    else:
        raise TypeError(field)
    return {**spec, "description": field.help_text} if field.help_text else spec


class Site:
    """The site's own API as the member: roles, scope, switches, transactions and notices stay with its views."""

    def __init__(self, request, key):
        self.request, self.key, self.user = request, key, key.member

    def get(self, path, **query):
        return self._call("GET", path, {k: v for k, v in query.items() if v is not None})

    def post(self, path, data):
        return self._call("POST", path, {}, data)

    def patch(self, path, data):
        return self._call("PATCH", path, {}, data)

    def _call(self, method, path, query, data=None):
        body = b"" if data is None else json.dumps(data, default=str).encode()
        environ = {k: v for k, v in self.request.META.items() if k not in ("HTTP_COOKIE", "HTTP_AUTHORIZATION")}
        environ.update({"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": urlencode(query),
                        "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)), "wsgi.input": BytesIO(body)})
        inner = WSGIRequest(environ)
        inner.user = inner._force_auth_user = self.user
        match = resolve(path)
        response = match.func(inner, *match.args, **match.kwargs)
        response.render()
        answer = json.loads(response.content or b"null")
        if response.status_code >= 400:
            errors, message = answer.get("errors"), answer.get("message", "操作没有成功")
            if response.status_code == 404 and message.isascii():  # Django's own "No Task matches the given query."
                message = "没有找到，或本人无权查看"
            raise Refused(message + (json.dumps(errors, ensure_ascii=False) if errors else ""))
        return answer


def pick(row, *names, **renamed):
    """Only what is named here leaves the site. A name leads down to a plain value ("owner.name"): an object is an error,
    so that a field added to an endpoint later is not passed on unnoticed."""
    result = {}
    for name, path in [*((n, n) for n in names), *renamed.items()]:
        value = row
        for part in path.split("."):
            value = None if value is None else value[part]
        if isinstance(value, dict) or isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
            raise TypeError(f"{path} is not a plain value")
        result[name] = value
    return result


def paged(data, page, rows):
    return {"count": data["count"], "page": page, "more": bool(data["next"]), "items": rows}


def without_login_names(user, value):
    """The pages show a member who has not filled in a name by login name, which is often the student number."""
    rows = dict(User.objects.filter(group_id=user.group_id, name="").values_list("username", "pk"))
    if not rows:
        return value
    names = "|".join(re.escape(name) for name in sorted(rows, key=len, reverse=True))
    pattern = re.compile(rf"(?<![A-Za-z0-9_])(?:{names})(?![A-Za-z0-9_])")

    def walk(item):
        if isinstance(item, str):
            return pattern.sub(lambda found: f"成员 {rows[found[0]]}", item)
        if isinstance(item, dict):
            return {k: walk(v) for k, v in item.items()}
        return [walk(v) for v in item] if isinstance(item, list) else item
    return walk(value)
