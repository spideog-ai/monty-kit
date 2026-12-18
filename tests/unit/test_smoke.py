import importlib.metadata

import monty


def test_version_matches_distribution_metadata() -> None:
    assert monty.__version__ == importlib.metadata.version("monty-kit")
