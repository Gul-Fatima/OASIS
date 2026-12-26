"""Language-agnostic adapters for the tree-sitter based parser.

Each adapter bundles the pieces that differ between languages:
- the tree-sitter Language (grammar) and parser,
- which node types represent which concept (read from JSON config),
- small extraction helpers for language-specific node shapes.

Adding a new language means:
1. Adding a JSON config file in configs/
2. Installing the tree-sitter grammar for that language
No Python code changes needed.

Based on: SMART-Dal/codegreen (MPL-2.0) config-driven approach.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .language_config import LanguageConfig, get_language_config_manager

if TYPE_CHECKING:
    from collections.abc import Callable
    from tree_sitter import Node

# Common builtin call names treated as I/O operations (Python).
_IO_NAMES = frozenset({
    "open", "print", "input", "read", "readline", "readlines",
    "write", "writelines", "close",
})


@dataclass(frozen=True)
class LanguageConcepts:
    """Common semantic node-type sets used by reusable analysis guards.

    Guards ask for concepts such as ``loops`` or ``strings`` instead of
    hard-coding one language's Tree-sitter node names. Each language adapter
    owns the mapping from those concepts to its own grammar.
    """

    loops: frozenset[str]
    for_loops: frozenset[str]
    functions: frozenset[str]
    classes: frozenset[str]
    calls: frozenset[str]
    conditionals: frozenset[str]
    blocks: frozenset[str]
    statements: frozenset[str]
    terminators: frozenset[str]
    break_continue: frozenset[str]
    identifiers: frozenset[str]
    name_identifiers: frozenset[str]
    assignments: frozenset[str]
    updates: frozenset[str]
    expression_statements: frozenset[str]
    arithmetic_expressions: frozenset[str]
    strings: frozenset[str]
    numbers: frozenset[str]
    floats: frozenset[str]
    integers: frozenset[str]
    booleans: frozenset[str]
    nulls: frozenset[str]
    character_literals: frozenset[str]
    simple_literals: frozenset[str]
    literal_nodes: frozenset[str]
    lists: frozenset[str]
    collections: frozenset[str]
    members: frozenset[str]
    subscripts: frozenset[str]
    simple_conditions: frozenset[str]
    simple_expressions: frozenset[str]

    @property
    def assignment_like(self) -> frozenset[str]:
        return self.assignments | self.updates

    @property
    def literal_values(self) -> frozenset[str]:
        return self.strings | self.numbers | self.booleans | self.nulls | self.character_literals


@dataclass
class LanguageAdapter:
    """Everything the generic walker needs for one language."""

    language: str

    # Common semantic node-type sets (loaded per language below)
    concepts: LanguageConcepts = None  # type: ignore[assignment]

    # tree-sitter Language object (grammar)
    grammar: object = None  # tree_sitter.Language

    # Node types per concept (loaded from JSON config)
    function_types: frozenset[str] = field(default_factory=frozenset)
    class_types: frozenset[str] = field(default_factory=frozenset)
    loop_types: frozenset[str] = field(default_factory=frozenset)
    conditional_types: frozenset[str] = field(default_factory=frozenset)
    call_types: frozenset[str] = field(default_factory=frozenset)
    data_types: frozenset[str] = field(default_factory=frozenset)
    import_types: frozenset[str] = field(default_factory=frozenset)
    wrapper_types: frozenset[str] = field(default_factory=frozenset)

    # Language-specific extraction rules
    param_names: Callable = None
    call_name: Callable = None
    call_arg_count: Callable = None
    import_roots: Callable = None
    complexity: Callable = None

    io_names: frozenset[str] = _IO_NAMES


# --- Generic helpers (work for any tree-sitter language) ---

def _node_text(node: Node | None) -> str | None:
    if node is None:
        return None
    return node.text.decode("utf-8", errors="replace")


def _first_identifier(node: Node) -> str | None:
    """Text of the first identifier anywhere under node."""
    if node.type == "identifier":
        return _node_text(node)
    for child in node.named_children:
        found = _first_identifier(child)
        if found is not None:
            return found
    return None


# --- Python-specific helpers ---

def _python_param_names(parameters: Node | None) -> list[str]:
    """Extract argument names from a parameters node."""
    if parameters is None:
        return []
    names = []
    for child in parameters.named_children:
        if child.type == "identifier":
            names.append(_node_text(child) or "")
        else:
            name = _first_identifier(child)
            if name is not None:
                names.append(name)
    return names


def _python_call_name(node: Node) -> str | None:
    """Resolve a call node to the called function's simple name."""
    callee = node.child_by_field_name("function")
    if callee is None:
        return None
    if callee.type == "identifier":
        return _node_text(callee)
    if callee.type == "attribute":
        attr = callee.child_by_field_name("attribute")
        return _node_text(attr) if attr is not None else None
    return None


