from ..framework.scenarios import run_scenario, scenarios


@scenarios(__file__)
def test_cli(scenario, tmp_path):
    run_scenario(scenario, tmp_path)
