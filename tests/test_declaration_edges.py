"""Translation-unit recovery, declaration scope and large repeat groups."""

from c2puml import CParser, Project, convert


def test_bad_prototype_does_not_hide_the_rest_of_a_header():
    source = "int before; void broken(, union ,); int after(void);"
    model = CParser().parse_source(source, "bad.h")
    assert [g.name for g in model.globals] == ["before"]
    assert model.functions[-1].name == "after"
    assert "after()" in convert(source, filename="bad.h")


def test_qualified_parameter_types_cannot_be_grouped_names():
    source = """
        int visit(int (const External), int (External const),
                  int (const External[4]), int (/* grouped */ count));
    """
    (fn,) = CParser().parse_source(source).functions
    assert [(p.name, p.type) for p in fn.parameters] == [
        ("unnamed", "int ( const External )"),
        ("unnamed", "int ( External const )"),
        ("unnamed", "int ( const External[4])"),
        ("count", "int"),
    ]


def test_old_style_definition_resolves_declarations_in_signature_order():
    source = """
        int consume(data, start, end, notify)
            void (*notify)(int status);
            unsigned start, end;
            const char *data;
        {
            int local = data[start] + data[end];
            notify(local);
            return local;
        }
        int next;
    """
    model = CParser().parse_source(source)
    (fn,) = model.functions
    assert [(p.name, p.type) for p in fn.parameters] == [
        ("data", "const char *"),
        ("start", "unsigned"),
        ("end", "unsigned"),
        ("notify", "void ( * notify ) ( int status )"),
    ]
    assert [g.name for g in model.globals] == ["next"]
    assert "consume(const char * data, unsigned start, unsigned end" in convert(source)


def test_deep_linkage_scopes_keep_order_without_recursion():
    source = 'extern "C" {' * 650 + "int inside;" + "}" * 650
    model = CParser().parse_source("int before;" + source + "int after;")
    assert [g.name for g in model.globals] == ["before", "inside", "after"]


def test_anonymous_suffixes_skip_reserved_tags_across_large_groups():
    source = "".join(f"enum {{ E{i} }};\n" for i in range(1200))
    model = CParser().parse_source(source + "enum __anonymous_enum_3__ { RESERVED };")
    assert len(model.enums) == 1201
    assert model.enums["__anonymous_enum_3__"].values[0].name == "RESERVED"
    assert model.enums["__anonymous_enum_4__"].values[0].name == "E2"
    assert model.enums["__anonymous_enum_1201__"].values[0].name == "E1199"


def test_reparsed_typedef_statement_uses_original_macro_offsets():
    source = """
        typedef int T;
        VAR(int, CODE) a;
        T (*first)(_Atomic(char));
        T (*second)(_Atomic(long));
        VAR(int, CODE) b;
    """
    model = CParser().parse_source(source)
    assert [(item.name, item.type) for item in model.globals] == [
        ("a", "VAR(int, CODE)"),
        ("first", "T ( * ) ( _Atomic(char) )"),
        ("second", "T ( * ) ( _Atomic(long) )"),
        ("b", "VAR(int, CODE)"),
    ]


def test_repeated_signatures_never_share_fields_or_cross_typedef_changes():
    model = CParser().parse_source("""
        void read(int ((value)));
        void write(int ((value)));
        typedef long value;
        void typed(int ((value)));
        void sign(int (*cb)(char));
        void verify(int (*cb)(char));
    """)
    read, write, typed, sign, verify = model.functions
    assert read.parameters == write.parameters and read.parameters[0].name == "value"
    read.parameters[0].name = "changed"
    assert write.parameters[0].name == "value"
    assert typed.parameters[0].name == "unnamed"
    assert sign.parameters == verify.parameters
    assert sign.parameters[0] is not verify.parameters[0]


def test_similar_parameters_keep_extension_spellings_and_record_owners():
    parser = CParser()
    plain = parser.parse_source("""
        void f(struct { int data; } *ctx);
        void g(struct { int data; } *ctx);
    """)
    assert set(plain.structs) == {"f_ctx", "g_ctx"}
    extended = parser.parse_source("""
        void f(VAR(int, FAST) x);
        void g(VAR(int, SLOW) x);
    """)
    assert [f.parameters[0].type for f in extended.functions] == [
        "VAR(int, FAST)",
        "VAR(int, SLOW)",
    ]


def test_repeated_definition_signatures_do_not_mask_old_style_declarations():
    source = """
        int prototype(/* arg */ value);
        int legacy(/* arg */ value) unsigned value; {return value;}
        int wide(/* arg */ value) long value; {return value;}
        int get(unsigned value) {return value;}
        int next(unsigned value) {return value + 1;}
    """
    prototype, legacy, wide, get, following = CParser().parse_source(source).functions
    assert prototype.parameters[0].name == "unnamed"
    assert prototype.parameters[0].type == "value"
    assert legacy.parameters[0].name == wide.parameters[0].name == "value"
    assert legacy.parameters[0].type == "unsigned"
    assert wide.parameters[0].type == "long"
    assert get.parameters == following.parameters
    assert get.parameters[0] is not following.parameters[0]


