"""Guard implementations for resources checks."""

from __future__ import annotations

import re

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, register
from .analysis import (
    _field, _mode_is_write_or_unknown, _module_root, _nearest_function, _nearest_loop, _resource_loader_info, _single_assignment_name, _text, _walk,
)

@register("resource_not_explicitly_closed")
def _check_resource_not_explicitly_closed(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    handle = captures.get(str(definition.get("variable", "handle")), "")
    body = _field(node, "body")
    closed = bool(handle) and body is not None and any(
        candidate.type in {"call", "call_expression", "method_invocation"}
        and re.search(rf"\b{re.escape(handle)}\s*(?:\.|->)\s*close\s*\(", _text(candidate))
        for candidate in _walk(body)
    )
    return Guard(
        name,
        FAILED if closed else UNRESOLVED,
        "an explicit close call is present in the loop"
        if closed
        else "no explicit close call is present; ownership and cleanup outside the loop are unknown",
    )

@register("assigned_file_not_closed")
def _check_assigned_file_not_closed(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    statement = node.parent.parent if node.parent is not None else None
    assignment = _single_assignment_name(statement)
    handle = None if assignment is None else assignment[0]
    function = _nearest_function(node)
    body = None if function is None else _field(function, "body")
    ancestor = node.parent
    in_context_manager = False
    while ancestor is not None and ancestor is not function:
        in_context_manager = in_context_manager or ancestor.type == "with_statement"
        ancestor = ancestor.parent
    closed = (
        handle is not None
        and body is not None
        and any(
            candidate.type in {"call", "call_expression", "method_invocation"}
            and re.search(rf"\b{re.escape(handle)}\s*\.\s*close\s*\(", _text(candidate))
            for candidate in _walk(body)
        )
    )
    used = (
        handle is not None
        and body is not None
        and any(
            candidate.type in {"call", "call_expression", "method_invocation"}
            and re.search(
                rf"\b{re.escape(handle)}\s*\.\s*(?:read|readline|readlines|write|writelines|seek)\s*\(",
                _text(candidate),
            )
            for candidate in _walk(body)
        )
    )
    transferred = (
        handle is not None
        and body is not None
        and any(
            candidate.type == "return_statement"
            and _text(candidate).strip() == f"return {handle}"
            for candidate in _walk(body)
        )
    )
    valid = (
        node.type == "call"
        and handle is not None
        and function is not None
        and not in_context_manager
        and not closed
        and used
        and not transferred
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "only a locally assigned, used file handle with no explicit close or direct ownership transfer is matched",
    )

@register("repeated_resource_loading")
def _check_repeated_resource_loading(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    info = _resource_loader_info(node)
    valid = False
    detail = "call is not a repeated literal-path resource load"
    if info is not None:
        loader, path_node, mode_node = info
        if not _mode_is_write_or_unknown(mode_node):
            loop = _nearest_loop(node)
            function = _nearest_function(node)
            inside_loop_with = False
            if loop is not None:
                ancestor = node.parent
                while ancestor is not None and ancestor is not loop:
                    if ancestor.type == "with_statement":
                        inside_loop_with = True
                        break
                    ancestor = ancestor.parent
            if inside_loop_with:
                detail = "per-iteration with-open acquisition is owned by C3.S3.R4"
            else:
                path_text = _text(path_node)
                if loop is not None:
                    scope = _field(loop, "body")
                elif function is not None:
                    scope = _field(function, "body")
                else:
                    scope = _module_root(node)
                if scope is not None:
                    matches = []
                    for candidate in _walk(scope):
                        candidate_info = _resource_loader_info(candidate)
                        if candidate_info is None:
                            continue
                        c_loader, c_path, c_mode = candidate_info
                        if c_loader != loader or _text(c_path) != path_text:
                            continue
                        if _mode_is_write_or_unknown(c_mode):
                            continue
                        matches.append(candidate)
                    repeated = loop is not None or len(matches) >= 2
                    earliest = min((item.start_byte for item in matches), default=None)
                    if repeated and earliest == node.start_byte:
                        valid = True
                        detail = ""
                        context["loader"] = loader
                        context["path"] = path_text
                    elif not repeated:
                        detail = "the same literal resource is not loaded repeatedly in this scope"
                    else:
                        detail = "another occurrence of the same resource load is reported first"
        else:
            detail = "resource is opened in write or unknown mode"
    return Guard(name, PASSED if valid else FAILED, detail)