def _python_call_arg_count(node: Node) -> int:
    args = node.child_by_field_name("arguments")
    return len(args.named_children) if args is not None else 0


def _python_import_roots(node: Node) -> list[str]:
    roots: list[str] = []
    if node.type == "import_statement":
        for child in node.named_children:
            if child.type in {"dotted_name", "aliased_import"}:
                root = _first_identifier(child)
                if root is not None:
                    roots.append(root)
    elif node.type == "import_from_statement":
        module = node.named_children[0] if node.named_children else None
        if module is not None and module.type == "dotted_name":
            root = _first_identifier(module)
            if root is not None:
                roots.append(root)
        elif module is not None and module.type == "relative_import":
            root = _first_identifier(module)
            if root is not None:
                roots.append(root)
    return roots


def _python_complexity(source: str) -> dict[tuple[str, int], int]:
    try:
        from radon.complexity import cc_visit
        return {(block.name, block.lineno): block.complexity for block in cc_visit(source)}
    except Exception:
        return {}


# --- Generic helpers for any language ---

def _generic_param_names(parameters: Node | None) -> list[str]:
    """Generic parameter extraction — works for most C-like languages."""
    if parameters is None:
        return []
    names = []
    for child in parameters.named_children:
        if child.type == "identifier":
            names.append(_node_text(child) or "")
        elif child.type == "formal_parameter":
            # Java/C++ style: type + name
            name_child = child.child_by_field_name("name")
            if name_child:
                names.append(_node_text(name_child) or "")
            else:
                name = _first_identifier(child)
                if name:
                    names.append(name)
        else:
            name = _first_identifier(child)
            if name:
                names.append(name)
    return names


def _generic_call_name(node: Node) -> str | None:
    """Generic call name extraction."""
    # Try field-based first (Python-style)
    callee = node.child_by_field_name("function")
    if callee is not None:
        return _node_text(callee) if callee.type == "identifier" else _first_identifier(callee)

    # Try method_name field (Java/C++ style)
    name = node.child_by_field_name("name")
    if name is not None:
        return _node_text(name)

    # Fallback: first identifier
    return _first_identifier(node)


def _generic_call_arg_count(node: Node) -> int:
    args = node.child_by_field_name("arguments")
    if args is not None:
        return len(args.named_children)
    # Try argument_list (Java/C++ style)
    for child in node.named_children:
        if child.type == "argument_list":
            return len(child.named_children)
    return 0


def _generic_import_roots(node: Node) -> list[str]:
    """Generic import root extraction."""
    roots: list[str] = []
    # import_statement (Python)
    if node.type == "import_statement":
        for child in node.named_children:
            root = _first_identifier(child)
            if root:
                roots.append(root)
    # import_from_statement (Python)
    elif node.type == "import_from_statement":
        module = node.named_children[0] if node.named_children else None
        if module:
            root = _first_identifier(module)
            if root:
                roots.append(root)
    # import_declaration (Java/C++)
    elif node.type == "import_declaration":
        root = _first_identifier(node)
        if root:
            roots.append(root)
    # #include (C/C++)
    elif node.type == "preproc_include":
        root = _first_identifier(node)
        if root:
            roots.append(root)
    return roots


