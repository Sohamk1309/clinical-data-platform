import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clinical.bad_inputs import TEST_KEY, SampleData  # noqa: E402
from clinical.config import DATABASE_NAME  # noqa: E402
from clinical.pipeline import run  # noqa: E402
from clinical.queries import PatientCounter  # noqa: E402


@pytest.fixture
def data():
    """Ten made-up patients who satisfy the research question."""
    sample = SampleData()
    for number in range(10):
        sample.matching_patient(f"person-{number}")
    return sample


@pytest.fixture
def process(tmp_path):
    """Run the real pipeline on sample data. Returns (report, counter, output folder)."""
    counters = []

    def _process(sample, name="output", **options):
        folder = sample.write(tmp_path / f"{name}-data")
        output = tmp_path / name
        report = run(folder, output, key=options.pop("key", TEST_KEY), log=lambda message: None, **options)
        counters.append(PatientCounter(output / DATABASE_NAME))
        return report, counters[-1], output

    yield _process
    for counter in counters:
        counter.close()
