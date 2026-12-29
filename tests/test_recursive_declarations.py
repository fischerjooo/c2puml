"""C17 declarator binding across objects, function signatures and nested records."""

import re

import pytest

from c2puml import CParser, convert


def tokens(text):
    """Compare identifier boundaries and binding punctuation independently of spacing."""
    return re.findall(r"\w+|\S", text)


@pytest.mark.parametrize("depth", [1, 3, 12])
def test_parentheses_around_name_or_complete_declarator_preserve_binding(depth):
    left, right = "(" * depth, ")" * depth
    model = CParser().parse_source(f"""
        int {left}run{right}(int code);
        int {left}run(int code){right} {{ return code; }}
        int {left}samples[2]{right}, (*matrix)[4];
    """)
    assert [(f.name, f.is_declaration) for f in model.functions] == [
        ("run", True),
        ("run", False),
    ]
    for fn in model.functions:
        assert [(p.name, p.type) for p in fn.parameters] == [("code", "int")]
    assert [g.name for g in model.globals] == ["samples", "matrix"]
    assert tokens(model.globals[0].type) == tokens("int[2]")
    assert tokens(model.globals[1].type) == tokens("int (*)[4]")


def test_function_returning_callback_returning_pointer_to_array():
    declaration = "int (*(*resolve(unsigned code))(const char *name))[8]"
    source = declaration + ";"
    model = CParser().parse_source(source, "api.h")
    (fn,) = model.functions
    assert fn.name == "resolve" and fn.is_declaration
    assert [(p.name, p.type) for p in fn.parameters] == [("code", "unsigned")]
    assert tokens(fn.return_type) == tokens("int (*(*)(const char *name))[8]")
    diagram = convert(source, filename="api.h")
    signature = next(line for line in diagram.splitlines() if "resolve" in line)
    assert tokens(signature) == tokens("+ " + declaration)


def test_qualified_pointer_and_array_suffixes_stay_with_each_object():
    model = CParser().parse_source("""
        extern int (*const (*volatile tables[2])[3])(void), (*fallback)(int);
        int (*(*handlers[2])(unsigned))(char);
    """)
    assert not model.functions
    assert [g.name for g in model.globals] == ["tables", "fallback", "handlers"]
    tables, fallback, handlers = model.globals
    assert tokens(tables.type) == tokens("extern int (*const (*volatile [2])[3])(void)")
    assert tokens(fallback.type) == tokens("extern int (*)(int)")
    assert tokens(handlers.type) == tokens("int (*(*[2])(unsigned))(char)")


def test_abstract_callback_and_named_callback_have_separate_parameter_scopes():
    model = CParser().parse_source("""
        void bind(int (*(*get)(unsigned slot))(float value),
                  int (*matrix)[4], void (*)(int));
    """)
    (fn,) = model.functions
    assert [p.name for p in fn.parameters] == ["get", "matrix", "unnamed"]
    get, matrix, unnamed = fn.parameters
    assert tokens(get.type) == tokens("int (*(*get)(unsigned slot))(float value)")
    assert tokens(matrix.type) == tokens("int (*matrix)[4]")
    assert tokens(unnamed.type) == tokens("void (*)(int)")


def test_record_inside_callback_parameter_owns_its_nested_union():
    model = CParser().parse_source("""
        void on_result(void (*cb)(struct {
            int code;
            union { float y; int x; } result;
        } *context));
    """)
    (fn,) = model.functions
    (callback,) = fn.parameters
    (context,) = model.structs.values()
    (payload,) = model.unions.values()
    assert fn.name == "on_result" and callback.name == "cb"
    assert context.name in tokens(callback.type)
    assert [field.name for field in context.fields] == ["code", "result"]
    assert context.fields[1].type == payload.name
    assert model.anonymous_relationships[context.name] == [payload.name]
    assert [field.name for field in payload.fields] == ["y", "x"]


def test_sibling_anonymous_unions_refer_to_the_same_enclosing_tag():
    model = CParser().parse_source("""
        typedef struct Node {
            union { struct Node *prev; int previous; };
            union { struct Node *next; int following; };
        } Node;
    """)
    node = model.structs["Node"]
    previous, following = [model.unions[f.type] for f in node.fields]
    assert previous.name != following.name
    assert set(model.anonymous_relationships["Node"]) == {previous.name, following.name}
    for union, pointer in [(previous, "prev"), (following, "next")]:
        assert union.fields[0].name == pointer
        assert tokens(union.fields[0].type) == tokens("struct Node *")


def test_pointer_to_array_return_does_not_expose_locals_or_consume_next_declaration():
    model = CParser().parse_source("""
        int (*select_row(unsigned n, int (*input)[3]))[3] {
            if (n) {
                struct Local { int first; };
                struct Local local = {1};
                return input + local.first;
            }
            return 0;
        }
        int (*after)(void);
    """)
    (fn,) = model.functions
    assert fn.name == "select_row" and not fn.is_declaration
    assert tokens(fn.return_type) == tokens("int (*)[3]")
    assert [p.name for p in fn.parameters] == ["n", "input"]
    assert not model.structs
    assert [g.name for g in model.globals] == ["after"]