def _generic_complexity(source: str) -> dict[tuple[str, int], int]:
    """Generic complexity — tries radon, falls back to empty."""
    try:
        from radon.complexity import cc_visit
        return {(block.name, block.lineno): block.complexity for block in cc_visit(source)}
    except Exception:
        return {}


def _noop_complexity(source: str) -> dict[tuple[str, int], int]:
    """No-op for languages without radon support."""
    return {}


# --- Adapter builders ---

_COMMON_LOOPS = frozenset({
    "for_statement", "for_range_loop", "while_statement",
    "for_in_statement", "enhanced_for_statement",
})
_COMMON_FOR_LOOPS = frozenset({
    "for_statement", "for_range_loop", "for_in_statement", "enhanced_for_statement",
})
_COMMON_FUNCTIONS = frozenset({
    "arrow_function", "function_declaration", "function_definition",
    "function_expression", "method_definition",
})
_COMMON_TERMINATORS = frozenset({
    "return_statement", "raise_statement", "throw_statement",
    "break_statement", "continue_statement",
})
_COMMON_BREAK_CONTINUE = frozenset({"break_statement", "continue_statement"})
_COMMON_IDENTIFIERS = frozenset({"identifier"})
_COMMON_NAME_IDENTIFIERS = frozenset({
    "identifier", "field_identifier", "property_identifier",
})
_COMMON_LITERAL_NODES = frozenset({
    "integer", "float", "number", "number_literal", "string", "string_literal",
    "character_literal", "true", "false", "none",
})

