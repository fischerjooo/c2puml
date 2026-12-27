"""Translation-unit state must follow C source order and original spellings."""

import pytest

from c2puml import CParser
from c2puml.core import preprocessor
from c2puml.core.declarations import Declarations


def test_repeated_parameter_spellings_survive_grammar_adaptation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visits = []
    parameter = Declarations.parameter

    def track(self, base, decl, owner):
        visits.append(owner)
        return parameter(self, base, decl, owner)

    monkeypatch.setattr(Declarations, "parameter", track)
    source = (
        """
        FUNC(int, CODE) read(VAR(int, FAST) value);
        FUNC(int, CODE) write(VAR(int, SLOW) value);
        FUNC(int, CODE) reset(VAR(int, FAST) value);
        void run(void) { """
        + "++i;" * 1500
        + """ }
        void check(VAR(int, SLOW) value);
        void plain(int value);
        void more(int value);
    """
    )
    model = CParser().parse_source(source)
    args = [fn.parameters[0] for fn in model.functions if fn.parameters]
    assert [arg.type for arg in args] == [
        "VAR(int, FAST)",
        "VAR(int, SLOW)",
        "VAR(int, FAST)",
        "VAR(int, SLOW)",
        "int",
        "int",
    ]
    assert len({id(arg) for arg in args}) == 6
    assert visits == ["read", "write", "run", "plain"]


def test_condition_reuse_follows_active_macro_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evaluated = []
    evaluate = preprocessor._evaluate

    def track(expression, macros):
        evaluated.append(expression)
        return evaluate(expression, macros)

    monkeypatch.setattr(preprocessor, "_evaluate", track)
    source = """
        #define ON (FLAG == 1)
        #if ON
        int first;
        #endif
        #if ON
        int second;
        #else
        #undef FLAG
        #endif
        #if ON
        int third;
        #endif
        #undef FLAG
        #if ON
        int disabled;
        #elif ON
        int still_disabled;
        #endif
        #define FLAG 1
        #if ON
        int last;
        #endif
    """
    parser = CParser()
    model = parser.parse_source(source, defines={"FLAG": True})
    assert [f.name for f in model.globals] == ["first", "second", "third", "last"]
    assert evaluated == ["ON", "ON", "ON"]
    other = parser.parse_source("#if ON\nint disabled;\n#endif", defines={})
    assert not other.globals