def test_recovery_does_not_promote_task_macro_argument_to_global():
    source = """
        typedef struct A { ATTR Type field; } A;
        static TASK(Idle, argument);
        static TASK(Worker, parameter, flags /* port */);
        static int (counter);
        static void (*handler)(int argument);
    """
    model = CParser().parse_source(source, "tasks.c")
    assert [g.name for g in model.globals] == ["counter", "handler"]


def test_skipped_function_wrapper_reports_first_active_definition(caplog):
    source = """#if 0
static DISABLED(Task, arg) {}
#endif
static TASK /* port */ (Idle, arg) {}
static TASK(Worker, arg) {}
static API(int) actual(void) {}
"""
    model = CParser().parse_source(source, "tasks.c", defines={})
    assert [fn.name for fn in model.functions] == ["actual"]
    assert caplog.text.count("Skipped a function definition") == 1
    assert "tasks.c:4:" in caplog.text and "TASK" in caplog.text
    assert "preprocess" in caplog.text


def test_standalone_macro_cannot_consume_the_following_typedef():
    source = """
        CHECK_SIZE(1, platform)
        /* The byte type depends on the selected build. */
        #ifdef WIDE
        typedef unsigned short Byte;
        #else
        typedef uint8_t Byte;
        #endif
        struct Packet { Byte payload[8]; };
        WIDTH(32) checksum(void);
    """
    for defines, spelling in [({}, "uint8_t"), ({"WIDE": 1}, "unsigned short")]:
        result = Project.load(roots="api.h", defines=defines).render_sources(
            {"api.h": source}
        )
        model = result.model.files["api.h"]
        assert model.aliases["Byte"].original_type == spelling
        assert not model.globals
        assert model.functions[-1].return_type == "WIDTH(32)"
        assert "TYPEDEF_PACKET ..> TYPEDEF_BYTE" in result.single()


def test_adjacent_assertions_do_not_declare_a_synthetic_global(caplog):
    source = """int before;
CHECK(sizeof(int) >= 2, width)
CHECK(sizeof(long) >= 4, length)
struct Packet { int count; };
WIDTH(32) after;
static TASK(Job, arg) {}
"""
    model = CParser().parse_source(source, "api.c")
    assert [(g.name, g.type) for g in model.globals] == [
        ("before", "int"),
        ("after", "WIDTH(32)"),
    ]
    assert model.structs["Packet"].fields[0].name == "count"
    assert "api.c:6: Skipped a function definition" in caplog.text


def test_integer_tables_keep_initializer_spelling_and_expression_spacing():
    model = CParser().parse_source(
        "unsigned table[][2] = {{0xAUL,1},\n {2,3},};"
        "int mixed[] = {4 /* note */, -5, 1<<2};"
    )
    assert [field.value for field in model.globals] == [
        "{{0xAUL, 1}, {2, 3}, }",
        "{4, -5, 1 << 2}",
    ]


def test_parenthesized_api_names_keep_annotation_and_arguments():
    source = "typedef int Code; API int (get)(int index); API Code (close)(void); int (normal)(void); int (*factory(int))(double);"
    functions = CParser().parse_source(source, "api.h").functions
    assert [fn.name for fn in functions] == ["get", "close", "normal", "factory"]
    assert functions[0].return_type == "API int"
    assert functions[0].parameters[0].name == "index"
    assert functions[1].return_type == "API Code"


def test_ambiguous_function_return_warns_once_and_accepts_configuration(caplog):
    source = '#include "types.h"\nAPI Code (get)(void);\nAPI Code (next)(void);'
    parser = CParser()
    assert not parser.parse_source(source, "api.h").functions
    assert caplog.text.count("Skipped ambiguous function") == 1
    assert "api.h:2:" in caplog.text and "defines" in caplog.text
    caplog.clear()
    fixed = parser.parse_source(source, "api.h", defines={"API": "extern"})
    assert [fn.name for fn in fixed.functions] == ["get", "next"]
    assert not caplog.text


def test_annotated_return_types_do_not_become_globals():
    source = """
        typedef struct State State;
        typedef int (*Handler)(State *s);
        EXPORT_API State *(newthread)(State *s);
        EXPORT_API const Value *lookup(State *s);
        EXPORT_API Count count(State *s) { return 1; }
    """
    file = CParser().parse_source(source, "api.h")
    assert not file.globals
    assert [(f.name, f.return_type) for f in file.functions] == [
        ("newthread", "EXPORT_API State *"),
        ("lookup", "EXPORT_API const Value *"),
        ("count", "EXPORT_API Count"),
    ]
    assert all(f.parameters[0].name == "s" for f in file.functions)