_CONCEPTS: dict[str, LanguageConcepts] = {
    "python": LanguageConcepts(
        loops=_COMMON_LOOPS,
        for_loops=_COMMON_FOR_LOOPS,
        functions=_COMMON_FUNCTIONS,
        classes=frozenset({"class_definition"}),
        calls=frozenset({"call"}),
        conditionals=frozenset({"if_statement", "elif_clause"}),
        blocks=frozenset({"block"}),
        statements=frozenset({
            "expression_statement", "if_statement", "for_statement",
            "while_statement", "return_statement", "raise_statement",
        }),
        terminators=_COMMON_TERMINATORS,
        break_continue=_COMMON_BREAK_CONTINUE,
        identifiers=_COMMON_IDENTIFIERS,
        name_identifiers=_COMMON_NAME_IDENTIFIERS,
        assignments=frozenset({"assignment", "augmented_assignment"}),
        updates=frozenset({"update_expression"}),
        expression_statements=frozenset({"expression_statement"}),
        arithmetic_expressions=frozenset({"binary_operator"}),
        strings=frozenset({"string", "concatenated_string", "interpolation"}),
        numbers=frozenset({"integer", "float"}),
        floats=frozenset({"float"}),
        integers=frozenset({"integer"}),
        booleans=frozenset({"true", "false"}),
        nulls=frozenset({"none"}),
        character_literals=frozenset(),
        simple_literals=frozenset({
            "integer", "float", "string", "true", "false", "none",
        }),
        literal_nodes=_COMMON_LITERAL_NODES,
        lists=frozenset({"list"}),
        collections=frozenset({
            "list", "list_comprehension", "dictionary", "set", "tuple",
            "set_comprehension", "dictionary_comprehension", "generator_expression",
        }),
        members=frozenset({"attribute"}),
        subscripts=frozenset({"subscript"}),
        simple_conditions=frozenset({"identifier", "true", "false", "integer"}),
        simple_expressions=frozenset({"identifier", "attribute", "field_expression", "member_expression"}),
    ),
    "cpp": LanguageConcepts(
        loops=_COMMON_LOOPS,
        for_loops=_COMMON_FOR_LOOPS,
        functions=_COMMON_FUNCTIONS,
        classes=frozenset({"class_specifier", "struct_specifier"}),
        calls=frozenset({"call_expression"}),
        conditionals=frozenset({"if_statement"}),
        blocks=frozenset({"compound_statement"}),
        statements=frozenset({
            "declaration", "expression_statement", "if_statement", "for_statement",
            "while_statement", "return_statement", "throw_statement",
        }),
        terminators=_COMMON_TERMINATORS,
        break_continue=_COMMON_BREAK_CONTINUE,
        identifiers=_COMMON_IDENTIFIERS,
        name_identifiers=_COMMON_NAME_IDENTIFIERS,
        assignments=frozenset({"assignment_expression"}),
        updates=frozenset({"update_expression"}),
        expression_statements=frozenset({"expression_statement"}),
        arithmetic_expressions=frozenset({"binary_expression"}),
        strings=frozenset({"string_literal"}),
        numbers=frozenset({"number_literal"}),
        floats=frozenset({"number_literal"}),
        integers=frozenset({"number_literal"}),
        booleans=frozenset({"true", "false"}),
        nulls=frozenset({"null", "none"}),
        character_literals=frozenset({"character_literal"}),
        simple_literals=frozenset({
            "number_literal", "string_literal", "character_literal",
            "true", "false", "null", "none",
        }),
        literal_nodes=_COMMON_LITERAL_NODES,
        lists=frozenset({"initializer_list"}),
        collections=frozenset({"initializer_list", "compound_literal_expression", "new_expression"}),
        members=frozenset({"field_expression"}),
        subscripts=frozenset({"subscript_expression"}),
        simple_conditions=frozenset({"identifier", "true", "false", "integer"}),
        simple_expressions=frozenset({"identifier", "attribute", "field_expression", "member_expression"}),
    ),
    "javascript": LanguageConcepts(
        loops=_COMMON_LOOPS,
        for_loops=_COMMON_FOR_LOOPS,
        functions=_COMMON_FUNCTIONS,
        classes=frozenset({"class_declaration"}),
        calls=frozenset({"call_expression"}),
        conditionals=frozenset({"if_statement"}),
        blocks=frozenset({"statement_block"}),
        statements=frozenset({
            "lexical_declaration", "variable_declaration", "expression_statement",
            "if_statement", "for_statement", "while_statement",
            "return_statement", "throw_statement",
        }),
        terminators=_COMMON_TERMINATORS,
        break_continue=_COMMON_BREAK_CONTINUE,
        identifiers=_COMMON_IDENTIFIERS,
        name_identifiers=_COMMON_NAME_IDENTIFIERS,
        assignments=frozenset({"assignment_expression", "augmented_assignment_expression"}),
        updates=frozenset({"update_expression"}),
        expression_statements=frozenset({"expression_statement"}),
        arithmetic_expressions=frozenset({"binary_expression"}),
        strings=frozenset({"string", "template_string"}),
        numbers=frozenset({"number"}),
        floats=frozenset({"number"}),
        integers=frozenset({"number"}),
        booleans=frozenset({"true", "false"}),
        nulls=frozenset({"null", "none"}),
        character_literals=frozenset(),
        simple_literals=frozenset({
            "number", "string", "true", "false", "null", "none",
        }),
        literal_nodes=_COMMON_LITERAL_NODES,
        lists=frozenset({"array"}),
        collections=frozenset({"array", "object", "new_expression"}),
        members=frozenset({"member_expression"}),
        subscripts=frozenset({"subscript_expression"}),
        simple_conditions=frozenset({"identifier", "true", "false", "integer"}),
        simple_expressions=frozenset({"identifier", "attribute", "field_expression", "member_expression"}),
    ),
    "java": LanguageConcepts(
        loops=frozenset({"for_statement", "enhanced_for_statement", "while_statement", "do_statement"}),
        for_loops=frozenset({"for_statement", "enhanced_for_statement"}),
        functions=frozenset({"method_declaration", "constructor_declaration"}),
        classes=frozenset({"class_declaration", "interface_declaration", "enum_declaration"}),
        calls=frozenset({"method_invocation"}),
        conditionals=frozenset({"if_statement"}),
        blocks=frozenset({"block"}),
        statements=frozenset({"local_variable_declaration", "expression_statement", "if_statement", "for_statement", "while_statement", "return_statement", "throw_statement"}),
        terminators=_COMMON_TERMINATORS,
        break_continue=_COMMON_BREAK_CONTINUE,
        identifiers=_COMMON_IDENTIFIERS,
        name_identifiers=_COMMON_NAME_IDENTIFIERS,
        assignments=frozenset({"assignment_expression"}),
        updates=frozenset({"update_expression"}),
        expression_statements=frozenset({"expression_statement"}),
        arithmetic_expressions=frozenset({"binary_expression"}),
        strings=frozenset({"string_literal"}),
        numbers=frozenset({"decimal_integer_literal", "hex_integer_literal", "decimal_floating_point_literal"}),
        floats=frozenset({"decimal_floating_point_literal"}),
        integers=frozenset({"decimal_integer_literal", "hex_integer_literal"}),
        booleans=frozenset({"true", "false"}),
        nulls=frozenset({"null_literal", "none"}),
        character_literals=frozenset({"character_literal"}),
        simple_literals=frozenset({"decimal_integer_literal", "decimal_floating_point_literal", "string_literal", "character_literal", "true", "false", "null_literal"}),
        literal_nodes=_COMMON_LITERAL_NODES,
        lists=frozenset({"array_initializer"}),
        collections=frozenset({"array_initializer", "new_array_expression", "new_object_expression"}),
        members=frozenset({"field_access"}),
        subscripts=frozenset({"array_access"}),
        simple_conditions=frozenset({"identifier", "true", "false", "integer"}),
        simple_expressions=frozenset({"identifier", "attribute", "field_expression", "member_expression"}),
    ),
    "c": LanguageConcepts(
        loops=frozenset({"for_statement", "while_statement", "do_statement"}),
        for_loops=frozenset({"for_statement"}),
        functions=frozenset({"function_definition"}),
        classes=frozenset(),
        calls=frozenset({"call_expression"}),
        conditionals=frozenset({"if_statement"}),
        blocks=frozenset({"compound_statement"}),
        statements=frozenset({"declaration", "expression_statement", "if_statement", "for_statement", "while_statement", "return_statement"}),
        terminators=_COMMON_TERMINATORS,
        break_continue=_COMMON_BREAK_CONTINUE,
        identifiers=_COMMON_IDENTIFIERS,
        name_identifiers=_COMMON_NAME_IDENTIFIERS,
        assignments=frozenset({"assignment_expression"}),
        updates=frozenset({"update_expression"}),
        expression_statements=frozenset({"expression_statement"}),
        arithmetic_expressions=frozenset({"binary_expression"}),
        strings=frozenset({"string_literal"}),
        numbers=frozenset({"number_literal"}),
        floats=frozenset({"number_literal"}),
        integers=frozenset({"number_literal"}),
        booleans=frozenset({"true", "false"}),
        nulls=frozenset({"null", "none"}),
        character_literals=frozenset({"character_literal"}),
        simple_literals=frozenset({"number_literal", "string_literal", "character_literal", "true", "false", "none"}),
        literal_nodes=_COMMON_LITERAL_NODES,
        lists=frozenset({"initializer_list"}),
        collections=frozenset({"initializer_list", "compound_literal_expression"}),
        members=frozenset({"field_expression"}),
        subscripts=frozenset({"subscript_expression"}),
        simple_conditions=frozenset({"identifier", "true", "false", "integer"}),
        simple_expressions=frozenset({"identifier", "attribute", "field_expression", "member_expression"}),
    ),
}