def test_grouped_parameters_use_local_typedefs_and_retain_outer_bindings():
    parser = CParser()
    model = parser.parse_source("""
        typedef unsigned int uint32_t;
        typedef unsigned long size_t;
        typedef int T;
        void bind(int *((x)), int ((table[3])), int (cb)(int), int (T),
                  int (/* grouped */ value), char *argv[]);
    """)
    assert set(model.aliases) == {"uint32_t", "size_t", "T"}
    (fn,) = model.functions
    assert [(p.name, p.type) for p in fn.parameters] == [
        ("x", "int *"),
        ("table", "int[3]"),
        ("cb", "int ( * cb ) ( int )"),
        ("unnamed", "int ( T )"),
        ("value", "int"),
        ("argv", "char *[]"),
    ]
    new = parser.parse_source("void next(int (T));")
    assert new.functions[0].parameters[0].name == "T"
    assert (
        convert("int main(int argc, char *argv[]);", filename="foo.h").count("argv")
        == 1
    )


def test_indirect_typedefs_preserve_anonymous_base_and_derived_types():
    model = CParser().parse_source("typedef struct { int field; } *Handle, Table[3];")
    (record,) = model.structs.values()
    assert record.fields[0].name == "field"
    assert model.aliases["Handle"].original_type == f"{record.name} *"
    assert model.aliases["Table"].original_type == f"{record.name} Table[3]"


def test_recovery_keeps_neighbors_and_attributes_do_not_turn_functions_into_macros():
    model = CParser().parse_source("""
        int ISR(void) __attribute__((used));
        ???;
        _Atomic(int) (*cb)(int);
        struct R { unsigned x /* width */ : 3; };
    """)
    assert [f.name for f in model.functions] == ["ISR"]
    (callback,) = model.globals
    assert callback.name == "cb" and tokens(callback.type) == tokens(
        "_Atomic(int) (*)(int)"
    )
    assert model.structs["R"].fields[0].bit_width == "3"


def test_nested_records_and_declarators_are_independent_of_the_python_stack_limit():
    depth = 500
    source = (
        "struct Outer {" + "struct {" * depth + "int value;" + "} part;" * depth + "};"
    )
    source += "int " + "(" * 1500 + "run" + ")" * 1500 + "(void);"
    model = CParser().parse_source(source)
    record = model.structs["Outer"]
    for _ in range(depth):
        (member,) = record.fields
        record = model.structs[member.type]
    assert record.fields[0].name == "value"
    assert model.functions[0].name == "run"


def test_typedefs_disambiguate_grouped_file_scope_declarators():
    model = CParser().parse_source("""
        typedef int Status;
        Status (*callback)(int), (*other)(int);
        Status (*matrix)[4];
        Status (run)(int);
        Status (result);
        REGISTER(result);
        ImportedType (*from_header)(int);
    """)
    assert [f.name for f in model.functions] == ["run"]
    assert model.functions[0].return_type == "Status"
    assert [g.name for g in model.globals] == [
        "callback",
        "other",
        "matrix",
        "result",
        "from_header",
    ]
    assert tokens(model.globals[0].type) == tokens("Status (*)(int)")
    assert tokens(model.globals[-1].type) == tokens("ImportedType (*)(int)")


def test_complex_and_compiler_attributes_keep_the_declared_names():
    model = CParser().parse_source("""
        void *__attribute__((malloc, alloc_size(1))) make(unsigned size);
        double _Complex conj(double _Complex value);
        _Complex float next(_Complex float z);
    """)
    make, conj, nxt = model.functions
    assert (make.name, make.return_type) == ("make", "void *")
    assert (conj.name, conj.return_type) == ("conj", "double _Complex")
    assert conj.parameters[0].type == "double _Complex"
    assert (nxt.name, nxt.return_type) == ("next", "_Complex float")
    assert nxt.parameters[0].name == "z"


def test_atomic_qualifier_before_a_grouped_pointer_is_not_a_type_call():
    model = CParser().parse_source("int *_Atomic (*volatile *const table)[4];")
    (table,) = model.globals
    assert table.name == "table"
    assert tokens(table.type) == tokens("int *_Atomic (*volatile *const)[4]")


def test_generated_names_do_not_replace_later_c_tags_or_aliases():
    model = CParser().parse_source("""
        struct R { struct { int a; } x; };
        struct R_x { long b; };
        typedef struct { int n; } *Handle;
        typedef int Handle_target;
        enum { RED }; enum { BLUE };
    """)
    nested = model.structs["R"].fields[0].type
    assert nested != "R_x"
    assert model.structs[nested].fields[0].name == "a"
    assert model.structs["R_x"].fields[0].name == "b"
    assert model.aliases["Handle"].original_type != "Handle_target *"
    assert model.aliases["Handle_target"].original_type == "int"
    assert set(model.enums) == {"__anonymous_enum__", "__anonymous_enum_2__"}


@pytest.mark.parametrize("newline", ["\n", "\r", "\r\n"])
def test_continued_strings_use_the_same_physical_lines_without_directives(newline):
    source = 'const char *message = "line\\' + newline + 'two \\" end"; int after;'
    model = CParser().parse_source(source)
    assert [g.name for g in model.globals] == ["message", "after"]
    assert model.globals[0].value == '"line\\\ntwo \\" end"'


def test_later_anonymous_family_still_reserves_explicit_names():
    model = CParser().parse_source("""
        enum { A };
        struct Parent {
            struct { int x; } data;
            struct { int y; } next;
        };
        struct Parent_next { long keep; };
        enum { B };
    """)
    assert [f.type for f in model.structs["Parent"].fields] == [
        "Parent_data",
        "Parent_next_2",
    ]
    assert model.structs["Parent_next"].fields[0].name == "keep"
    assert set(model.enums) == {"__anonymous_enum__", "__anonymous_enum_2__"}