def test_annotation_recovery_keeps_valid_declarations_and_configured_storage():
    source = (
        "typedef int STATUS; STATUS code __attribute__((used)); API State *get(void);"
    )
    file = CParser().parse_source(source, "api.h", defines={"API": "static"})
    assert [(g.name, g.type) for g in file.globals] == [("code", "STATUS")]
    assert file.functions[0].is_static


def test_named_parameters_supply_return_type_evidence_in_either_order():
    source = """
        API Count (read)(void);
        API int (check)(Count value, size_t length);
        API size_t (length)(void);
    """
    file = CParser().parse_source(source, "api.h")
    assert [(f.name, f.return_type) for f in file.functions] == [
        ("read", "API Count"),
        ("check", "API int"),
        ("length", "API size_t"),
    ]


def test_annotation_evidence_excludes_macros_tags_and_parameter_names(caplog):
    source = """
        #define DECL(name) int actual
        void test(DECL value, struct Tag t, int Count);
        API DECL(fake)(int idx);
        API Tag (bad)(void);
        API Count (other)(void);
        #undef DECL
        typedef int DECL;
        API DECL(real)(void);
    """
    file = CParser().parse_source(source, "api.h")
    assert [f.name for f in file.functions] == ["test", "real"]
    assert caplog.text.count("Skipped ambiguous function") == 1


def test_linkage_blocks_recover_annotated_returns_and_keep_callbacks():
    source = """
        #ifdef __cplusplus
        extern "C" {
        #endif
        typedef int (*Callback)(int);
        API int run(Callback cb);
        API const unsigned char *text(int index);
        API unsigned long length(void);
        static void local(void) { int hidden(void); }
        #ifdef __cplusplus
        }
        #endif
    """
    for defines, prefix in [(None, "API "), ({"API": ""}, "")]:
        file = CParser().parse_source(source, "api.h", defines=defines)
        assert {f.name: f.return_type for f in file.functions} == {
            "run": prefix + "int",
            "text": prefix + "const unsigned char *",
            "length": prefix + "unsigned long",
            "local": "static void",
        }
        assert "Callback" in file.aliases


def test_opaque_declaration_does_not_consume_next_export(caplog):
    source = """
        #ifdef ENABLED
        DECLARE(const char *const names[4]; /* table */ )
        EXPORT const char *lookup(int index);
        DECLARE(int other;)
        #endif
        TYPE(int ignored;) number;
        void run(void) { CALL(step();); }
    """
    parser = CParser()
    file = parser.parse_source(source, "api.h", defines={})
    assert [f.name for f in file.functions] == ["run"]
    assert not caplog.records
    file = parser.parse_source(source, "api.h", defines={"ENABLED": 1})
    assert [(g.name, g.type) for g in file.globals] == [
        ("number", "TYPE(int ignored;)")
    ]
    assert [(f.name, f.return_type) for f in file.functions] == [
        ("lookup", "EXPORT const char *"),
        ("run", "void"),
    ]
    assert caplog.text.count("Skipped a declaration wrapped") == 1
    assert "api.h:3:" in caplog.text
    assert "DECLARE" in caplog.text and "compiler" in caplog.text


def test_opaque_return_prefix_preserves_spelling_without_inventing_linkage():
    source = """
        typedef int Count;
        local_api int read(void);
        local_api Count *lookup(void) { return 0; }
        Count plain(void);
        static int broken(void) { return (; }
    """
    raw = CParser().parse_source(source)
    assert [(f.name, f.return_type, f.is_static) for f in raw.functions] == [
        ("read", "local_api int", False),
        ("lookup", "local_api Count *", False),
        ("plain", "Count", False),
        ("broken", "static int", True),
    ]
    configured = CParser().parse_source(source, defines={"local_api": "static inline"})
    assert [f.return_type for f in configured.functions[:2]] == [
        "static inline int",
        "static inline Count *",
    ]
    assert all(f.is_static and f.is_inline for f in configured.functions[:2])


def test_ordinary_names_do_not_hide_later_reserved_record_names():
    for count in (1, 100):
        source = "/* é */" + "int Owner_x(void);\n" * count
        source += "struct Owner { struct { int value; } x; };"
        assert "Owner_x" in CParser().parse_source(source).structs
        source += "struct Owner_x { int keep; }; typedef int Owner_x_2;"
        records = CParser().parse_source(source).structs
        assert records["Owner_x"].fields[0].name == "keep"
        assert records["Owner_x_3"].fields[0].name == "value"