def _build_python() -> LanguageAdapter:
    """Build Python adapter from JSON config."""
    import tree_sitter_python
    from tree_sitter import Language, Parser

    mgr = get_language_config_manager()
    cfg = mgr.get_config("python")
    nt = cfg.node_types if cfg else {}
    grammar = Language(tree_sitter_python.language())

    return LanguageAdapter(
        language="python",
        grammar=grammar,
        concepts=_CONCEPTS["python"],
        function_types=frozenset(nt.get("function_types", ["function_definition"])),
        class_types=frozenset(nt.get("class_types", ["class_definition"])),
        loop_types=frozenset(nt.get("loop_types", ["for_statement", "while_statement"])),
        conditional_types=frozenset(nt.get("if_statement_types", ["if_statement", "elif_clause"])),
        call_types=frozenset({"call"}),
        data_types=frozenset({
            "list", "dictionary", "set", "tuple",
            "list_comprehension", "dictionary_comprehension",
            "set_comprehension", "generator_expression",
        }),
        import_types=frozenset(nt.get("import_after_node_types", []) or
                               ["import_statement", "import_from_statement"]),
        wrapper_types=frozenset({"decorated_definition"}),
        param_names=_python_param_names,
        call_name=_python_call_name,
        call_arg_count=_python_call_arg_count,
        import_roots=_python_import_roots,
        complexity=_python_complexity,
    )


def _build_java() -> LanguageAdapter:
    """Build Java adapter from JSON config."""
    mgr = get_language_config_manager()
    cfg = mgr.get_config("java")
    nt = cfg.node_types if cfg else {}
    grammar = _try_load_grammar("java")

    return LanguageAdapter(
        language="java",
        grammar=grammar,
        concepts=_CONCEPTS["java"],
        function_types=frozenset(nt.get("function_types", ["method_declaration", "constructor_declaration"])),
        class_types=frozenset(nt.get("class_types", ["class_declaration", "interface_declaration", "enum_declaration"])),
        loop_types=frozenset(nt.get("loop_types", ["for_statement", "while_statement", "do_statement", "enhanced_for_statement"])),
        conditional_types=frozenset(nt.get("if_statement_types", ["if_statement"])),
        call_types=frozenset({"method_invocation"}),
        data_types=frozenset({"array_initializer", "new_array_expression", "new_object_expression"}),
        import_types=frozenset({"import_declaration"}),
        wrapper_types=frozenset(),  # Java has no decorators
        param_names=_generic_param_names,
        call_name=_generic_call_name,
        call_arg_count=_generic_call_arg_count,
        import_roots=_generic_import_roots,
        complexity=_noop_complexity,
    )


def _build_c() -> LanguageAdapter:
    """Build C adapter from JSON config."""
    mgr = get_language_config_manager()
    cfg = mgr.get_config("c")
    nt = cfg.node_types if cfg else {}
    grammar = _try_load_grammar("c")

    return LanguageAdapter(
        language="c",
        grammar=grammar,
        concepts=_CONCEPTS["c"],
        function_types=frozenset(nt.get("function_types", ["function_definition"])),
        class_types=frozenset(nt.get("class_types", [])),
        loop_types=frozenset(nt.get("loop_types", ["for_statement", "while_statement", "do_statement"])),
        conditional_types=frozenset(nt.get("if_statement_types", ["if_statement"])),
        call_types=frozenset({"call_expression"}),
        data_types=frozenset({"compound_literal_expression", "cast_expression"}),
        import_types=frozenset({"preproc_include"}),
        wrapper_types=frozenset(),
        param_names=_generic_param_names,
        call_name=_generic_call_name,
        call_arg_count=_generic_call_arg_count,
        import_roots=_generic_import_roots,
        complexity=_noop_complexity,
    )


def _build_cpp() -> LanguageAdapter:
    """Build C++ adapter from JSON config."""
    mgr = get_language_config_manager()
    cfg = mgr.get_config("cpp")
    nt = cfg.node_types if cfg else {}
    grammar = _try_load_grammar("cpp")

    return LanguageAdapter(
        language="cpp",
        grammar=grammar,
        concepts=_CONCEPTS["cpp"],
        function_types=frozenset(nt.get("function_types", ["function_definition"])),
        class_types=frozenset(nt.get("class_types", ["class_specifier", "struct_specifier"])),
        loop_types=frozenset(nt.get("loop_types", [
            "for_statement", "for_range_loop", "while_statement", "do_statement",
        ])),
        conditional_types=frozenset(nt.get("if_statement_types", ["if_statement"])),
        call_types=frozenset({"call_expression"}),
        data_types=frozenset({"new_expression", "new_expression", "compound_literal_expression"}),
        import_types=frozenset({"preproc_include"}),
        wrapper_types=frozenset(),
        param_names=_generic_param_names,
        call_name=_generic_call_name,
        call_arg_count=_generic_call_arg_count,
        import_roots=_generic_import_roots,
        complexity=_noop_complexity,
    )


def _build_javascript() -> LanguageAdapter:
    """Build JavaScript adapter from JSON config."""
    mgr = get_language_config_manager()
    cfg = mgr.get_config("javascript")
    nt = cfg.node_types if cfg else {}
    grammar = _try_load_grammar("javascript")

    return LanguageAdapter(
        language="javascript",
        grammar=grammar,
        concepts=_CONCEPTS["javascript"],
        function_types=frozenset(nt.get("function_types", ["function_declaration", "arrow_function", "function_expression", "method_definition"])),
        class_types=frozenset(nt.get("class_types", ["class_declaration"])),
        loop_types=frozenset(nt.get("loop_types", ["for_statement", "while_statement", "do_statement", "for_in_statement"])),
        conditional_types=frozenset(nt.get("if_statement_types", ["if_statement"])),
        call_types=frozenset({"call_expression"}),
        data_types=frozenset({"array", "object", "new_expression"}),
        import_types=frozenset({"import_statement", "import_declaration"}),
        wrapper_types=frozenset(),
        param_names=_generic_param_names,
        call_name=_generic_call_name,
        call_arg_count=_generic_call_arg_count,
        import_roots=_generic_import_roots,
        complexity=_noop_complexity,
    )


def _try_load_grammar(language: str):
    """Try to load tree-sitter grammar for a language. Returns None if not installed."""
    try:
        import tree_sitter
        if language == "java":
            import tree_sitter_java
            return tree_sitter.Language(tree_sitter_java.language())
        elif language == "c":
            import tree_sitter_c
            return tree_sitter.Language(tree_sitter_c.language())
        elif language == "cpp":
            import tree_sitter_cpp
            return tree_sitter.Language(tree_sitter_cpp.language())
        elif language == "javascript":
            import tree_sitter_javascript
            return tree_sitter.Language(tree_sitter_javascript.language())
    except ImportError:
        pass
    return None


# --- Registry ---

ADAPTERS: dict[str, LanguageAdapter] = {
    "python": _build_python(),
    "java": _build_java(),
    "c": _build_c(),
    "cpp": _build_cpp(),
    "javascript": _build_javascript(),
}


def get_adapter(language: str) -> LanguageAdapter:
    """Look up an adapter, raising a clear error for unsupported languages."""
    try:
        return ADAPTERS[language]
    except KeyError:
        raise ValueError(_unsupported_message(language)) from None


def get_supported_languages() -> list[str]:
    """Return list of languages with available adapters."""
    return sorted(ADAPTERS.keys())


def _unsupported_message(language: str) -> str:
    available = ", ".join(get_supported_languages())
    config_mgr = get_language_config_manager()
    config_langs = config_mgr.get_supported_languages()
    config_available = ", ".join(config_langs)

    msg = f"Unsupported language {language!r}; adapter available for: {available}"
    if language in config_langs and language not in ADAPTERS:
        msg += (f"\nNote: JSON config exists for {language!r} but no tree-sitter "
                f"grammar is installed. Install it with: pip install tree-sitter-{language}")
    return msg